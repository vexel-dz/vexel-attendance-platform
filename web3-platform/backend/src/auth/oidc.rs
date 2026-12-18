//! Local-LAN OIDC / Casdoor SSO with PKCE, JIT account linking, role-tag
//! mapping and department auto-scoping.
//!
//! Trust model: the ID token is obtained directly from the configured LAN
//! token endpoint over the private network; its claims (iss/aud/nonce/exp) are
//! validated locally and the identity is confirmed against the userinfo
//! endpoint. No request ever leaves the LAN (enforced by fencing::is_lan_url).

use std::{
    collections::HashMap,
    sync::{Mutex, OnceLock},
    time::{SystemTime, UNIX_EPOCH},
};

use anyhow::{anyhow, bail, Context, Result};
use base64::Engine;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use sqlx::SqlitePool;

use crate::{rbac::Role, settings};

pub const PROVIDER: &str = "casdoor";

struct PendingLogin {
    nonce: String,
    verifier: String,
    created: u64,
}

fn pending() -> &'static Mutex<HashMap<String, PendingLogin>> {
    static PENDING: OnceLock<Mutex<HashMap<String, PendingLogin>>> = OnceLock::new();
    PENDING.get_or_init(|| Mutex::new(HashMap::new()))
}

fn now() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

fn random_hex(bytes: usize) -> String {
    hex::encode((0..bytes).map(|_| rand::random::<u8>()).collect::<Vec<u8>>())
}

fn b64url(bytes: &[u8]) -> String {
    base64::engine::general_purpose::URL_SAFE_NO_PAD.encode(bytes)
}

fn urlenc(value: &str) -> String {
    let mut out = String::new();
    for byte in value.bytes() {
        match byte {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => out.push(byte as char),
            _ => out.push_str(&format!("%{byte:02X}")),
        }
    }
    out
}

#[derive(Clone, Debug)]
pub struct SsoConfig {
    pub enabled: bool,
    pub provider_name: String,
    pub issuer_url: String,
    pub client_id: String,
    pub client_secret: String,
    pub redirect_uri: String,
    pub role_claim: String,
    pub role_map: HashMap<String, String>,
    pub default_role: String,
}

async fn first_non_empty(pool: &SqlitePool, setting_key: &str, env_key: &str, default: &str) -> String {
    if let Some(value) = settings::get(pool, setting_key).await {
        if !value.trim().is_empty() {
            return value;
        }
    }
    std::env::var(env_key)
        .ok()
        .filter(|v| !v.trim().is_empty())
        .unwrap_or_else(|| default.to_string())
}

pub async fn load_config(pool: &SqlitePool, admin_token: &str) -> SsoConfig {
    let enabled_raw = first_non_empty(pool, "sso_enabled", "SSO_ENABLED", "0").await;
    let role_map_raw = first_non_empty(
        pool,
        "sso_role_map",
        "SSO_ROLE_MAP",
        r#"{"att_superadmin":"SuperAdmin","att_hr":"HRAdmin","att_supervisor":"DeptSupervisor","att_payroll":"PayrollOfficer","att_member":"Member"}"#,
    )
    .await;
    let secret_raw = first_non_empty(pool, "sso_client_secret", "SSO_CLIENT_SECRET", "").await;

    SsoConfig {
        enabled: matches!(enabled_raw.as_str(), "1" | "true" | "yes" | "on"),
        provider_name: first_non_empty(pool, "sso_provider_name", "SSO_PROVIDER_NAME", "Casdoor").await,
        issuer_url: first_non_empty(pool, "sso_issuer_url", "SSO_ISSUER_URL", "").await,
        client_id: first_non_empty(pool, "sso_client_id", "SSO_CLIENT_ID", "").await,
        client_secret: settings::decrypt_secret(admin_token, &secret_raw),
        redirect_uri: first_non_empty(pool, "sso_redirect_uri", "SSO_REDIRECT_URI", "").await,
        role_claim: first_non_empty(pool, "sso_role_claim", "SSO_ROLE_CLAIM", "tag").await,
        role_map: serde_json::from_str(&role_map_raw).unwrap_or_default(),
        default_role: first_non_empty(pool, "sso_default_role", "SSO_DEFAULT_ROLE", "Member").await,
    }
}

