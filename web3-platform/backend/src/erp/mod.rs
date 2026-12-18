//! Bi-directional local ERP connectors (Dolibarr / Odoo) with a resilient
//! SQLite outbox queue.
//!
//! Every outbound event is written to `erp_sync_outbox` first, so a biometric
//! check-in never blocks on an unreachable ERP server. The worker retries with
//! exponential backoff; the admin can force a sync or retry failures.

use std::time::Duration;

use anyhow::{anyhow, bail, Context, Result};
use serde_json::{json, Value};
use sqlx::SqlitePool;

use crate::settings;

pub mod dolibarr;
pub mod odoo;

#[derive(Clone, Debug, PartialEq)]
pub enum ErpMode {
    Disabled,
    Dolibarr,
    Odoo,
}

impl ErpMode {
    pub fn parse(value: &str) -> ErpMode {
        match value.trim().to_lowercase().as_str() {
            "dolibarr" => ErpMode::Dolibarr,
            "odoo" => ErpMode::Odoo,
            _ => ErpMode::Disabled,
        }
    }

    pub fn as_str(&self) -> &'static str {
        match self {
            ErpMode::Disabled => "disabled",
            ErpMode::Dolibarr => "dolibarr",
            ErpMode::Odoo => "odoo",
        }
    }
}

#[derive(Clone, Debug)]
pub struct ErpConfig {
    pub mode: ErpMode,
    pub url: String,
    pub api_key: String,
    pub db_name: String,
    pub login: String,
}

/// Load the ERP config; the API key/password is decrypted with ADMIN_TOKEN.
pub async fn load_config(pool: &SqlitePool, admin_token: &str) -> ErpConfig {
    let get = |key: &'static str, default: &'static str| async move {
        settings::get(pool, key).await.unwrap_or_else(|| default.to_string())
    };
    let mode = ErpMode::parse(&get("erp_mode", "disabled").await);
    let secret_raw = get("erp_api_key", "").await;
    ErpConfig {
        mode,
        url: get("erp_url", "").await.trim_end_matches('/').to_string(),
        api_key: settings::decrypt_secret(admin_token, &secret_raw),
        db_name: get("erp_db_name", "").await,
        login: get("erp_login", "").await,
    }
}

pub fn http() -> reqwest::Client {
    reqwest::Client::builder()
        .timeout(Duration::from_secs(15))
        .build()
        .unwrap_or_default()
}

/// Queue one outbound event (never blocks the caller).
pub async fn enqueue(pool: &SqlitePool, event: &str, payload: Value) -> sqlx::Result<()> {
    sqlx::query("INSERT INTO erp_sync_outbox (event, payload) VALUES (?, ?)")
        .bind(event)
        .bind(payload.to_string())
        .execute(pool)
        .await
        .map(|_| ())
}

/// Try to deliver one payload for the configured ERP.
pub async fn deliver(cfg: &ErpConfig, event: &str, payload: &Value) -> Result<()> {
    match cfg.mode {
        ErpMode::Disabled => Ok(()),
        ErpMode::Dolibarr => dolibarr::push(cfg, event, payload).await,
        ErpMode::Odoo => odoo::push(cfg, event, payload).await,
    }
}

/// Outbox worker: exponential backoff (30s, 60s, 120s ... capped at 1h).
pub fn spawn_outbox_worker(pool: SqlitePool, admin_token: String) {
    tokio::spawn(async move {
        loop {
            let cfg = load_config(&pool, &admin_token).await;
            if cfg.mode != ErpMode::Disabled {
                if let Err(err) = process_batch(&pool, &cfg).await {
                    tracing::warn!("ERP outbox pass failed: {err:#}");
                }
            }
            tokio::time::sleep(Duration::from_secs(30)).await;
        }
    });
}

