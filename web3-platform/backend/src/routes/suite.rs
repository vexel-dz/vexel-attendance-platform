//! Enterprise/institutional suite routes: settings, RBAC users, departments,
//! shifts, leaves, punch corrections, kiosk tokens, ERP actions, TOTP QR.

use axum::{
    extract::{Path, State},
    http::HeaderMap,
    routing::{get, post},
    Json, Router,
};
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

use crate::{
    auth::oidc,
    erp,
    rbac,
    routes::{auth_user, forbidden, internal, ApiError, AppState},
    settings, time_engine, totp,
};

pub fn router() -> Router<AppState> {
    Router::new()
        .route("/api/admin/settings", get(get_settings).put(put_settings))
        .route("/api/admin/users", get(list_users).post(create_user))
        .route("/api/admin/users/{id}/role", post(set_user_role))
        .route("/api/admin/departments", get(list_departments).post(create_department))
        .route("/api/admin/kiosk-tokens", get(list_kiosk_tokens).post(create_kiosk_token))
        .route("/api/admin/webhooks", get(list_webhooks).post(create_webhook))
        .route("/api/admin/sso/test", get(sso_test))
        .route("/api/admin/erp/test", get(erp_test))
        .route("/api/admin/erp/import", post(erp_import))
        .route("/api/admin/erp/outbox", get(erp_outbox))
        .route("/api/admin/erp/retry", post(erp_retry))
        .route("/api/shifts", get(list_shifts).post(create_shift))
        .route("/api/shifts/assign", post(assign_shift))
        .route("/api/leaves", get(list_leaves).post(create_leave))
        .route("/api/leaves/{id}/decide", post(decide_leave))
        .route("/api/corrections", get(list_corrections).post(create_correction))
        .route("/api/corrections/{id}/decide", post(decide_correction))
        .route("/api/kiosk/qr", get(kiosk_qr))
}

const ROLES: [&str; 5] = ["SuperAdmin", "HRAdmin", "DeptSupervisor", "PayrollOfficer", "Member"];

fn role_valid(role: &str) -> bool {
    ROLES.contains(&role)
}

// ------------------------------------------------------------------ settings
async fn get_settings(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_manage_users() {
        return Err(forbidden());
    }
    let sso = oidc::load_config(&state.pool, &state.cfg.admin_token).await;
    let erp_cfg = erp::load_config(&state.pool, &state.cfg.admin_token).await;
    Ok(Json(json!({
        "org_mode": settings::org_mode(&state.pool).await,
        "sso": {
            "enabled": sso.enabled,
            "provider_name": sso.provider_name,
            "issuer_url": sso.issuer_url,
            "client_id": sso.client_id,
            "client_secret": settings::mask(&sso.client_secret),
            "redirect_uri": sso.redirect_uri,
            "role_claim": sso.role_claim,
            "role_map": sso.role_map,
            "default_role": sso.default_role,
        },
        "erp": {
            "mode": erp_cfg.mode.as_str(),
            "url": erp_cfg.url,
            "api_key": settings::mask(&erp_cfg.api_key),
            "db_name": erp_cfg.db_name,
            "login": erp_cfg.login,
        }
    })))
}