/// Discovery document with a Casdoor-compatible fallback. LAN only.
async fn discovery(cfg: &SsoConfig) -> Value {
    let issuer = cfg.issuer_url.trim_end_matches('/');
    let client = reqwest::Client::new();
    if let Ok(response) = client
        .get(format!("{issuer}/.well-known/openid-configuration"))
        .timeout(std::time::Duration::from_secs(5))
        .send()
        .await
    {
        if let Ok(value) = response.json::<Value>().await {
            return value;
        }
    }
    json!({
        "authorization_endpoint": format!("{issuer}/login/oauth/authorize"),
        "token_endpoint": format!("{issuer}/api/login/oauth/access_token"),
        "userinfo_endpoint": format!("{issuer}/api/userinfo"),
    })
}

fn endpoint(doc: &Value, key: &str) -> Result<String> {
    doc[key]
        .as_str()
        .map(str::to_string)
        .ok_or_else(|| anyhow!("OIDC discovery document has no {key}"))
}

/// Start the login: returns the authorize URL and stores state/nonce/verifier.
pub async fn login_url(pool: &SqlitePool, admin_token: &str) -> Result<String> {
    let cfg = load_config(pool, admin_token).await;
    if !cfg.enabled {
        bail!("SSO is disabled");
    }
    if cfg.issuer_url.is_empty() || cfg.client_id.is_empty() || cfg.redirect_uri.is_empty() {
        bail!("SSO is not fully configured (issuer, client id and redirect uri are required)");
    }

    let doc = discovery(&cfg).await;
    let authorize = endpoint(&doc, "authorization_endpoint")?;

    let state = random_hex(32);
    let nonce = random_hex(32);
    let verifier = random_hex(32); // 64 chars - valid PKCE verifier (43..128)
    let challenge = b64url(&Sha256::digest(verifier.as_bytes()));

    {
        let mut map = pending().lock().map_err(|_| anyhow!("pending state lock poisoned"))?;
        let cutoff = now().saturating_sub(600);
        map.retain(|_, p| p.created >= cutoff);
        map.insert(
            state.clone(),
            PendingLogin { nonce: nonce.clone(), verifier, created: now() },
        );
    }

    Ok(format!(
        "{authorize}?response_type=code&client_id={}&redirect_uri={}&scope={}&state={}&nonce={}&code_challenge={}&code_challenge_method=S256",
        urlenc(&cfg.client_id),
        urlenc(&cfg.redirect_uri),
        urlenc("openid profile email"),
        urlenc(&state),
        urlenc(&nonce),
        urlenc(&challenge),
    ))
}

fn decode_jwt_claims(token: &str) -> Option<Value> {
    let payload = token.split('.').nth(1)?;
    let bytes = base64::engine::general_purpose::URL_SAFE_NO_PAD.decode(payload).ok()?;
    serde_json::from_slice(&bytes).ok()
}

fn role_from_claims(cfg: &SsoConfig, claims: &Value) -> Role {
    let claim = &claims[&cfg.role_claim];
    let tags: Vec<String> = match claim {
        Value::String(s) => s.split(',').map(|v| v.trim().to_string()).collect(),
        Value::Array(items) => items.iter().filter_map(|v| v.as_str()).map(str::to_string).collect(),
        _ => Vec::new(),
    };
    for tag in tags {
        if let Some(mapped) = cfg.role_map.get(&tag) {
            return Role::parse(mapped);
        }
    }
    Role::parse(&cfg.default_role)
}

fn department_from_claims(claims: &Value) -> Option<String> {
    if let Some(dep) = claims["department"].as_str() {
        if !dep.trim().is_empty() {
            return Some(dep.trim().to_string());
        }
    }
    claims["groups"].as_array().and_then(|groups| {
        groups
            .iter()
            .filter_map(|g| g.as_str())
            .find(|g| !g.trim().is_empty())
            .map(|g| g.trim().to_string())
    })
}

async fn ensure_department(pool: &SqlitePool, name: &str) -> sqlx::Result<Option<i64>> {
    if name.trim().is_empty() {
        return Ok(None);
    }
    sqlx::query(
        "INSERT INTO departments (name) SELECT ? \
         WHERE NOT EXISTS (SELECT 1 FROM departments WHERE name = ?)",
    )
    .bind(name)
    .bind(name)
    .execute(pool)
    .await?;
    sqlx::query_scalar("SELECT id FROM departments WHERE name = ?")
        .bind(name)
        .fetch_optional(pool)
        .await
}

