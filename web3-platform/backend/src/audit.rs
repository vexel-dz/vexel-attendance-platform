//! Append-only, hash-chained audit log.
//!
//! Every entry stores `prev_hash` and `hash = sha256(prev_hash|at|action|detail)`.
//! Tampering with any row breaks the chain, which `verify_chain` detects.

use anyhow::Result;
use sha2::{Digest, Sha256};
use sqlx::SqlitePool;

pub const GENESIS: &str = "0000000000000000000000000000000000000000000000000000000000000000";

pub fn chain_hash(prev_hash: &str, at: &str, action: &str, detail: &str) -> String {
    let mut hasher = Sha256::new();
    hasher.update(prev_hash.as_bytes());
    hasher.update(b"|");
    hasher.update(at.as_bytes());
    hasher.update(b"|");
    hasher.update(action.as_bytes());
    hasher.update(b"|");
    hasher.update(detail.as_bytes());
    hex::encode(hasher.finalize())
}

/// Append one entry. Callers serialize appends through `AppState::audit_lock`.
pub async fn append(
    pool: &SqlitePool,
    actor: &str,
    action: &str,
    detail: &str,
) -> Result<String> {
    let prev: Option<String> =
        sqlx::query_scalar("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1")
            .fetch_optional(pool)
            .await?;
    let prev = prev.unwrap_or_else(|| GENESIS.to_string());

    let at: String = sqlx::query_scalar("SELECT datetime('now')")
        .fetch_one(pool)
        .await?;
    let hash = chain_hash(&prev, &at, action, detail);

    sqlx::query(
        "INSERT INTO audit_log (at, actor, action, detail, prev_hash, hash) VALUES (?, ?, ?, ?, ?, ?)",
    )
    .bind(&at)
    .bind(actor)
    .bind(action)
    .bind(detail)
    .bind(&prev)
    .bind(&hash)
    .execute(pool)
    .await?;

    Ok(hash)
}

/// Returns (ok, checked_entries, first_bad_id).
pub async fn verify_chain(pool: &SqlitePool) -> Result<(bool, i64, Option<i64>)> {
    let rows: Vec<(i64, String, String, String, String, String)> = sqlx::query_as(
        "SELECT id, at, action, detail, prev_hash, hash FROM audit_log ORDER BY id",
    )
    .fetch_all(pool)
    .await?;

    let mut prev = GENESIS.to_string();
    let mut checked: i64 = 0;
    for (id, at, action, detail, stored_prev, stored_hash) in rows {
        if stored_prev != prev || chain_hash(&prev, &at, &action, &detail) != stored_hash {
            return Ok((false, checked, Some(id)));
        }
        prev = stored_hash;
        checked += 1;
    }
    Ok((true, checked, None))
}
