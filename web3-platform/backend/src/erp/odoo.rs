//! Odoo JSON-RPC connector - local LAN only.
//! Covers hr.employee (pull), hr.attendance and hr.leave (push).

use anyhow::{anyhow, Context, Result};
use serde_json::{json, Value};

use super::{http, ErpConfig, ErpEmployee};

async fn rpc(cfg: &ErpConfig, service: &str, method: &str, args: Value) -> Result<Value> {
    let response = http()
        .post(format!("{}/jsonrpc", cfg.url))
        .json(&json!({
            "jsonrpc": "2.0",
            "method": "call",
            "id": 1,
            "params": {"service": service, "method": method, "args": args}
        }))
        .send()
        .await
        .context("Odoo unreachable")?;
    let body: Value = response.json().await.context("Odoo returned invalid JSON")?;
    if !body["error"].is_null() {
        let message = body["error"]["data"]["message"]
            .as_str()
            .unwrap_or("unknown Odoo error");
        return Err(anyhow!("Odoo error: {message}"));
    }
    Ok(body["result"].clone())
}

pub async fn authenticate(cfg: &ErpConfig) -> Result<i64> {
    let uid = rpc(cfg, "common", "login", json!([cfg.db_name, cfg.login, cfg.api_key])).await?;
    uid.as_i64().ok_or_else(|| anyhow!("Odoo authentication failed (db/login/password)"))
}

async fn execute_kw(
    cfg: &ErpConfig,
    uid: i64,
    model: &str,
    method: &str,
    args: Value,
) -> Result<Value> {
    rpc(
        cfg,
        "object",
        "execute_kw",
        json!([cfg.db_name, uid, cfg.api_key, model, method, args]),
    )
    .await
}

/// Pull employees from `hr.employee`.
pub async fn fetch_employees(cfg: &ErpConfig) -> Result<Vec<ErpEmployee>> {
    let uid = authenticate(cfg).await?;
    let records = execute_kw(
        cfg,
        uid,
        "hr.employee",
        "search_read",
        json!([[], ["name", "work_email", "barcode", "department_id"]]),
    )
    .await?;
    let mut out = Vec::new();
    if let Some(items) = records.as_array() {
        for item in items {
            let name = item["name"].as_str().unwrap_or("employee").to_string();
            let code = item["barcode"]
                .as_str()
                .filter(|value| !value.is_empty())
                .map(str::to_string)
                .unwrap_or_else(|| name.to_uppercase().replace(' ', "-"));
            out.push(ErpEmployee {
                code,
                full_name: name,
                email: item["work_email"].as_str().filter(|e| !e.is_empty()).map(str::to_string),
                department: item["department_id"]
                    .as_array()
                    .and_then(|pair| pair.get(1))
                    .and_then(Value::as_str)
                    .map(str::to_string),
            });
        }
    }
    Ok(out)
}

/// Push one outbox event to Odoo.
pub async fn push(cfg: &ErpConfig, event: &str, payload: &Value) -> Result<()> {
    let uid = authenticate(cfg).await?;
    match event {
        "attendance" => {
            execute_kw(
                cfg,
                uid,
                "hr.attendance",
                "create",
                json!([{
                    "employee_id": payload["erp_employee_id"],
                    "check_in": payload["check_in"],
                    "check_out": payload["check_out"],
                }]),
            )
            .await?;
        }
        "leave" => {
            execute_kw(
                cfg,
                uid,
                "hr.leave",
                "create",
                json!([{
                    "employee_id": payload["erp_employee_id"],
                    "holiday_status_id": payload["leave_type_id"],
                    "date_from": payload["date_from"],
                    "date_to": payload["date_to"],
                    "name": payload.get("reason").cloned().unwrap_or(json!("Attendance leave")),
                }]),
            )
            .await?;
        }
        _ => {}
    }
    Ok(())
}

pub async fn test_connection(cfg: &ErpConfig) -> Result<u128> {
    let started = std::time::Instant::now();
    let uid = authenticate(cfg).await?;
    let _version = rpc(cfg, "common", "version", json!([])).await?;
    let _ = uid;
    Ok(started.elapsed().as_millis())
}