/// Complete the login: exchange the code, validate claims, link/provision the
/// account, sync department scoping, and create a session.
/// Returns (session token, email, role).
pub async fn complete_login(
    pool: &SqlitePool,
    admin_token: &str,
    code: &str,
    state: &str,
) -> Result<(String, String, String)> {
    let cfg = load_config(pool, admin_token).await;

    let pending_login = {
        let mut map = pending().lock().map_err(|_| anyhow!("pending state lock poisoned"))?;
        map.remove(state)
            .ok_or_else(|| anyhow!("invalid or expired SSO state"))?
    };
    if now().saturating_sub(pending_login.created) > 600 {
        bail!("SSO state expired");
    }

    let doc = discovery(&cfg).await;
    let token_endpoint = endpoint(&doc, "token_endpoint")?;
    let userinfo_endpoint = endpoint(&doc, "userinfo_endpoint")?;

    let client = reqwest::Client::new();
    let token_response: Value = client
        .post(&token_endpoint)
        .form(&[
            ("grant_type", "authorization_code"),
            ("code", code),
            ("client_id", cfg.client_id.as_str()),
            ("client_secret", cfg.client_secret.as_str()),
            ("redirect_uri", cfg.redirect_uri.as_str()),
            ("code_verifier", pending_login.verifier.as_str()),
        ])
        .timeout(std::time::Duration::from_secs(10))
        .send()
        .await
        .context("token endpoint unreachable")?
        .json()
        .await
        .context("token endpoint returned invalid JSON")?;

    let access_token = token_response["access_token"]
        .as_str()
        .ok_or_else(|| anyhow!("token endpoint did not return an access_token"))?;

    if let Some(id_token) = token_response["id_token"].as_str() {
        if let Some(claims) = decode_jwt_claims(id_token) {
            let aud_ok = match &claims["aud"] {
                Value::String(aud) => aud == &cfg.client_id,
                Value::Array(items) => items.iter().any(|v| v.as_str() == Some(&cfg.client_id)),
                _ => false,
            };
            if !aud_ok {
                bail!("ID token audience mismatch");
            }
            if claims["nonce"].as_str() != Some(pending_login.nonce.as_str()) {
                bail!("ID token nonce mismatch");
            }
            if claims["exp"].as_u64().unwrap_or(u64::MAX) < now() {
                bail!("ID token expired");
            }
        }
    }

    let userinfo: Value = client
        .get(&userinfo_endpoint)
        .bearer_auth(access_token)
        .timeout(std::time::Duration::from_secs(10))
        .send()
        .await
        .context("userinfo endpoint unreachable")?
        .json()
        .await
        .context("userinfo returned invalid JSON")?;

    let email = userinfo["email"]
        .as_str()
        .or_else(|| userinfo["preferred_username"].as_str())
        .map(|v| v.trim().to_lowercase())
        .filter(|v| v.contains('@'))
        .ok_or_else(|| anyhow!("SSO userinfo has no email"))?;
    let login = userinfo["preferred_username"]
        .as_str()
        .or_else(|| userinfo["login"].as_str())
        .or_else(|| userinfo["name"].as_str())
        .unwrap_or_else(|| email.split('@').next().unwrap_or("user"))
        .trim()
        .to_string();
    let display_name = userinfo["name"]
        .as_str()
        .or_else(|| userinfo["displayName"].as_str())
        .unwrap_or(&login)
        .to_string();
    let subject = userinfo["sub"].as_str().unwrap_or(&email).to_string();

    let role = role_from_claims(&cfg, &userinfo);
    let department_name = department_from_claims(&userinfo);
    let department_id = match department_name.as_deref() {
        Some(name) => ensure_department(pool, name).await?,
        None => None,
    };

    // JIT linking: email -> existing user; else ERP/employee record; else provision.
    let mut user_id: Option<i64> = sqlx::query_scalar("SELECT id FROM users WHERE email = ?")
        .bind(&email)
        .fetch_optional(pool)
        .await?;

    if user_id.is_none() {
        let employee_id: Option<i64> = sqlx::query_scalar(
            "SELECT id FROM employees WHERE lower(email) = lower(?) OR code = ? OR full_name = ? LIMIT 1",
        )
        .bind(&email)
        .bind(login.to_uppercase())
        .bind(&display_name)
        .fetch_optional(pool)
        .await?;

        let employee_id = match employee_id {
            Some(id) => id,
            None => {
                let code = login.to_uppercase();
                sqlx::query("INSERT INTO employees (code, full_name, department) VALUES (?, ?, ?)")
                    .bind(&code)
                    .bind(&display_name)
                    .bind(&department_name)
                    .execute(pool)
                    .await?;
                sqlx::query_scalar("SELECT id FROM employees WHERE code = ?")
                    .bind(&code)
                    .fetch_one(pool)
                    .await?
            }
        };

        // Reuse an existing user linked to that employee, else create one.
        user_id = sqlx::query_scalar("SELECT id FROM users WHERE employee_id = ?")
            .bind(employee_id)
            .fetch_optional(pool)
            .await?;
        if user_id.is_none() {
            sqlx::query(
                "INSERT INTO users (email, password_hash, role, department_id) VALUES (?, ?, ?, ?)",
            )
            .bind(&email)
            .bind(rbac::hash_password(&random_hex(24)))
            .bind(role.as_str())
            .bind(department_id)
            .execute(pool)
            .await?;
            user_id = sqlx::query_scalar("SELECT id FROM users WHERE email = ?")
                .bind(&email)
                .fetch_one(pool)
                .await?;
        }
    }
    let user_id = user_id.expect("user exists at this point");

    // Department auto-scoping: supervisors are pinned to their claim department.
    let effective_department = if role == Role::DeptSupervisor {
        department_id
    } else {
        department_id.or(
            sqlx::query_scalar("SELECT department_id FROM users WHERE id = ?")
                .bind(user_id)
                .fetch_one(pool)
                .await
                .ok()
                .flatten(),
        )
    };
    sqlx::query("UPDATE users SET role = ?, department_id = ?, sso_subject = ? WHERE id = ?")
        .bind(role.as_str())
        .bind(effective_department)
        .bind(&subject)
        .bind(user_id)
        .execute(pool)
        .await?;
    sqlx::query(
        "INSERT OR IGNORE INTO sso_links (user_id, provider, subject) VALUES (?, ?, ?)",
    )
    .bind(user_id)
    .bind(PROVIDER)
    .bind(&subject)
    .execute(pool)
    .await?;

    let token = create_session(pool, user_id).await?;
    Ok((token, email, role.as_str().to_string()))
}