pub async fn process_batch(pool: &SqlitePool, cfg: &ErpConfig) -> Result<usize> {
    let rows: Vec<(i64, String, String, i64)> = sqlx::query_as(
        "SELECT id, event, payload, attempts FROM erp_sync_outbox \
         WHERE status = 'pending' AND next_attempt_at <= datetime('now') \
         ORDER BY id LIMIT 10",
    )
    .fetch_all(pool)
    .await?;

    let mut delivered = 0;
    for (id, event, payload, attempts) in rows {
        let payload: Value = serde_json::from_str(&payload).unwrap_or(Value::Null);
        match deliver(cfg, &event, &payload).await {
            Ok(()) => {
                sqlx::query(
                    "UPDATE erp_sync_outbox SET status = 'sent', sent_at = datetime('now') WHERE id = ?",
                )
                .bind(id)
                .execute(pool)
                .await?;
                delivered += 1;
            }
            Err(err) => {
                let attempts = attempts + 1;
                let backoff_secs = (30i64 * 2i64.pow((attempts - 1).min(7) as u32)).min(3600);
                let status = if attempts >= 15 { "failed" } else { "pending" };
                sqlx::query(
                    "UPDATE erp_sync_outbox SET attempts = ?, last_error = ?, status = ?, \
                     next_attempt_at = datetime('now', ?) WHERE id = ?",
                )
                .bind(attempts)
                .bind(format!("{err:#}").chars().take(400).collect::<String>())
                .bind(status)
                .bind(format!("+{backoff_secs} seconds"))
                .bind(id)
                .execute(pool)
                .await?;
            }
        }
    }
    Ok(delivered)
}

/// Import employees from the ERP into the local employees table.
pub async fn import_employees(pool: &SqlitePool, cfg: &ErpConfig) -> Result<usize> {
    let employees = match cfg.mode {
        ErpMode::Dolibarr => dolibarr::fetch_employees(cfg).await?,
        ErpMode::Odoo => odoo::fetch_employees(cfg).await?,
        ErpMode::Disabled => bail!("ERP integration is disabled"),
    };
    let mut imported = 0;
    for employee in employees {
        sqlx::query(
            "INSERT INTO employees (code, full_name, department, email) \
             SELECT ?, ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM employees WHERE code = ?)",
        )
        .bind(&employee.code)
        .bind(&employee.full_name)
        .bind(&employee.department)
        .bind(&employee.email)
        .bind(&employee.code)
        .execute(pool)
        .await?;
        imported += 1;
    }
    Ok(imported)
}

#[derive(Debug)]
pub struct ErpEmployee {
    pub code: String,
    pub full_name: String,
    pub email: Option<String>,
    pub department: Option<String>,
}

/// Validate the configured URL is a LAN address before saving/connecting.
pub fn require_lan(url: &str, lan_domain: &str) -> Result<()> {
    if !crate::fencing::is_lan_url(url, lan_domain, false) {
        return Err(anyhow!(
            "{url} is not a LAN address - ERP/SSO endpoints must stay on the local network"
        ));
    }
    Ok(())
}

pub fn parse_json(value: &str) -> Result<Value> {
    serde_json::from_str(value).context("invalid JSON")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn erp_mode_parsing() {
        assert_eq!(ErpMode::parse("Dolibarr"), ErpMode::Dolibarr);
        assert_eq!(ErpMode::parse("odoo"), ErpMode::Odoo);
        assert_eq!(ErpMode::parse("nope"), ErpMode::Disabled);
        assert_eq!(ErpMode::Odoo.as_str(), "odoo");
    }

    #[test]
    fn lan_only_endpoints() {
        assert!(require_lan("http://10.10.10.50:8000/api", "vexel-soft.dz").is_ok());
        assert!(require_lan("http://erp.vexel-soft.dz", "vexel-soft.dz").is_ok());
        assert!(require_lan("https://demo.dolibarr.org", "vexel-soft.dz").is_err());
    }

    #[test]
    fn backoff_is_capped() {
        for attempts in 1..=20i64 {
            let backoff = (30i64 * 2i64.pow((attempts - 1).min(7) as u32)).min(3600);
            assert!(backoff <= 3600);
        }
    }

    #[test]
    fn json_payload_roundtrip() {
        let payload = json!({"employee":"EMP-1","direction":"in"});
        assert_eq!(parse_json(&payload.to_string()).unwrap(), payload);
    }
}
