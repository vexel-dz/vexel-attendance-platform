pub mod admin;
pub mod attendance;
pub mod auth_routes;
pub mod reports;
pub mod suite;

use std::sync::Arc;

use axum::{
    extract::{ws::Message, State, WebSocketUpgrade},
    response::IntoResponse,
    routing::{get, post},
    Router,
};
use futures_util::{SinkExt, StreamExt};
use sqlx::SqlitePool;
use tokio::sync::{broadcast, Mutex};

use crate::{config::Config, rbac::AuthUser};

#[derive(Clone)]
pub struct AppState {
    pub pool: SqlitePool,
    pub cfg: Arc<Config>,
    /// Serializes audit appends so the hash chain cannot fork.
    pub audit_lock: Arc<Mutex<()>>,
    /// Live presence board feed (JSON strings).
    pub presence: broadcast::Sender<String>,
}

pub type ApiError = (axum::http::StatusCode, axum::Json<serde_json::Value>);

pub fn internal(err: impl std::fmt::Display) -> ApiError {
    tracing::error!("database error: {err}");
    (
        axum::http::StatusCode::INTERNAL_SERVER_ERROR,
        axum::Json(serde_json::json!({"error": "internal_error"})),
    )
}

pub fn unauthorized() -> ApiError {
    (
        axum::http::StatusCode::UNAUTHORIZED,
        axum::Json(serde_json::json!({"error": "unauthorized"})),
    )
}

pub fn forbidden() -> ApiError {
    (
        axum::http::StatusCode::FORBIDDEN,
        axum::Json(serde_json::json!({"error": "forbidden"})),
    )
}

pub async fn auth_user(
    headers: &axum::http::HeaderMap,
    state: &AppState,
) -> Result<AuthUser, ApiError> {
    crate::rbac::authenticate(headers, state)
        .await
        .ok_or_else(unauthorized)
}

pub fn router(state: AppState) -> Router {
    Router::new()
        .route("/api/health", get(health))
        .route(
            "/api/employees",
            get(attendance::list_employees).post(attendance::create_employee),
        )
        .route("/api/attendance/punch", post(attendance::punch))
        .route("/api/attendance/break/start", post(attendance::break_start))
        .route("/api/attendance/break/end", post(attendance::break_end))
        .route("/api/attendance/on-duty", post(attendance::on_duty))
        .route("/api/attendance/today", get(attendance::today))
        .route("/api/admin/audit/verify", get(admin::audit_verify))
        .route("/api/admin/merkle/proof", get(admin::merkle_proof))
        .route("/api/admin/anchors", get(admin::anchors))
        .route("/api/admin/contract", get(admin::contract))
        .route("/api/admin/export.csv", get(admin::export_csv))
        .route("/ws/presence", get(presence))
        .merge(auth_routes::router())
        .merge(suite::router())
        .merge(reports::router())
        .with_state(state)
}

async fn health() -> impl IntoResponse {
    axum::Json(serde_json::json!({"status": "ok", "service": "attendance-backend"}))
}

/// WebSocket presence board: pushes every punch as JSON to connected admins.
async fn presence(ws: WebSocketUpgrade, State(state): State<AppState>) -> impl IntoResponse {
    ws.on_upgrade(move |socket| async move {
        let mut rx = state.presence.subscribe();
        let (mut sender, mut receiver) = socket.split();
        let forward = tokio::spawn(async move {
            while let Ok(msg) = rx.recv().await {
                if sender.send(Message::Text(msg.into())).await.is_err() {
                    break;
                }
            }
        });
        // Keep the connection open until the client goes away.
        while receiver.next().await.is_some() {}
        forward.abort();
    })
}