async fn put_settings(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(body): Json<Value>,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_manage_users() {
        return Err(forbidden());
    }

    if let Some(mode) = body["org_mode"].as_str() {
        if mode == "corporate" || mode == "academic" {
            settings::set(&state.pool, "org_mode", mode).await.map_err(internal)?;
        }
    }

    if let Some(sso) = body.get("sso") {
        for (json_key, setting_key) in [
            ("enabled", "sso_enabled"),
            ("provider_name", "sso_provider_name"),
            ("issuer_url", "sso_issuer_url"),
            ("client_id", "sso_client_id"),
            ("redirect_uri", "sso_redirect_uri"),
            ("role_claim", "sso_role_claim"),
            ("default_role", "sso_default_role"),
        ] {
            if let Some(value) = sso[json_key].as_str() {
                settings::set(&state.pool, setting_key, value).await.map_err(internal)?;
            }
            if let Some(value) = sso[json_key].as_bool() {
                settings::set(&state.pool, setting_key, if value { "1" } else { "0" })
                    .await
                    .map_err(internal)?;
            }
        }
        if let Some(secret) = sso["client_secret"].as_str() {
            if !secret.is_empty() && !secret.contains('•') {
                settings::set(
                    &state.pool,
                    "sso_client_secret",
                    &settings::encrypt_secret(&state.cfg.admin_token, secret),
                )
                .await
                .map_err(internal)?;
            }
        }
        if let Some(role_map) = sso.get("role_map") {
            settings::set(&state.pool, "sso_role_map", &role_map.to_string())
                .await
                .map_err(internal)?;
        }
    }

    if let Some(erp_body) = body.get("erp") {
        let lan_domain = state.cfg.lan_domain();
        if let Some(url) = erp_body["url"].as_str() {
            if !url.is_empty() {
                erp::require_lan(url, &lan_domain).map_err(|err| {
                    (axum::http::StatusCode::BAD_REQUEST, Json(json!({"error": format!("{err:#}")})))
                })?;
            }
            settings::set(&state.pool, "erp_url", url).await.map_err(internal)?;
        }
        for (json_key, setting_key) in [
            ("mode", "erp_mode"),
            ("db_name", "erp_db_name"),
            ("login", "erp_login"),
        ] {
            if let Some(value) = erp_body[json_key].as_str() {
                settings::set(&state.pool, setting_key, value).await.map_err(internal)?;
            }
        }
        if let Some(secret) = erp_body["api_key"].as_str() {
            if !secret.is_empty() && !secret.contains('•') {
                settings::set(
                    &state.pool,
                    "erp_api_key",
                    &settings::encrypt_secret(&state.cfg.admin_token, secret),
                )
                .await
                .map_err(internal)?;
            }
        }
    }

    Ok(Json(json!({"ok": true})))
}

// --------------------------------------------------------------------- users
async fn list_users(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_manage_users() {
        return Err(forbidden());
    }
    let rows: Vec<(i64, String, String, Option<i64>, bool)> = sqlx::query_as(
        "SELECT id, email, role, department_id, is_active FROM users ORDER BY email",
    )
    .fetch_all(&state.pool)
    .await
    .map_err(internal)?;
    Ok(Json(json!({"users": rows.iter().map(|(id, email, role, dep, active)| json!({
        "id": id, "email": email, "role": role, "department_id": dep, "is_active": active,
    })).collect::<Vec<_>>()})))
}

#[derive(Deserialize)]
pub struct NewUserBody {
    pub email: String,
    pub password: String,
    pub role: String,
    pub department_id: Option<i64>,
}

async fn create_user(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(body): Json<NewUserBody>,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_manage_users() {
        return Err(forbidden());
    }
    if !role_valid(&body.role) || body.password.len() < 8 {
        return Err((
            axum::http::StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({"error": "invalid_role_or_password"})),
        ));
    }
    let result = sqlx::query(
        "INSERT INTO users (email, password_hash, role, department_id) VALUES (?, ?, ?, ?)",
    )
    .bind(body.email.trim().to_lowercase())
    .bind(rbac::hash_password(&body.password))
    .bind(&body.role)
    .bind(body.department_id)
    .execute(&state.pool)
    .await;
    match result {
        Ok(row) => Ok(Json(json!({"ok": true, "id": row.last_insert_rowid()}))),
        Err(sqlx::Error::Database(err)) if err.is_unique_violation() => Err((
            axum::http::StatusCode::CONFLICT,
            Json(json!({"error": "email_exists"})),
        )),
        Err(err) => Err(internal(err)),
    }
}

#[derive(Deserialize)]
pub struct RoleBody {
    pub role: String,
}

async fn set_user_role(
    State(state): State<AppState>,
    headers: HeaderMap,
    Path(id): Path<i64>,
    Json(body): Json<RoleBody>,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_manage_users() {
        return Err(forbidden());
    }
    if !role_valid(&body.role) {
        return Err((
            axum::http::StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({"error": "invalid_role"})),
        ));
    }
    sqlx::query("UPDATE users SET role = ? WHERE id = ?")
        .bind(&body.role)
        .bind(id)
        .execute(&state.pool)
        .await
        .map_err(internal)?;
    Ok(Json(json!({"ok": true})))
}

