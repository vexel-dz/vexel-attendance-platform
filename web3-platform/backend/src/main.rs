use std::sync::Arc;

use attendance_backend::{anchor, backups, config, db, erp, routes};
use tokio::sync::{broadcast, Mutex};

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| "info".into()),
        )
        .init();

    let cfg = config::Config::from_env()?;
    let pool = db::init(&cfg.database_url).await?;

    let (presence, _) = broadcast::channel(256);
    let state = routes::AppState {
        pool: pool.clone(),
        cfg: Arc::new(cfg.clone()),
        audit_lock: Arc::new(Mutex::new(())),
        presence,
    };

    anchor::spawn(cfg.clone(), pool.clone());
    erp::spawn_outbox_worker(pool.clone(), cfg.admin_token.clone());
    if cfg.backup_key.is_empty() {
        tracing::warn!("BACKUP_KEY not set - encrypted backups are disabled");
    } else {
        backups::spawn(
            pool.clone(),
            cfg.backup_dir.clone(),
            cfg.backup_key.clone(),
            cfg.backup_interval_secs,
        );
    }

    let app = routes::router(state);
    let listener = tokio::net::TcpListener::bind(&cfg.bind_addr).await?;
    tracing::info!("attendance backend listening on {}", cfg.bind_addr);
    axum::serve(listener, app).await?;
    Ok(())
}
