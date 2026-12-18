use axum::{
    extract::{Query, State},
    http::{header, HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    Json,
};
use serde::Deserialize;
use serde_json::{json, Value};

use crate::{audit, merkle, routes::AppState};

type ApiError = (StatusCode, Json<Value>);

fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    a.iter().zip(b).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
}

fn authorized(headers: &HeaderMap, state: &AppState) -> bool {
    let Some(value) = headers.get(header::AUTHORIZATION) else {
        return false;
    };
    let Ok(value) = value.to_str() else {
        return false;
    };
    let Some(token) = value.strip_prefix("Bearer ") else {
        return false;
    };
    constant_time_eq(token.as_bytes(), state.cfg.admin_token.as_bytes())
}

fn unauthorized() -> ApiError {
    (StatusCode::UNAUTHORIZED, Json(json!({"error": "unauthorized"})))
}

fn internal(err: impl std::fmt::Display) -> ApiError {
    tracing::error!("database error: {err}");
    (
        StatusCode::INTERNAL_SERVER_ERROR,
        Json(json!({"error": "internal_error"})),
    )
}

/// GET /api/admin/audit/verify - tamper-audit checker over the hash chain.
pub async fn audit_verify(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    if !authorized(&headers, &state) {
        return Err(unauthorized());
    }
    let (ok, checked, first_bad_id) = audit::verify_chain(&state.pool).await.map_err(internal)?;
    Ok(Json(json!({"ok": ok, "checked": checked, "first_bad_id": first_bad_id})))
}

#[derive(Deserialize)]
pub struct ProofQuery {
    pub index: usize,
}

/// GET /api/admin/merkle/proof?index=N - proof for one audit entry + local verification.
pub async fn merkle_proof(
    State(state): State<AppState>,
    headers: HeaderMap,
    Query(query): Query<ProofQuery>,
) -> Result<Json<Value>, ApiError> {
    if !authorized(&headers, &state) {
        return Err(unauthorized());
    }
    let leaves: Vec<String> = sqlx::query_scalar("SELECT hash FROM audit_log ORDER BY id")
        .fetch_all(&state.pool)
        .await
        .map_err(internal)?;
    if query.index >= leaves.len() {
        return Err((
            StatusCode::NOT_FOUND,
            Json(json!({"error": "index_out_of_range", "leaves": leaves.len()})),
        ));
    }
    let root = merkle::merkle_root(&leaves);
    let proof = merkle::merkle_proof(&leaves, query.index).unwrap_or_default();
    let verified = merkle::verify_proof(&leaves[query.index], &proof, &root);
    Ok(Json(json!({
        "index": query.index,
        "leaf": leaves[query.index],
        "root": root,
        "proof": proof.iter().map(|(sibling, left)| json!({"sibling": sibling, "left": left})).collect::<Vec<_>>(),
        "verified": verified,
    })))
}

/// GET /api/admin/anchors - Merkle roots already anchored on-chain.
pub async fn anchors(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    if !authorized(&headers, &state) {
        return Err(unauthorized());
    }
    let rows: Vec<(i64, String, i64, i64, Option<String>, String)> = sqlx::query_as(
        "SELECT id, merkle_root, leaf_count, last_id, tx_hash, anchored_at FROM anchors ORDER BY id DESC",
    )
    .fetch_all(&state.pool)
    .await
    .map_err(internal)?;
    Ok(Json(json!({
        "anchors": rows.iter().map(|(id, root, count, last_id, tx, at)| json!({
            "id": id, "merkle_root": root, "leaf_count": count,
            "last_audit_id": last_id, "tx_hash": tx, "anchored_at": at,
        })).collect::<Vec<_>>()
    })))
}

/// GET /api/admin/contract - address deployed by the contract-deploy service.
pub async fn contract(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    if !authorized(&headers, &state) {
        return Err(unauthorized());
    }
    let address = std::fs::read_to_string(&state.cfg.contract_address_file)
        .map(|v| v.trim().to_string())
        .unwrap_or_default();
    Ok(Json(json!({"address": address, "chain_id": state.cfg.chain_id})))
}

/// GET /api/admin/export.csv?lang=en|fr|ar - localized attendance report export.
#[derive(Deserialize)]
pub struct ExportQuery {
    pub lang: Option<String>,
}

fn csv_headers(lang: &str) -> [&'static str; 7] {
    match lang {
        "fr" => ["id", "code", "nom", "sens", "source", "horodatage", "secondes_travaillees"],
        "ar" => ["المعرّف", "الرمز", "الاسم", "الاتجاه", "المصدر", "التاريخ", "الثواني_العملية"],
        _ => ["id", "code", "full_name", "direction", "source", "at", "worked_seconds"],
    }
}

pub async fn export_csv(
    State(state): State<AppState>,
    headers: HeaderMap,
    Query(params): Query<ExportQuery>,
) -> Result<Response, ApiError> {
    if !authorized(&headers, &state) {
        return Err(unauthorized());
    }
    let rows: Vec<(i64, String, String, String, String, String, Option<i64>)> = sqlx::query_as(
        "SELECT a.id, e.code, e.full_name, a.direction, a.source, a.created_at, a.worked_seconds \
         FROM attendance a JOIN employees e ON e.id = a.employee_id ORDER BY a.id",
    )
    .fetch_all(&state.pool)
    .await
    .map_err(internal)?;

    let lang = params.lang.as_deref().unwrap_or("en");
    // UTF-8 BOM so Excel opens Arabic/French headers correctly.
    let mut csv = String::from("\u{feff}");
    csv.push_str(&csv_headers(lang).join(";"));
    csv.push('\n');
    for (id, code, name, direction, source, at, worked) in rows {
        csv.push_str(&format!(
            "{id};{code};{};{direction};{source};{at};{}\n",
            name.replace(';', " "),
            worked.map(|w| w.to_string()).unwrap_or_default()
        ));
    }
    Ok((
        [
            (header::CONTENT_TYPE, "text/csv; charset=utf-8"),
            (header::CONTENT_DISPOSITION, "attachment; filename=\"attendance.csv\""),
        ],
        csv,
    )
        .into_response())
}
