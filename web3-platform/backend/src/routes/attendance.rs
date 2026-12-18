use axum::{extract::State, http::{HeaderMap, StatusCode}, Json};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

use crate::{audit, fencing, routes::AppState, time_engine};

type ApiError = (StatusCode, Json<Value>);

fn internal(err: impl std::fmt::Display) -> ApiError {
    tracing::error!("database error: {err}");
    (
        StatusCode::INTERNAL_SERVER_ERROR,
        Json(json!({"error": "internal_error"})),
    )
}

#[derive(Deserialize)]
pub struct PunchRequest {
    pub employee_code: String,
    /// "in" | "out" | omitted/"auto" (toggles based on the last punch).
    pub direction: Option<String>,
    pub source: Option<String>,
}

#[derive(Serialize)]
pub struct PunchReceipt {
    pub ok: bool,
    pub punch_id: i64,
    pub employee: String,
    pub direction: String,
    pub at: String,
    pub receipt_hash: String,
}

/// POST /api/attendance/punch - universal kiosk punch with cryptographic receipt.
pub async fn punch(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(req): Json<PunchRequest>,
) -> Result<Json<PunchReceipt>, ApiError> {
    // LAN subnet fencing + optional authorized-kiosk token.
    let ip = fencing::client_ip(&headers);
    if !fencing::ip_allowed(&ip, &state.cfg.allowed_cidrs) {
        return Err((
            StatusCode::FORBIDDEN,
            Json(json!({"error": "ip_not_allowed", "ip": ip})),
        ));
    }
    if state.cfg.require_kiosk_token {
        let provided = headers
            .get("x-kiosk-token")
            .and_then(|v| v.to_str().ok())
            .unwrap_or("");
        let token_hash = hex::encode(Sha256::digest(provided.as_bytes()));
        let known: Option<i64> =
            sqlx::query_scalar("SELECT id FROM kiosk_tokens WHERE token_hash = ? AND is_active = 1")
                .bind(&token_hash)
                .fetch_optional(&state.pool)
                .await
                .map_err(internal)?;
        if known.is_none() {
            return Err((
                StatusCode::UNAUTHORIZED,
                Json(json!({"error": "kiosk_token_required"})),
            ));
        }
        let _ = sqlx::query("UPDATE kiosk_tokens SET last_seen = datetime('now') WHERE token_hash = ?")
            .bind(&token_hash)
            .execute(&state.pool)
            .await;
    }

    let code = req.employee_code.trim().to_uppercase();
    let employee: Option<(i64, String)> =
        sqlx::query_as("SELECT id, code FROM employees WHERE code = ? AND is_active = 1")
            .bind(&code)
            .fetch_optional(&state.pool)
            .await
            .map_err(internal)?;
    let Some((employee_id, employee_code)) = employee else {
        return Err((StatusCode::NOT_FOUND, Json(json!({"error": "unknown_employee"}))));
    };

    let direction = match req.direction.as_deref().unwrap_or("auto") {
        "in" => "in".to_string(),
        "out" => "out".to_string(),
        _ => {
            let last: Option<String> = sqlx::query_scalar(
                "SELECT direction FROM attendance WHERE employee_id = ? ORDER BY id DESC LIMIT 1",
            )
            .bind(employee_id)
            .fetch_optional(&state.pool)
            .await
            .map_err(internal)?;
            if last.as_deref() == Some("in") { "out" } else { "in" }.to_string()
        }
    };

    if direction == "out" {
        let open: Option<i64> = sqlx::query_scalar(
            "SELECT id FROM attendance WHERE employee_id = ? AND direction = 'in' \
             AND created_at >= date('now') ORDER BY id DESC LIMIT 1",
        )
        .bind(employee_id)
        .fetch_optional(&state.pool)
        .await
        .map_err(internal)?;
        if open.is_none() {
            return Err((
                StatusCode::CONFLICT,
                Json(json!({"error": "no_open_checkin"})),
            ));
        }
    }

    let source = req.source.unwrap_or_else(|| "kiosk".to_string());

    // Hash-chained audit entry + punch row, serialized by the audit lock.
    // RETURNING avoids a racy "latest row" read for the punch id.
    let (receipt_hash, punch_id, at) = {
        let _guard = state.audit_lock.lock().await;
        let hash = audit::append(&state.pool, "kiosk", "punch", &format!("{employee_code} {direction}"))
            .await
            .map_err(internal)?;
        let (id, at): (i64, String) = sqlx::query_as(
            "INSERT INTO attendance (employee_id, direction, source) VALUES (?, ?, ?) \
             RETURNING id, created_at",
        )
        .bind(employee_id)
        .bind(&direction)
        .bind(&source)
        .fetch_one(&state.pool)
        .await
        .map_err(internal)?;
        (hash, id, at)
    };

    if direction == "out" {
        let first_in: Option<String> = sqlx::query_scalar(
            "SELECT MIN(created_at) FROM attendance WHERE employee_id = ? AND direction = 'in' \
             AND created_at >= date('now')",
        )
        .bind(employee_id)
        .fetch_one(&state.pool)
        .await
        .map_err(internal)?;
        if let Some(first_in) = first_in {
            let seconds: Option<i64> = sqlx::query_scalar(
                "SELECT CAST((julianday('now') - julianday(?)) * 86400 AS INTEGER)",
            )
            .bind(&first_in)
            .fetch_one(&state.pool)
            .await
            .map_err(internal)?;
            sqlx::query("UPDATE attendance SET worked_seconds = ? WHERE id = ?")
                .bind(seconds)
                .bind(punch_id)
                .execute(&state.pool)
                .await
                .map_err(internal)?;
        }
    }

    let _ = recompute_metrics(&state.pool, punch_id).await;

    let _ = state.presence.send(
        json!({"type": "punch", "employee": employee_code, "direction": direction, "at": at})
            .to_string(),
    );

    Ok(Json(PunchReceipt {
        ok: true,
        punch_id,
        employee: employee_code,
        direction,
        at,
        receipt_hash,
    }))
}