// --------------------------------------------------------------- departments
async fn list_departments(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    auth_user(&headers, &state).await?;
    let rows: Vec<(i64, String)> = sqlx::query_as("SELECT id, name FROM departments ORDER BY name")
        .fetch_all(&state.pool)
        .await
        .map_err(internal)?;
    Ok(Json(json!({"departments": rows.iter().map(|(id, name)| json!({"id": id, "name": name})).collect::<Vec<_>>()})))
}

#[derive(Deserialize)]
pub struct DepartmentBody {
    pub name: String,
}

async fn create_department(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(body): Json<DepartmentBody>,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_manage_hr() {
        return Err(forbidden());
    }
    sqlx::query("INSERT INTO departments (name) SELECT ? WHERE NOT EXISTS (SELECT 1 FROM departments WHERE name = ?)")
        .bind(body.name.trim())
        .bind(body.name.trim())
        .execute(&state.pool)
        .await
        .map_err(internal)?;
    Ok(Json(json!({"ok": true})))
}

// ------------------------------------------------------------- kiosk tokens
async fn list_kiosk_tokens(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_manage_users() {
        return Err(forbidden());
    }
    let rows: Vec<(i64, String, bool, Option<String>)> =
        sqlx::query_as("SELECT id, label, is_active, last_seen FROM kiosk_tokens ORDER BY id")
            .fetch_all(&state.pool)
            .await
            .map_err(internal)?;
    Ok(Json(json!({"tokens": rows.iter().map(|(id, label, active, seen)| json!({
        "id": id, "label": label, "is_active": active, "last_seen": seen,
    })).collect::<Vec<_>>()})))
}

#[derive(Deserialize)]
pub struct KioskTokenBody {
    pub label: String,
}

async fn create_kiosk_token(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(body): Json<KioskTokenBody>,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_manage_users() {
        return Err(forbidden());
    }
    let token = hex::encode((0..24).map(|_| rand::random::<u8>()).collect::<Vec<u8>>());
    let token_hash = hex::encode(Sha256::digest(token.as_bytes()));
    sqlx::query("INSERT INTO kiosk_tokens (label, token_hash) VALUES (?, ?)")
        .bind(body.label.trim())
        .bind(token_hash)
        .execute(&state.pool)
        .await
        .map_err(internal)?;
    // Returned exactly once - only the hash is stored.
    Ok(Json(json!({"ok": true, "token": token})))
}

// ----------------------------------------------------------------- webhooks
async fn list_webhooks(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_manage_hr() {
        return Err(forbidden());
    }
    let rows: Vec<(i64, String, String, String, bool)> = sqlx::query_as(
        "SELECT id, label, url, event, is_active FROM webhooks ORDER BY id",
    )
    .fetch_all(&state.pool)
    .await
    .map_err(internal)?;
    Ok(Json(json!({"webhooks": rows.iter().map(|(id, label, url, event, active)| json!({
        "id": id, "label": label, "url": url, "event": event, "is_active": active,
    })).collect::<Vec<_>>()})))
}

#[derive(Deserialize)]
pub struct WebhookBody {
    pub label: String,
    pub url: String,
    pub secret: String,
    pub event: Option<String>,
}

async fn create_webhook(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(body): Json<WebhookBody>,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_manage_hr() {
        return Err(forbidden());
    }
    erp::require_lan(&body.url, &state.cfg.lan_domain()).map_err(|err| {
        (axum::http::StatusCode::BAD_REQUEST, Json(json!({"error": format!("{err:#}")})))
    })?;
    sqlx::query("INSERT INTO webhooks (label, url, secret, event) VALUES (?, ?, ?, ?)")
        .bind(body.label.trim())
        .bind(body.url.trim())
        .bind(&body.secret)
        .bind(body.event.unwrap_or_else(|| "punch".to_string()))
        .execute(&state.pool)
        .await
        .map_err(internal)?;
    Ok(Json(json!({"ok": true})))
}

// -------------------------------------------------------------------- SSO/ERP
async fn sso_test(State(state): State<AppState>, headers: HeaderMap) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_manage_users() {
        return Err(forbidden());
    }
    let report = oidc::test_discovery(&state.pool, &state.cfg.admin_token)
        .await
        .map_err(|err| (axum::http::StatusCode::BAD_GATEWAY, Json(json!({"error": format!("{err:#}")}))))?;
    Ok(Json(report))
}

