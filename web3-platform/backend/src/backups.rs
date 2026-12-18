//! Scheduled encrypted backups of the SQLite database.
//!
//! `VACUUM INTO` produces a consistent snapshot, which is then encrypted with
//! AES-256-GCM (key from `BACKUP_KEY`) and rotated with 14-file retention.
//! The Anvil contract-state volume is backed up at the Docker level (README).

use std::time::Duration;

use aes_gcm::{
    aead::{Aead, KeyInit},
    Aes256Gcm, Nonce,
};
use anyhow::{anyhow, Result};
use sqlx::SqlitePool;

pub fn encrypt(key: &[u8; 32], plain: &[u8]) -> Vec<u8> {
    let cipher = Aes256Gcm::new_from_slice(key).expect("32-byte key");
    let nonce: [u8; 12] = rand::random();
    let ciphertext = cipher
        .encrypt(Nonce::from_slice(&nonce), plain)
        .expect("encryption never fails with a valid key");
    let mut out = Vec::with_capacity(12 + ciphertext.len());
    out.extend_from_slice(&nonce);
    out.extend_from_slice(&ciphertext);
    out
}

pub fn decrypt(key: &[u8; 32], data: &[u8]) -> Result<Vec<u8>> {
    if data.len() < 13 {
        return Err(anyhow!("encrypted blob too short"));
    }
    let cipher = Aes256Gcm::new_from_slice(key).expect("32-byte key");
    let (nonce, ciphertext) = data.split_at(12);
    cipher
        .decrypt(Nonce::from_slice(nonce), ciphertext)
        .map_err(|_| anyhow!("decryption failed (wrong key or corrupted backup)"))
}

pub fn key_from_hex(key_hex: &str) -> Result<[u8; 32]> {
    hex::decode(key_hex.trim())
        .ok()
        .and_then(|bytes| bytes.try_into().ok())
        .ok_or_else(|| anyhow!("BACKUP_KEY must be 32 bytes hex (openssl rand -hex 32)"))
}

pub fn spawn(pool: SqlitePool, dir: String, key_hex: String, interval_secs: u64) {
    tokio::spawn(async move {
        // Short initial delay so migrations are done.
        tokio::time::sleep(Duration::from_secs(60)).await;
        loop {
            match backup_once(&pool, &dir, &key_hex).await {
                Ok(path) => tracing::info!("database backup written: {path}"),
                Err(err) => tracing::warn!("backup skipped: {err:#}"),
            }
            tokio::time::sleep(Duration::from_secs(interval_secs)).await;
        }
    });
}

pub async fn backup_once(pool: &SqlitePool, dir: &str, key_hex: &str) -> Result<String> {
    let key = key_from_hex(key_hex)?;
    std::fs::create_dir_all(dir)?;

    let stamp: String = sqlx::query_scalar("SELECT strftime('%Y%m%d-%H%M%S', 'now')")
        .fetch_one(pool)
        .await?;
    let plain_path = format!("{dir}/vexel-{stamp}.sqlite");
    let _ = std::fs::remove_file(&plain_path);
    sqlx::query("VACUUM INTO ?")
        .bind(&plain_path)
        .execute(pool)
        .await?;

    let plain = std::fs::read(&plain_path)?;
    let encrypted = encrypt(&key, &plain);
    let target = format!("{dir}/vexel-{stamp}.sqlite.enc");
    std::fs::write(&target, &encrypted)?;
    std::fs::remove_file(&plain_path)?;

    sqlx::query("INSERT INTO backups (file, bytes) VALUES (?, ?)")
        .bind(&target)
        .bind(encrypted.len() as i64)
        .execute(pool)
        .await?;

    // Retention: keep the 14 newest.
    let stale: Vec<String> =
        sqlx::query_scalar("SELECT file FROM backups ORDER BY id DESC LIMIT -1 OFFSET 14")
            .fetch_all(pool)
            .await?;
    for file in stale {
        let _ = std::fs::remove_file(&file);
        sqlx::query("DELETE FROM backups WHERE file = ?")
            .bind(&file)
            .execute(pool)
            .await?;
    }

    Ok(target)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn encrypted_backup_roundtrip() {
        let key = key_from_hex(&"ab".repeat(32)).expect("valid key");
        let plain = b"SQLite format 3 - pretend backup".to_vec();
        let encrypted = encrypt(&key, &plain);
        assert_ne!(encrypted, plain);
        assert_eq!(decrypt(&key, &encrypted).unwrap(), plain);
        // wrong key fails
        let other = key_from_hex(&"cd".repeat(32)).unwrap();
        assert!(decrypt(&other, &encrypted).is_err());
        // corrupted data fails
        assert!(decrypt(&key, &encrypted[..encrypted.len() - 1]).is_err());
    }

    #[test]
    fn invalid_keys_rejected() {
        assert!(key_from_hex("").is_err());
        assert!(key_from_hex("abcd").is_err());
        assert!(key_from_hex(&"zz".repeat(32)).is_err());
    }
}