#[derive(Deserialize)]
pub struct EmployeeRequest {
    pub code: String,
    pub full_name: String,
    pub department: Option<String>,
    /// Output of the in-browser WASM face model (never an image).
    pub face_embedding: Option<Vec<f32>>,
    /// WebAuthn credential id produced by the browser fingerprint reader.
    pub webauthn_credential: Option<String>,
    /// Opaque template from the USB bridge.
    pub fingerprint_template: Option<String>,
}

/// POST /api/employees - 10-second enrollment from any browser.
pub async fn create_employee(
    State(state): State<AppState>,
    Json(req): Json<EmployeeRequest>,
) -> Result<Json<Value>, ApiError> {
    let code = req.code.trim().to_uppercase();
    if code.is_empty() || req.full_name.trim().is_empty() {
        return Err((
            StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({"error": "code_and_name_required"})),
        ));
    }
    let face_blob = req
        .face_embedding
        .as_ref()
        .map(|v| serde_json::to_vec(v).unwrap_or_default());
    let webauthn = req
        .webauthn_credential
        .as_ref()
        .map(|c| serde_json::to_string(&vec![c]).unwrap_or_default());

    let result = sqlx::query(
        "INSERT INTO employees (code, full_name, department, face_embedding, webauthn_credentials, fingerprint_template) \
         VALUES (?, ?, ?, ?, ?, ?)",
    )
    .bind(&code)
    .bind(req.full_name.trim())
    .bind(req.department.as_deref())
    .bind(face_blob)
    .bind(webauthn)
    .bind(req.fingerprint_template.as_deref())
    .execute(&state.pool)
    .await;

    match result {
        Ok(row) => {
            let _guard = state.audit_lock.lock().await;
            let _ = audit::append(&state.pool, "enroll", "employee_created", &code).await;
            Ok(Json(json!({"ok": true, "id": row.last_insert_rowid(), "code": code})))
        }
        Err(sqlx::Error::Database(err)) if err.is_unique_violation() => Err((
            StatusCode::CONFLICT,
            Json(json!({"error": "employee_code_exists"})),
        )),
        Err(err) => Err(internal(err)),
    }
}