async fn erp_test(State(state): State<AppState>, headers: HeaderMap) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_manage_hr() {
        return Err(forbidden());
    }
    let cfg = erp::load_config(&state.pool, &state.cfg.admin_token).await;
    if cfg.mode == erp::ErpMode::Disabled {
        return Err((axum::http::StatusCode::BAD_REQUEST, Json(json!({"error": "erp_disabled"}))));
    }
    erp::require_lan(&cfg.url, &state.cfg.lan_domain()).map_err(|err| {
        (axum::http::StatusCode::BAD_REQUEST, Json(json!({"error": format!("{err:#}")})))
    })?;
    let latency = match cfg.mode {
        erp::ErpMode::Dolibarr => erp::dolibarr::test_connection(&cfg).await,
        erp::ErpMode::Odoo => erp::odoo::test_connection(&cfg).await,
        erp::ErpMode::Disabled => unreachable!(),
    }
    .map_err(|err| (axum::http::StatusCode::BAD_GATEWAY, Json(json!({"error": format!("{err:#}")}))))?;
    Ok(Json(json!({"ok": true, "mode": cfg.mode.as_str(), "latency_ms": latency})))
}

async fn erp_import(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_manage_hr() {
        return Err(forbidden());
    }
    let cfg = erp::load_config(&state.pool, &state.cfg.admin_token).await;
    let imported = erp::import_employees(&state.pool, &cfg)
        .await
        .map_err(|err| (axum::http::StatusCode::BAD_GATEWAY, Json(json!({"error": format!("{err:#}")}))))?;
    Ok(Json(json!({"ok": true, "imported": imported})))
}

async fn erp_outbox(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_export_payroll() {
        return Err(forbidden());
    }
    let rows: Vec<(i64, String, String, i64, Option<String>, String)> = sqlx::query_as(
        "SELECT id, event, status, attempts, last_error, created_at FROM erp_sync_outbox ORDER BY id DESC LIMIT 100",
    )
    .fetch_all(&state.pool)
    .await
    .map_err(internal)?;
    let summary: (i64, i64, i64) = sqlx::query_as(
        "SELECT \
           COALESCE(SUM(status = 'pending'), 0), \
           COALESCE(SUM(status = 'sent'), 0), \
           COALESCE(SUM(status = 'failed'), 0) FROM erp_sync_outbox",
    )
    .fetch_one(&state.pool)
    .await
    .map_err(internal)?;
    Ok(Json(json!({
        "summary": {"pending": summary.0, "sent": summary.1, "failed": summary.2},
        "items": rows.iter().map(|(id, event, status, attempts, error, at)| json!({
            "id": id, "event": event, "status": status, "attempts": attempts,
            "last_error": error, "created_at": at,
        })).collect::<Vec<_>>(),
    })))
}

async fn erp_retry(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_manage_hr() {
        return Err(forbidden());
    }
    sqlx::query(
        "UPDATE erp_sync_outbox SET status = 'pending', next_attempt_at = datetime('now') \
         WHERE status IN ('failed', 'pending')",
    )
    .execute(&state.pool)
    .await
    .map_err(internal)?;
    let cfg = erp::load_config(&state.pool, &state.cfg.admin_token).await;
    let delivered = if cfg.mode == erp::ErpMode::Disabled {
        0
    } else {
        erp::process_batch(&state.pool, &cfg).await.unwrap_or(0)
    };
    Ok(Json(json!({"ok": true, "delivered_now": delivered})))
}

// -------------------------------------------------------------------- shifts
async fn list_shifts(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    auth_user(&headers, &state).await?;
    let rows: Vec<(i64, String, i64, i64, i64, i64)> = sqlx::query_as(
        "SELECT id, name, start_min, end_min, grace_min, target_min FROM shifts ORDER BY name",
    )
    .fetch_all(&state.pool)
    .await
    .map_err(internal)?;
    Ok(Json(json!({"shifts": rows.iter().map(|(id, name, start, end, grace, target)| json!({
        "id": id, "name": name, "start_min": start, "end_min": end,
        "grace_min": grace, "target_min": target,
        "overnight": end <= start,
    })).collect::<Vec<_>>()})))
}

#[derive(Deserialize)]
pub struct ShiftBody {
    pub name: String,
    pub start_min: i64,
    pub end_min: i64,
    pub grace_min: Option<i64>,
    pub target_min: Option<i64>,
}

