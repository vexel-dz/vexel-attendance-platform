//! Dolibarr REST connector - local LAN only (`DOLAPIKEY` auth).

use anyhow::{bail, Context, Result};
use serde_json::{json, Value};

use super::{http, ErpConfig, ErpEmployee};

fn api(cfg: &ErpConfig, path: &str) -> String {
    format!("{}/api/index.php{}", cfg.url, path)
}

async fn get(cfg: &ErpConfig, path: &str) -> Result<Value> {
    let response = http()
        .get(api(cfg, path))
        .header("DOLAPIKEY", &cfg.api_key)
        .send()
        .await
        .context("Dolibarr unreachable")?;
    if !response.status().is_success() {
        bail!("Dolibarr returned HTTP {}", response.status());
    }
    Ok(response.json().await.context("Dolibarr returned invalid JSON")?)
}

async fn post(cfg: &ErpConfig, path: &str, body: &Value) -> Result<Value> {
    let response = http()
        .post(api(cfg, path))
        .header("DOLAPIKEY", &cfg.api_key)
        .json(body)
        .send()
        .await
        .context("Dolibarr unreachable")?;
    if !response.status().is_success() {
        bail!("Dolibarr returned HTTP {}", response.status());
    }
    Ok(serde_json::from_str(&response.text().await.unwrap_or_default()).unwrap_or(Value::Null))
}

/// `GET /api/index.php/users` - pull employees.
pub async fn fetch_employees(cfg: &ErpConfig) -> Result<Vec<ErpEmployee>> {
    let users = get(cfg, "/users?limit=500&sortfield=t.rowid&sortorder=ASC").await?;
    let mut out = Vec::new();
    if let Some(items) = users.as_array() {
        for user in items {
            let is_employee = user["employee"].as_i64() == Some(1)
                || user["employee"].as_str() == Some("1");
            if !is_employee {
                continue;
            }
            let login = user["login"].as_str().unwrap_or_default();
            if login.is_empty() {
                continue;
            }
            let name = format!(
                "{} {}",
                user["firstname"].as_str().unwrap_or(""),
                user["lastname"].as_str().unwrap_or("")
            )
            .trim()
            .to_string();
            out.push(ErpEmployee {
                code: login.to_uppercase(),
                full_name: if name.is_empty() { login.to_string() } else { name },
                email: user["email"].as_str().filter(|e| !e.is_empty()).map(str::to_string),
                department: user["fk_dep"].as_i64().map(|d| d.to_string()),
            });
        }
    }
    Ok(out)
}

/// Push one outbox event: approved leaves -> holidays, everything else -> timesheets.
pub async fn push(cfg: &ErpConfig, event: &str, payload: &Value) -> Result<()> {
    match event {
        "leave" => {
            let body = json!({
                "fk_user": payload["erp_user_id"],
                "date_debut": payload["date_from"],
                "date_fin": payload["date_to"],
                "type": payload["leave_type"],
                "description": payload.get("reason").cloned().unwrap_or(Value::Null),
            });
            post(cfg, "/holidays", &body).await.map(|_| ())
        }
        _ => {
            // Timesheet-style event (hours / overtime / late minutes).
            let body = json!({
                "fk_user": payload["erp_user_id"],
                "date": payload["work_date"],
                "hours": payload["hours"],
                "overtime": payload.get("overtime_minutes").cloned().unwrap_or(json!(0)),
                "late": payload.get("late_minutes").cloned().unwrap_or(json!(0)),
            });
            post(cfg, "/timesheets", &body).await.map(|_| ())
        }
    }
}

pub async fn test_connection(cfg: &ErpConfig) -> Result<u128> {
    let started = std::time::Instant::now();
    get(cfg, "/users?limit=1").await?;
    Ok(started.elapsed().as_millis())
}