/// GET /api/employees
pub async fn list_employees(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    let rows: Vec<(i64, String, String, Option<String>, bool, bool, bool)> = sqlx::query_as(
        "SELECT id, code, full_name, department, is_active, \
                face_embedding IS NOT NULL, webauthn_credentials IS NOT NULL \
         FROM employees ORDER BY full_name",
    )
    .fetch_all(&state.pool)
    .await
    .map_err(internal)?;
    Ok(Json(json!({
        "employees": rows.iter().map(|(id, code, name, dept, active, has_face, has_webauthn)| json!({
            "id": id, "code": code, "full_name": name, "department": dept,
            "is_active": active, "has_face": has_face, "has_webauthn": has_webauthn,
        })).collect::<Vec<_>>()
    })))
}

/// GET /api/attendance/today - kiosk + dashboard feed.
pub async fn today(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    let rows: Vec<(i64, String, String, String, String, Option<i64>)> = sqlx::query_as(
        "SELECT a.id, e.code, e.full_name, a.direction, a.created_at, a.worked_seconds \
         FROM attendance a JOIN employees e ON e.id = a.employee_id \
         WHERE a.created_at >= date('now') ORDER BY a.id DESC",
    )
    .fetch_all(&state.pool)
    .await
    .map_err(internal)?;
    Ok(Json(json!({
        "punches": rows.iter().map(|(id, code, name, dir, at, worked)| json!({
            "id": id, "code": code, "full_name": name, "direction": dir,
            "at": at, "worked_seconds": worked,
        })).collect::<Vec<_>>()
    })))
}

// --------------------------------------------------------------------------
// Break tracking, on-duty missions and shift-aware metrics.
// --------------------------------------------------------------------------

fn to_minutes(value: &str) -> i64 {
    let mut parts = value.split(':');
    let hours: i64 = parts.next().unwrap_or("0").parse().unwrap_or(0);
    let minutes: i64 = parts.next().unwrap_or("0").parse().unwrap_or(0);
    hours * 60 + minutes
}

/// Recompute late minutes, worked seconds and tiered overtime for one row
/// using its shift assignment (overnight-aware, see `time_engine`).
pub async fn recompute_metrics(pool: &sqlx::SqlitePool, attendance_id: i64) -> sqlx::Result<()> {
    let row: Option<(i64, String, Option<String>, Option<String>, i64)> = sqlx::query_as(
        "SELECT employee_id, work_date, check_in, check_out, break_seconds FROM attendance WHERE id = ?",
    )
    .bind(attendance_id)
    .fetch_optional(pool)
    .await?;
    let Some((employee_id, work_date, check_in, check_out, break_seconds)) = row else {
        return Ok(());
    };
    let shift: Option<(i64, i64, i64)> = sqlx::query_as(
        "SELECT s.start_min, s.end_min, s.grace_min FROM shift_assignments a \
         JOIN shifts s ON s.id = a.shift_id \
         WHERE a.employee_id = ? AND a.date_from <= ? AND (a.date_to IS NULL OR a.date_to >= ?) \
         ORDER BY a.date_from DESC LIMIT 1",
    )
    .bind(employee_id)
    .bind(&work_date)
    .bind(&work_date)
    .fetch_optional(pool)
    .await?;
    let Some((start_min, end_min, grace)) = shift else {
        return Ok(());
    };

    let late = check_in
        .as_deref()
        .map(|value| time_engine::late_minutes(to_minutes(value), start_min, grace))
        .unwrap_or(0);

    let Some(out) = check_out.as_deref() else {
        sqlx::query("UPDATE attendance SET late_minutes = ? WHERE id = ?")
            .bind(late)
            .bind(attendance_id)
            .execute(pool)
            .await?;
        return Ok(());
    };

    let weekend: i64 = sqlx::query_scalar(
        "SELECT CASE WHEN CAST(strftime('%w', ?) AS INTEGER) IN (0, 6) THEN 1 ELSE 0 END",
    )
    .bind(&work_date)
    .fetch_one(pool)
    .await?;
    let night = start_min >= 21 * 60 || start_min < 6 * 60;
    let (ot_regular, ot_night, ot_weekend) =
        time_engine::overtime_breakdown(to_minutes(out), end_min, grace, weekend == 1, night);

    let worked_seconds = check_in
        .as_deref()
        .map(|value| {
            time_engine::worked_minutes(to_minutes(value), to_minutes(out), break_seconds / 60) * 60
        })
        .unwrap_or(0);

    sqlx::query(
        "UPDATE attendance SET late_minutes = ?, overtime_regular = ?, overtime_night = ?, \
         overtime_weekend = ?, worked_seconds = ? WHERE id = ?",
    )
    .bind(late)
    .bind(ot_regular)
    .bind(ot_night)
    .bind(ot_weekend)
    .bind(worked_seconds)
    .bind(attendance_id)
    .execute(pool)
    .await?;
    Ok(())
}