async fn create_shift(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(body): Json<ShiftBody>,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_manage_hr() {
        return Err(forbidden());
    }
    if !(0..=1440).contains(&body.start_min) || !(0..=1440).contains(&body.end_min) {
        return Err((
            axum::http::StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({"error": "minutes_must_be_0_to_1440"})),
        ));
    }
    let (start, end) = time_engine::shift_window(body.start_min, body.end_min);
    sqlx::query(
        "INSERT INTO shifts (name, start_min, end_min, grace_min, target_min) VALUES (?, ?, ?, ?, ?)",
    )
    .bind(body.name.trim())
    .bind(start)
    .bind(end)
    .bind(body.grace_min.unwrap_or(10))
    .bind(body.target_min.unwrap_or(480))
    .execute(&state.pool)
    .await
    .map_err(internal)?;
    Ok(Json(json!({"ok": true})))
}

#[derive(Deserialize)]
pub struct AssignShiftBody {
    pub employee_id: i64,
    pub shift_id: i64,
    pub date_from: String,
    pub date_to: Option<String>,
}

async fn assign_shift(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(body): Json<AssignShiftBody>,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_manage_hr() {
        return Err(forbidden());
    }
    sqlx::query(
        "INSERT INTO shift_assignments (employee_id, shift_id, date_from, date_to) VALUES (?, ?, ?, ?)",
    )
    .bind(body.employee_id)
    .bind(body.shift_id)
    .bind(&body.date_from)
    .bind(&body.date_to)
    .execute(&state.pool)
    .await
    .map_err(internal)?;
    Ok(Json(json!({"ok": true})))
}

// -------------------------------------------------------------------- leaves
async fn list_leaves(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    let department_name: Option<String> = match user.department_id {
        Some(id) => sqlx::query_scalar("SELECT name FROM departments WHERE id = ?")
            .bind(id)
            .fetch_optional(&state.pool)
            .await
            .map_err(internal)?,
        None => None,
    };
    let rows: Vec<(i64, String, String, String, String, i64, String, String)> = sqlx::query_as(
        "SELECT l.id, e.code, e.full_name, l.date_from, l.date_to, l.days, l.status, t.code \
         FROM leave_requests l \
         JOIN employees e ON e.id = l.employee_id \
         JOIN leave_types t ON t.id = l.type_id \
         WHERE ? IS NULL OR ? = 'SuperAdmin' OR ? = 'HRAdmin' \
            OR e.department = ? OR e.id = (SELECT employee_id FROM users WHERE id = ?) \
         ORDER BY l.id DESC LIMIT 200",
    )
    .bind(department_name.as_deref())
    .bind(user.role.as_str())
    .bind(user.role.as_str())
    .bind(department_name.as_deref())
    .bind(user.id)
    .fetch_all(&state.pool)
    .await
    .map_err(internal)?;
    Ok(Json(json!({"leaves": rows.iter().map(|(id, code, name, from, to, days, status, kind)| json!({
        "id": id, "employee": code, "full_name": name, "date_from": from, "date_to": to,
        "days": days, "status": status, "type": kind,
    })).collect::<Vec<_>>()})))
}

#[derive(Deserialize)]
pub struct LeaveBody {
    pub employee_id: i64,
    pub type_id: i64,
    pub date_from: String,
    pub date_to: String,
    pub reason: Option<String>,
}

async fn create_leave(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(body): Json<LeaveBody>,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    let from = chrono::NaiveDate::parse_from_str(&body.date_from, "%Y-%m-%d").map_err(|_| {
        (axum::http::StatusCode::UNPROCESSABLE_ENTITY, Json(json!({"error": "invalid_date"})))
    })?;
    let to = chrono::NaiveDate::parse_from_str(&body.date_to, "%Y-%m-%d").map_err(|_| {
        (axum::http::StatusCode::UNPROCESSABLE_ENTITY, Json(json!({"error": "invalid_date"})))
    })?;
    if to < from {
        return Err((axum::http::StatusCode::UNPROCESSABLE_ENTITY, Json(json!({"error": "date_range_invalid"}))));
    }
    // Members can only request for themselves.
    if user.role == rbac::Role::Member {
        let own: Option<i64> = sqlx::query_scalar("SELECT employee_id FROM users WHERE id = ?")
            .bind(user.id)
            .fetch_one(&state.pool)
            .await
            .map_err(internal)?;
        if own != Some(body.employee_id) {
            return Err(forbidden());
        }
    }
    let days = (to - from).num_days() as i64 + 1;
    sqlx::query(
        "INSERT INTO leave_requests (employee_id, type_id, date_from, date_to, days, reason) VALUES (?, ?, ?, ?, ?, ?)",
    )
    .bind(body.employee_id)
    .bind(body.type_id)
    .bind(&body.date_from)
    .bind(&body.date_to)
    .bind(days)
    .bind(body.reason.as_deref())
    .execute(&state.pool)
    .await
    .map_err(internal)?;
    Ok(Json(json!({"ok": true, "days": days})))
}

