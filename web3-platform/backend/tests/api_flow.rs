//! End-to-end API test: enroll -> punch in/out -> audit chain verify -> Merkle proof.
//! Runs against a throwaway SQLite database, no external services needed.

use std::sync::Arc;

use attendance_backend::{
    config::Config,
    db,
    routes::{router, AppState},
};
use axum::{
    body::Body,
    http::{header, Request, StatusCode},
};
use http_body_util::BodyExt;
use serde_json::Value;
use tokio::sync::{broadcast, Mutex};
use tower::ServiceExt;

fn test_config(db_path: &str) -> Config {
    Config {
        bind_addr: "127.0.0.1:0".into(),
        database_url: format!("sqlite:///{db_path}"),
        rpc_url: "http://127.0.0.1:8545".into(),
        chain_id: 31337,
        contract_address_file: "unused-for-this-test".into(),
        anchorer_private_key: String::new(),
        anchor_interval_secs: 3600,
        admin_token: "test-admin-token".into(),
        allowed_cidrs: Vec::new(),
        backup_dir: "unused-backups".into(),
        backup_key: String::new(),
        backup_interval_secs: 3600,
        require_kiosk_token: false,
    }
}

async fn json_body(response: axum::response::Response) -> Value {
    let bytes = response.into_body().collect().await.unwrap().to_bytes();
    serde_json::from_slice(&bytes).unwrap()
}

#[tokio::test]
async fn attendance_flow_audit_and_merkle_proof() {
    let db_path = std::env::temp_dir().join(format!("vexel-test-{}.db", std::process::id()));
    let _ = std::fs::remove_file(&db_path);
    let cfg = test_config(&db_path.to_string_lossy());
    let pool = db::init(&cfg.database_url).await.expect("db init");
    let (presence, _) = broadcast::channel(16);
    let state = AppState {
        pool,
        cfg: Arc::new(cfg),
        audit_lock: Arc::new(Mutex::new(())),
        presence,
    };
    let app = router(state);

    // 1. Enroll an employee.
    let response = app
        .clone()
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/employees")
                .header(header::CONTENT_TYPE, "application/json")
                .body(Body::from(
                    r#"{"code":"EMP-1","full_name":"Test User","department":"QA"}"#,
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);

    // 2. Punch in, then out.
    for direction in ["in", "out"] {
        let response = app
            .clone()
            .oneshot(
                Request::builder()
                    .method("POST")
                    .uri("/api/attendance/punch")
                    .header(header::CONTENT_TYPE, "application/json")
                    .body(Body::from(format!(
                        r#"{{"employee_code":"EMP-1","direction":"{direction}"}}"#
                    )))
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(response.status(), StatusCode::OK, "punch {direction}");
        let body = json_body(response).await;
        assert_eq!(body["ok"], true);
        assert_eq!(body["direction"], direction);
        assert!(!body["receipt_hash"].as_str().unwrap().is_empty());
    }

    // 3. Unknown employee is rejected.
    let response = app
        .clone()
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/attendance/punch")
                .header(header::CONTENT_TYPE, "application/json")
                .body(Body::from(r#"{"employee_code":"NOPE","direction":"in"}"#))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::NOT_FOUND);

    // 4. Admin endpoints require the bearer token.
    let response = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/api/admin/audit/verify")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::UNAUTHORIZED);

    // 5. Audit chain verifies with the token.
    let response = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/api/admin/audit/verify")
                .header(header::AUTHORIZATION, "Bearer test-admin-token")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    assert_eq!(body["ok"], true);
    assert!(body["checked"].as_i64().unwrap() >= 3); // 1 enroll + 2 punches

    // 6. Merkle proof for the first audit entry verifies locally.
    let response = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/api/admin/merkle/proof?index=0")
                .header(header::AUTHORIZATION, "Bearer test-admin-token")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    assert_eq!(body["verified"], true);

    let _ = std::fs::remove_file(&db_path);
}
