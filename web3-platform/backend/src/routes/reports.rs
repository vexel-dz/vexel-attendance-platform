//! Localized exports, Merkle verification certificates and analytics.

use axum::{
    extract::{Query, State},
    http::{header, HeaderMap},
    response::{IntoResponse, Response},
    routing::get,
    Json, Router,
};
use rust_xlsxwriter::Workbook;
use serde::Deserialize;
use serde_json::{json, Value};

use crate::{
    merkle,
    routes::{auth_user, forbidden, internal, ApiError, AppState},
};

pub fn router() -> Router<AppState> {
    Router::new()
        .route("/api/admin/export.xlsx", get(export_xlsx))
        .route("/api/admin/report/print", get(print_report))
        .route("/api/admin/merkle/certificate", get(merkle_certificate))
        .route("/api/admin/analytics/anomalies", get(anomalies))
        .route("/api/admin/analytics/scorecards", get(scorecards))
}

#[derive(Deserialize)]
pub struct LangQuery {
    pub lang: Option<String>,
    pub index: Option<usize>,
}

fn lang_of(query: &LangQuery) -> &str {
    match query.lang.as_deref() {
        Some("fr") => "fr",
        Some("ar") => "ar",
        _ => "en",
    }
}

fn labels(lang: &str) -> [&'static str; 7] {
    match lang {
        "fr" => ["id", "code", "nom", "sens", "source", "horodatage", "secondes"],
        "ar" => ["المعرّف", "الرمز", "الاسم", "الاتجاه", "المصدر", "التاريخ", "الثواني"],
        _ => ["id", "code", "full_name", "direction", "source", "at", "worked_seconds"],
    }
}

type AttendanceRow = (i64, String, String, String, String, String, Option<i64>);

async fn attendance_rows(state: &AppState) -> Result<Vec<AttendanceRow>, ApiError> {
    sqlx::query_as(
        "SELECT a.id, e.code, e.full_name, a.direction, a.source, a.created_at, a.worked_seconds \
         FROM attendance a JOIN employees e ON e.id = a.employee_id ORDER BY a.id",
    )
    .fetch_all(&state.pool)
    .await
    .map_err(internal)
}

fn xlsx_error(err: rust_xlsxwriter::XlsxError) -> ApiError {
    internal(format!("xlsx: {err}"))
}

async fn export_xlsx(
    State(state): State<AppState>,
    headers: HeaderMap,
    Query(query): Query<LangQuery>,
) -> Result<Response, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_export_payroll() {
        return Err(forbidden());
    }
    let lang = lang_of(&query);
    let rows = attendance_rows(&state).await?;

    let mut workbook = Workbook::new_from_buffer();
    let bold = rust_xlsxwriter::Format::new().set_bold();
    let plain = rust_xlsxwriter::Format::new();
    let sheet = workbook.add_worksheet();
    if lang == "ar" {
        sheet.set_right_to_left();
    }
    for (col, label) in labels(lang).iter().enumerate() {
        sheet
            .write_string(0, col as u16, *label, &bold)
            .map_err(xlsx_error)?;
    }
    for (row_index, (id, code, name, direction, source, at, worked)) in rows.iter().enumerate() {
        let r = row_index as u32 + 1;
        sheet.write_number(r, 0, *id as f64, &plain).map_err(xlsx_error)?;
        sheet.write_string(r, 1, code, &plain).map_err(xlsx_error)?;
        sheet.write_string(r, 2, name, &plain).map_err(xlsx_error)?;
        sheet.write_string(r, 3, direction, &plain).map_err(xlsx_error)?;
        sheet.write_string(r, 4, source, &plain).map_err(xlsx_error)?;
        sheet.write_string(r, 5, at, &plain).map_err(xlsx_error)?;
        sheet
            .write_number(r, 6, worked.unwrap_or(0) as f64, &plain)
            .map_err(xlsx_error)?;
    }
    let bytes = workbook.close_to_buffer().map_err(xlsx_error)?;

    Ok((
        [
            (
                header::CONTENT_TYPE,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            (header::CONTENT_DISPOSITION, "attachment; filename=\"attendance.xlsx\""),
        ],
        bytes,
    )
        .into_response())
}

