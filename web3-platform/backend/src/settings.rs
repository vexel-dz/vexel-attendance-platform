//! Key/value settings with AES-256-GCM encryption for secrets at rest.
//!
//! The encryption key is derived from ADMIN_TOKEN, so a stolen database file
//! alone cannot reveal SSO client secrets or ERP API keys. Secrets are masked
//! in every API response.

use aes_gcm::{
    aead::{Aead, KeyInit},
    Aes256Gcm, Nonce,
};
use base64::Engine;
use sha2::{Digest, Sha256};
use sqlx::SqlitePool;

fn key_from(admin_token: &str) -> [u8; 32] {
    Sha256::digest(admin_token.as_bytes()).into()
}

pub fn encrypt_secret(admin_token: &str, plain: &str) -> String {
    let cipher = Aes256Gcm::new_from_slice(&key_from(admin_token)).expect("32-byte key");
    let nonce: [u8; 12] = rand::random();
    let ciphertext = cipher
        .encrypt(Nonce::from_slice(&nonce), plain.as_bytes())
        .expect("encryption never fails with a valid key");
    let engine = base64::engine::general_purpose::STANDARD;
    format!("enc:v1:{}:{}", engine.encode(nonce), engine.encode(ciphertext))
}

pub fn decrypt_secret(admin_token: &str, stored: &str) -> String {
    if !stored.starts_with("enc:v1:") {
        return stored.to_string();
    }
    let cipher = Aes256Gcm::new_from_slice(&key_from(admin_token)).expect("32-byte key");
    let engine = base64::engine::general_purpose::STANDARD;
    let parts: Vec<&str> = stored.split(':').collect();
    if parts.len() != 4 {
        return String::new();
    }
    let (Ok(nonce), Ok(ciphertext)) = (engine.decode(parts[2]), engine.decode(parts[3])) else {
        return String::new();
    };
    cipher
        .decrypt(Nonce::from_slice(&nonce), ciphertext.as_ref())
        .map(|bytes| String::from_utf8_lossy(&bytes).to_string())
        .unwrap_or_default()
}

pub fn mask(secret: &str) -> String {
    if secret.is_empty() {
        String::new()
    } else if secret.len() <= 6 {
        "••••••".to_string()
    } else {
        format!("{}{}", "•".repeat(6), &secret[secret.len() - 4..])
    }
}

pub async fn get(pool: &SqlitePool, key: &str) -> Option<String> {
    sqlx::query_scalar("SELECT value FROM settings WHERE key = ?")
        .bind(key)
        .fetch_optional(pool)
        .await
        .ok()
        .flatten()
}

pub async fn set(pool: &SqlitePool, key: &str, value: &str) -> sqlx::Result<()> {
    sqlx::query(
        "INSERT INTO settings (key, value) VALUES (?, ?) \
         ON CONFLICT(key) DO UPDATE SET value = excluded.value",
    )
    .bind(key)
    .bind(value)
    .execute(pool)
    .await
    .map(|_| ())
}

pub async fn org_mode(pool: &SqlitePool) -> String {
    get(pool, "org_mode")
        .await
        .unwrap_or_else(|| "corporate".to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn secret_roundtrip_and_mask() {
        let token = "admin-token-for-tests";
        let stored = encrypt_secret(token, "super-secret-api-key");
        assert!(stored.starts_with("enc:v1:"));
        assert!(!stored.contains("super-secret"));
        assert_eq!(decrypt_secret(token, &stored), "super-secret-api-key");
        // wrong key cannot decrypt
        assert_eq!(decrypt_secret("other-token", &stored), "");
        // masking keeps only the tail
        let masked = mask("super-secret-api-key");
        assert!(masked.ends_with("-key"));
        assert!(!masked.contains("secret"));
    }
}
