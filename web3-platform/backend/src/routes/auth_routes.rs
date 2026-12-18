//! Local credential login (fail-safe fallback) and the Casdoor OIDC entry
//! points. The local password/PIN login always stays available for
//! SuperAdmin recovery and kiosk operation.

use axum::{
    extract::{Query, State},
    http::{HeaderMap, StatusCode},
    routing::{get, post},
    Json, Router,
};
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

use crate::{
    auth::oidc,
    rbac,
    routes::{auth_user, internal, unauthorized, ApiError, AppState},
};

pub fn router() -> Router<AppState> {
    Router::new()
        .route("/api/auth/login", post(login))
        .route("/api/auth/logout", post(logout))
        .route("/api/auth/sso/config", get(sso_config))
        .route("/api/auth/sso/login", get(sso_login))
        .route("/api/auth/sso/callback", get(sso_callback))
}

#[derive(Deserialize)]
pub struct LoginBody {
    pub email: String,
    pub password: String,
}

async fn login(
    State(state): State<AppState>,
    Json(body): Json<LoginBody>,
) -> Result<Json<Value>, ApiError> {
    let email = body.email.trim().to_lowercase();
    let user: Option<(i64, String, String, Option<i64>)> = sqlx::query_as(
        "SELECT id, email, password_hash, department_id FROM users WHERE email = ? AND is_active = 1",
    )
    .bind(&email)
    .fetch_optional(&state.pool)
    .await
    .map_err(internal)?;

    let Some((id, email, password_hash, department_id)) = user else {
        return Err(unauthorized());
    };
    if !rbac::verify_password(&body.password, &password_hash) {
        return Err(unauthorized());
    }

    let role: String = sqlx::query_scalar("SELECT role FROM users WHERE id = ?")
        .bind(id)
        .fetch_one(&state.pool)
        .await
        .map_err(internal)?;
    let token = oidc::create_session(&state.pool, id).await.map_err(internal)?;
    Ok(Json(json!({
        "token": token, "email": email, "role": role, "department_id": department_id,
    })))
}

async fn logout(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Value>, ApiError> {
    auth_user(&headers, &state).await?;
    if let Some(token) = headers
        .get(axum::http::header::AUTHORIZATION)
        .and_then(|v| v.to_str().ok())
        .and_then(|v| v.strip_prefix("Bearer "))
    {
        let token_hash = hex::encode(Sha256::digest(token.as_bytes()));
        sqlx::query("DELETE FROM sessions WHERE token_hash = ?")
            .bind(token_hash)
            .execute(&state.pool)
            .await
            .map_err(internal)?;
    }
    Ok(Json(json!({"ok": true})))
}

async fn sso_config(State(state): State<AppState>) -> Json<Value> {
    let cfg = oidc::load_config(&state.pool, &state.cfg.admin_token).await;
    Json(json!({"enabled": cfg.enabled, "provider_name": cfg.provider_name}))
}

async fn sso_login(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    let url = oidc::login_url(&state.pool, &state.cfg.admin_token)
        .await
        .map_err(|err| {
            (
                StatusCode::BAD_REQUEST,
                Json(json!({"error": format!("{err:#}")})),
            )
        })?;
    Ok(Json(json!({"redirect_url": url})))
}

#[derive(Deserialize)]
pub struct SsoCallbackQuery {
    pub code: String,
    pub state: String,
}

async fn sso_callback(
    State(state): State<AppState>,
    Query(query): Query<SsoCallbackQuery>,
) -> Result<Json<Value>, ApiError> {
    let (token, email, role) =
        oidc::complete_login(&state.pool, &state.cfg.admin_token, &query.code, &query.state)
            .await
            .map_err(|err| {
                (
                    StatusCode::BAD_REQUEST,
                    Json(json!({"error": format!("{err:#}")})),
                )
            })?;
    Ok(Json(json!({"token": token, "email": email, "role": role})))
}