async fn print_report(
    State(state): State<AppState>,
    headers: HeaderMap,
    Query(query): Query<LangQuery>,
) -> Result<Response, ApiError> {
    auth_user(&headers, &state).await?;
    let lang = lang_of(&query);
    let rows = attendance_rows(&state).await?;
    let dir = if lang == "ar" { "rtl" } else { "ltr" };
    let title = match lang {
        "fr" => "Rapport de présence",
        "ar" => "تقرير الحضور",
        _ => "Attendance report",
    };
    let columns = labels(lang);
    let mut body = String::new();
    for (id, code, name, direction, source, at, worked) in &rows {
        body.push_str(&format!(
            "<tr><td>{id}</td><td>{code}</td><td>{name}</td><td>{direction}</td>\
             <td>{source}</td><td>{at}</td><td>{}</td></tr>",
            worked.unwrap_or(0)
        ));
    }
    let html = format!(
        "<!doctype html><html lang=\"{lang}\" dir=\"{dir}\"><head><meta charset=\"utf-8\">\
         <title>{title}</title><style>\
         body{{font-family:system-ui,'Noto Sans Arabic',sans-serif;margin:2rem;}}\
         table{{border-collapse:collapse;width:100%;}}th,td{{border:1px solid #999;padding:4px 8px;font-size:12px;}}\
         th{{background:#eee;}}@media print{{.no-print{{display:none}}}}</style></head><body>\
         <h1>{title}</h1><p>{}</p><table><thead><tr>{}</tr></thead><tbody>{body}</tbody></table>\
         <button class=\"no-print\" onclick=\"window.print()\">Print / Save as PDF</button>\
         </body></html>",
        chrono::Local::now().format("%Y-%m-%d %H:%M"),
        columns.iter().map(|c| format!("<th>{c}</th>")).collect::<String>(),
    );
    Ok(([(header::CONTENT_TYPE, "text/html; charset=utf-8")], html).into_response())
}

async fn merkle_certificate(
    State(state): State<AppState>,
    headers: HeaderMap,
    Query(query): Query<LangQuery>,
) -> Result<Response, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_export_payroll() {
        return Err(forbidden());
    }
    let index = query.index.unwrap_or(0);
    let leaves: Vec<(i64, String)> =
        sqlx::query_as("SELECT id, hash FROM audit_log ORDER BY id")
            .fetch_all(&state.pool)
            .await
            .map_err(internal)?;
    if index >= leaves.len() {
        return Err((
            axum::http::StatusCode::NOT_FOUND,
            Json(json!({"error": "index_out_of_range", "leaves": leaves.len()})),
        ));
    }
    let hashes: Vec<String> = leaves.iter().map(|(_, h)| h.clone()).collect();
    let root = merkle::merkle_root(&hashes);
    let proof = merkle::merkle_proof(&hashes, index).unwrap_or_default();
    let verified = merkle::verify_proof(&hashes[index], &proof, &root);

    let anchor: Option<(String, Option<String>, String)> = sqlx::query_as(
        "SELECT merkle_root, tx_hash, anchored_at FROM anchors WHERE last_id >= ? ORDER BY id LIMIT 1",
    )
    .bind(leaves[index].0)
    .fetch_optional(&state.pool)
    .await
    .map_err(internal)?;

    let contract = std::fs::read_to_string(&state.cfg.contract_address_file)
        .map(|v| v.trim().to_string())
        .unwrap_or_default();

    let certificate = json!({
        "certificate_version": 1,
        "generated_at": chrono::Local::now().to_rfc3339(),
        "audit_entry": {"id": leaves[index].0, "hash": leaves[index].1},
        "leaf_index": index,
        "merkle_root": root,
        "proof": proof.iter().map(|(sibling, left)| json!({"sibling": sibling, "left": left})).collect::<Vec<_>>(),
        "locally_verified": verified,
        "anchor": anchor.map(|(anchor_root, tx_hash, at)| json!({
            "anchored_root": anchor_root,
            "root_matches": anchor_root == root,
            "tx_hash": tx_hash,
            "anchored_at": at,
        })),
        "chain": {"chain_id": state.cfg.chain_id, "contract": contract},
    });
    Ok((
        [
            (header::CONTENT_TYPE, "application/json"),
            (
                header::CONTENT_DISPOSITION,
                "attachment; filename=\"merkle-certificate.json\"",
            ),
        ],
        certificate.to_string(),
    )
        .into_response())
}