async fn open_attendance_id(state: &AppState, employee_code: &str) -> Result<Option<i64>, ApiError> {
    sqlx::query_scalar(
        "SELECT a.id FROM attendance a JOIN employees e ON e.id = a.employee_id \
         WHERE e.code = ? AND a.direction = 'in' AND a.created_at >= date('now') \
         ORDER BY a.id DESC LIMIT 1",
    )
    .bind(employee_code.trim().to_uppercase())
    .fetch_optional(&state.pool)
    .await
    .map_err(internal)
}

#[derive(Deserialize)]
pub struct BreakRequest {
    pub employee_code: String,
}

/// POST /api/attendance/break/start
pub async fn break_start(
    State(state): State<AppState>,
    Json(req): Json<BreakRequest>,
) -> Result<Json<Value>, ApiError> {
    let Some(id) = open_attendance_id(&state, &req.employee_code).await? else {
        return Err((StatusCode::CONFLICT, Json(json!({"error": "no_open_checkin"}))));
    };
    sqlx::query("UPDATE attendance SET break_start = time('now') WHERE id = ?")
        .bind(id)
        .execute(&state.pool)
        .await
        .map_err(internal)?;
    Ok(Json(json!({"ok": true, "attendance_id": id})))
}

/// POST /api/attendance/break/end - accumulates break seconds on the row.
pub async fn break_end(
    State(state): State<AppState>,
    Json(req): Json<BreakRequest>,
) -> Result<Json<Value>, ApiError> {
    let Some(id) = open_attendance_id(&state, &req.employee_code).await? else {
        return Err((StatusCode::CONFLICT, Json(json!({"error": "no_open_checkin"}))));
    };
    let started: Option<String> =
        sqlx::query_scalar("SELECT break_start FROM attendance WHERE id = ?")
            .bind(id)
            .fetch_one(&state.pool)
            .await
            .map_err(internal)?;
    let Some(started) = started else {
        return Err((StatusCode::CONFLICT, Json(json!({"error": "no_break_started"}))));
    };
    let mut seconds: i64 = sqlx::query_scalar(
        "SELECT CAST((julianday(time('now')) - julianday(?)) * 86400 AS INTEGER)",
    )
    .bind(&started)
    .fetch_one(&state.pool)
    .await
    .map_err(internal)?;
    if seconds < 0 {
        seconds += 86400;
    }
    sqlx::query(
        "UPDATE attendance SET break_end = time('now'), break_start = NULL, \
         break_seconds = break_seconds + ? WHERE id = ?",
    )
    .bind(seconds)
    .bind(id)
    .execute(&state.pool)
    .await
    .map_err(internal)?;
    Ok(Json(json!({"ok": true, "attendance_id": id, "break_seconds": seconds})))
}

#[derive(Deserialize)]
pub struct OnDutyRequest {
    pub employee_code: String,
    pub on_duty: bool,
}

/// POST /api/attendance/on-duty - field mission / external visit flag.
pub async fn on_duty(
    State(state): State<AppState>,
    Json(req): Json<OnDutyRequest>,
) -> Result<Json<Value>, ApiError> {
    let Some(id) = open_attendance_id(&state, &req.employee_code).await? else {
        return Err((StatusCode::CONFLICT, Json(json!({"error": "no_open_checkin"}))));
    };
    sqlx::query("UPDATE attendance SET on_duty = ? WHERE id = ?")
        .bind(if req.on_duty { 1 } else { 0 })
        .bind(id)
        .execute(&state.pool)
        .await
        .map_err(internal)?;
    Ok(Json(json!({"ok": true, "attendance_id": id, "on_duty": req.on_duty})))
}