#[derive(Deserialize)]
pub struct DecisionBody {
    pub approve: bool,
}

async fn decide_leave(
    State(state): State<AppState>,
    headers: HeaderMap,
    Path(id): Path<i64>,
    Json(body): Json<DecisionBody>,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_approve() {
        return Err(forbidden());
    }
    let leave: Option<(i64, String, String, String, Option<i64>)> = sqlx::query_as(
        "SELECT l.employee_id, l.date_from, l.date_to, t.code, \
                (SELECT u.id FROM users u WHERE u.employee_id = l.employee_id LIMIT 1) \
         FROM leave_requests l JOIN leave_types t ON t.id = l.type_id WHERE l.id = ?",
    )
    .bind(id)
    .fetch_optional(&state.pool)
    .await
    .map_err(internal)?;
    let Some((_employee_id, date_from, date_to, type_code, owner_user)) = leave else {
        return Err((axum::http::StatusCode::NOT_FOUND, Json(json!({"error": "leave_not_found"}))));
    };
    let status = if body.approve { "approved" } else { "rejected" };

    let _guard = state.audit_lock.lock().await;
    sqlx::query("UPDATE leave_requests SET status = ?, decided_by = ?, decided_at = datetime('now') WHERE id = ?")
        .bind(status)
        .bind(user.id)
        .bind(id)
        .execute(&state.pool)
        .await
        .map_err(internal)?;
    crate::audit::append(
        &state.pool,
        &user.email,
        &format!("leave_{status}"),
        &format!("leave {id} {date_from}->{date_to}"),
    )
    .await
    .map_err(internal)?;
    drop(_guard);

    if body.approve {
        let _ = erp::enqueue(
            &state.pool,
            "leave",
            json!({"date_from": date_from, "date_to": date_to, "leave_type": type_code}),
        )
        .await;
        if let Some(owner) = owner_user {
            let _ = state.presence.send(
                json!({"type": "leave", "employee_id": owner, "status": status}).to_string(),
            );
        }
    }
    Ok(Json(json!({"ok": true, "status": status})))
}

// ---------------------------------------------------------------- corrections
async fn list_corrections(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_approve() {
        return Err(forbidden());
    }
    let rows: Vec<(i64, String, String, Option<String>, Option<String>, String, String)> =
        sqlx::query_as(
            "SELECT c.id, e.code, c.reason, c.requested_in, c.requested_out, c.status, c.created_at \
             FROM punch_corrections c JOIN employees e ON e.id = c.employee_id \
             ORDER BY c.id DESC LIMIT 200",
        )
        .fetch_all(&state.pool)
        .await
        .map_err(internal)?;
    Ok(Json(json!({"corrections": rows.iter().map(|(id, code, reason, req_in, req_out, status, at)| json!({
        "id": id, "employee": code, "reason": reason, "requested_in": req_in,
        "requested_out": req_out, "status": status, "created_at": at,
    })).collect::<Vec<_>>()})))
}

#[derive(Deserialize)]
pub struct CorrectionBody {
    pub attendance_id: i64,
    pub requested_in: Option<String>,
    pub requested_out: Option<String>,
    pub reason: String,
}