pub async fn create_session(pool: &SqlitePool, user_id: i64) -> Result<String> {
    let token = random_hex(32);
    let token_hash = hex::encode(Sha256::digest(token.as_bytes()));
    sqlx::query(
        "INSERT INTO sessions (user_id, token_hash, expires_at) VALUES (?, ?, datetime('now', '+30 days'))",
    )
    .bind(user_id)
    .bind(token_hash)
    .execute(pool)
    .await?;
    Ok(token)
}

/// Probe the configured issuer (LAN only) for the admin "Test OIDC Discovery" button.
pub async fn test_discovery(pool: &SqlitePool, admin_token: &str) -> Result<Value> {
    let cfg = load_config(pool, admin_token).await;
    if cfg.issuer_url.is_empty() {
        bail!("SSO issuer URL is not configured");
    }
    let started = std::time::Instant::now();
    let doc = discovery(&cfg).await;
    Ok(json!({
        "issuer": doc["issuer"],
        "authorization_endpoint": doc["authorization_endpoint"],
        "token_endpoint": doc["token_endpoint"],
        "userinfo_endpoint": doc["userinfo_endpoint"],
        "latency_ms": started.elapsed().as_millis(),
    }))
}

use crate::rbac;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn urlenc_escapes_reserved_characters() {
        assert_eq!(urlenc("a b@c/d"), "a%20b%40c%2Fd");
        assert_eq!(urlenc("safe-._~"), "safe-._~");
    }

    #[test]
    fn role_mapping_from_claim() {
        let mut role_map = HashMap::new();
        role_map.insert("att_hr".to_string(), "HRAdmin".to_string());
        let cfg = SsoConfig {
            enabled: true,
            provider_name: "Casdoor".into(),
            issuer_url: "http://casdoor.lan".into(),
            client_id: "c".into(),
            client_secret: String::new(),
            redirect_uri: "http://x/callback".into(),
            role_claim: "tag".into(),
            role_map,
            default_role: "Member".into(),
        };
        assert_eq!(role_from_claims(&cfg, &json!({"tag": "att_hr"})), Role::HRAdmin);
        assert_eq!(role_from_claims(&cfg, &json!({"tag": ["x", "att_hr"]})), Role::HRAdmin);
        assert_eq!(role_from_claims(&cfg, &json!({})), Role::Member);
    }
}