async fn anomalies(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_approve() {
        return Err(forbidden());
    }

    let unexcused: Vec<(String, String)> = sqlx::query_as(
        "SELECT e.code, e.full_name FROM employees e \
         WHERE e.is_active = 1 \
           AND NOT EXISTS (SELECT 1 FROM attendance a WHERE a.employee_id = e.id AND a.created_at >= date('now')) \
           AND NOT EXISTS (SELECT 1 FROM leave_requests l WHERE l.employee_id = e.id AND l.status = 'approved' \
                           AND date('now') BETWEEN l.date_from AND l.date_to) \
         ORDER BY e.full_name LIMIT 50",
    )
    .fetch_all(&state.pool)
    .await
    .map_err(internal)?;

    let missed_checkout: Vec<(String, String, String)> = sqlx::query_as(
        "SELECT e.code, e.full_name, a.created_at FROM attendance a JOIN employees e ON e.id = a.employee_id \
         WHERE a.direction = 'in' \
           AND NOT EXISTS (SELECT 1 FROM attendance b WHERE b.employee_id = a.employee_id \
                           AND b.direction = 'out' AND b.id > a.id) \
           AND a.created_at < date('now') ORDER BY a.created_at DESC LIMIT 50",
    )
    .fetch_all(&state.pool)
    .await
    .map_err(internal)?;

    let tardiness: Vec<(String, String, i64)> = sqlx::query_as(
        "SELECT e.code, e.full_name, COUNT(*) FROM attendance a JOIN employees e ON e.id = a.employee_id \
         WHERE a.late_minutes > 0 AND a.created_at >= date('now', '-7 days') \
         GROUP BY e.id HAVING COUNT(*) >= 3 ORDER BY COUNT(*) DESC",
    )
    .fetch_all(&state.pool)
    .await
    .map_err(internal)?;

    Ok(Json(json!({
        "unexcused_absence": unexcused.iter().map(|(c, n)| json!({"code": c, "name": n})).collect::<Vec<_>>(),
        "missed_checkout": missed_checkout.iter().map(|(c, n, at)| json!({"code": c, "name": n, "since": at})).collect::<Vec<_>>(),
        "repeated_tardiness": tardiness.iter().map(|(c, n, count)| json!({"code": c, "name": n, "late_count_7d": count})).collect::<Vec<_>>(),
    })))
}

async fn scorecards(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    let user = auth_user(&headers, &state).await?;
    if !user.role.can_approve() && !user.role.can_export_payroll() {
        return Err(forbidden());
    }
    let rows: Vec<(String, i64, i64, i64)> = sqlx::query_as(
        "SELECT COALESCE(e.department, '-') AS department, \
                COUNT(DISTINCT e.id), \
                COALESCE(SUM(CASE WHEN a.id IS NOT NULL THEN 1 ELSE 0 END), 0), \
                COALESCE(SUM(CASE WHEN a.late_minutes > 0 THEN 1 ELSE 0 END), 0) \
         FROM employees e \
         LEFT JOIN attendance a ON a.employee_id = e.id AND a.created_at >= date('now') \
         WHERE e.is_active = 1 GROUP BY department ORDER BY department",
    )
    .fetch_all(&state.pool)
    .await
    .map_err(internal)?;
    Ok(Json(json!({
        "scorecards": rows.iter().map(|(department, employees, punches, late)| json!({
            "department": department,
            "employees": employees,
            "punches_today": punches,
            "late_today": late,
            "discipline_score": if *punches == 0 { 100 } else { (100 - (late * 100 / punches)).max(0) },
        })).collect::<Vec<_>>(),
    })))
}