async fn create_correction(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(body): Json<CorrectionBody>,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if body.reason.trim().is_empty() {
        return Err((axum::http::StatusCode::UNPROCESSABLE_ENTITY, Json(json!({"error": "reason_required"}))));
    }
    let owner: Option<i64> = sqlx::query_scalar("SELECT employee_id FROM attendance WHERE id = ?")
        .bind(body.attendance_id)
        .fetch_optional(&state.pool)
        .await
        .map_err(internal)?;
    let Some(owner) = owner else {
        return Err((axum::http::StatusCode::NOT_FOUND, Json(json!({"error": "attendance_not_found"}))));
    };
    if user.role == rbac::Role::Member {
        let own: Option<i64> = sqlx::query_scalar("SELECT employee_id FROM users WHERE id = ?")
            .bind(user.id)
            .fetch_one(&state.pool)
            .await
            .map_err(internal)?;
        if own != Some(owner) {
            return Err(forbidden());
        }
    }
    sqlx::query(
        "INSERT INTO punch_corrections (attendance_id, employee_id, requested_in, requested_out, reason) \
         VALUES (?, ?, ?, ?, ?)",
    )
    .bind(body.attendance_id)
    .bind(owner)
    .bind(body.requested_in.as_deref())
    .bind(body.requested_out.as_deref())
    .bind(body.reason.trim())
    .execute(&state.pool)
    .await
    .map_err(internal)?;
    Ok(Json(json!({"ok": true})))
}

async fn decide_correction(
    State(state): State<AppState>,
    headers: HeaderMap,
    Path(id): Path<i64>,
    Json(body): Json<DecisionBody>,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_approve() {
        return Err(forbidden());
    }
    let correction: Option<(i64, Option<String>, Option<String>)> = sqlx::query_as(
        "SELECT attendance_id, requested_in, requested_out FROM punch_corrections \
         WHERE id = ? AND status = 'pending'",
    )
    .bind(id)
    .fetch_optional(&state.pool)
    .await
    .map_err(internal)?;
    let Some((attendance_id, requested_in, requested_out)) = correction else {
        return Err((axum::http::StatusCode::NOT_FOUND, Json(json!({"error": "correction_not_found"}))));
    };

    let _guard = state.audit_lock.lock().await;
    let status = if body.approve { "approved" } else { "rejected" };
    sqlx::query("UPDATE punch_corrections SET status = ?, decided_by = ?, decided_at = datetime('now') WHERE id = ?")
        .bind(status)
        .bind(user.id)
        .bind(id)
        .execute(&state.pool)
        .await
        .map_err(internal)?;
    if body.approve {
        // The raw punch history stays in the audit chain; this appends a
        // signed correction record and adjusts the row.
        let (old_in, old_out): (Option<String>, Option<String>) =
            sqlx::query_as("SELECT check_in, check_out FROM attendance WHERE id = ?")
                .bind(attendance_id)
                .fetch_one(&state.pool)
                .await
                .map_err(internal)?;
        sqlx::query("UPDATE attendance SET check_in = COALESCE(?, check_in), check_out = COALESCE(?, check_out) WHERE id = ?")
            .bind(requested_in.as_deref())
            .bind(requested_out.as_deref())
            .bind(attendance_id)
            .execute(&state.pool)
            .await
            .map_err(internal)?;
        crate::audit::append(
            &state.pool,
            &user.email,
            "punch_correction_approved",
            &format!(
                "correction {id} attendance {attendance_id}: in {:?}->{:?} out {:?}->{:?}",
                old_in, requested_in, old_out, requested_out
            ),
        )
        .await
        .map_err(internal)?;
    } else {
        crate::audit::append(&state.pool, &user.email, "punch_correction_rejected", &format!("correction {id}"))
            .await
            .map_err(internal)?;
    }
    Ok(Json(json!({"ok": true, "status": status})))
}

// ----------------------------------------------------------------- kiosk QR
async fn kiosk_qr(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    let secret_hex = match settings::get(&state.pool, "kiosk_totp_secret").await {
        Some(value) => value,
        None => {
            let value = hex::encode((0..32).map(|_| rand::random::<u8>()).collect::<Vec<u8>>());
            settings::set(&state.pool, "kiosk_totp_secret", &value)
                .await
                .map_err(internal)?;
            value
        }
    };
    let secret = hex::decode(&secret_hex).unwrap_or_default();
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    Ok(Json(json!({
        "code": totp::code_at(&secret, now),
        "seconds_left": totp::seconds_left(now),
        "period": totp::STEP_SECONDS,
    })))
}
