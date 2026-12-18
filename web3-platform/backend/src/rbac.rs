//! Hierarchical RBAC for the attendance suite.
//!
//! Roles: SuperAdmin > HRAdmin > DeptSupervisor (department-scoped) >
//! PayrollOfficer (read/export only) > Member (self-service).

use base64::Engine;
use hmac::{Hmac, Mac};
use sha2::{Digest, Sha256};

use crate::routes::AppState;

#[derive(Clone, Copy, PartialEq, Eq, Debug, serde::Serialize)]
pub enum Role {
    SuperAdmin,
    HRAdmin,
    DeptSupervisor,
    PayrollOfficer,
    Member,
}

impl Role {
    pub fn as_str(&self) -> &'static str {
        match self {
            Role::SuperAdmin => "SuperAdmin",
            Role::HRAdmin => "HRAdmin",
            Role::DeptSupervisor => "DeptSupervisor",
            Role::PayrollOfficer => "PayrollOfficer",
            Role::Member => "Member",
        }
    }

    pub fn parse(value: &str) -> Role {
        match value {
            "SuperAdmin" => Role::SuperAdmin,
            "HRAdmin" => Role::HRAdmin,
            "DeptSupervisor" => Role::DeptSupervisor,
            "PayrollOfficer" => Role::PayrollOfficer,
            _ => Role::Member,
        }
    }

    pub fn can_manage_users(&self) -> bool {
        matches!(self, Role::SuperAdmin)
    }

    pub fn can_manage_hr(&self) -> bool {
        matches!(self, Role::SuperAdmin | Role::HRAdmin)
    }

    pub fn can_approve(&self) -> bool {
        matches!(self, Role::SuperAdmin | Role::HRAdmin | Role::DeptSupervisor)
    }

    pub fn can_export_payroll(&self) -> bool {
        matches!(self, Role::SuperAdmin | Role::HRAdmin | Role::PayrollOfficer)
    }
}

#[derive(Clone, Debug)]
pub struct AuthUser {
    pub id: Option<i64>,
    pub email: String,
    pub role: Role,
    pub department_id: Option<i64>,
}

impl AuthUser {
    pub fn bootstrap() -> Self {
        Self {
            id: None,
            email: "bootstrap-admin".into(),
            role: Role::SuperAdmin,
            department_id: None,
        }
    }

    /// Department scoping: supervisors only see their own department.
    pub fn can_see_department(&self, department_id: Option<i64>) -> bool {
        if self.role != Role::DeptSupervisor {
            return true;
        }
        match (self.department_id, department_id) {
            (Some(own), Some(target)) => own == target,
            (Some(_), None) => false,
            _ => false,
        }
    }
}

/// Resolve the caller from the Authorization header.
/// - `ADMIN_TOKEN` maps to the SuperAdmin bootstrap account.
/// - otherwise a revocable session row (sha256 of the token) is looked up.
pub async fn authenticate(
    headers: &axum::http::HeaderMap,
    state: &AppState,
) -> Option<AuthUser> {
    let value = headers.get(axum::http::header::AUTHORIZATION)?.to_str().ok()?;
    let token = value.strip_prefix("Bearer ")?;

    if constant_time_eq(token.as_bytes(), state.cfg.admin_token.as_bytes()) {
        return Some(AuthUser::bootstrap());
    }

    let token_hash = hex::encode(Sha256::digest(token.as_bytes()));
    let row: Option<(i64, String, String, Option<i64>)> = sqlx::query_as(
        "SELECT u.id, u.email, u.role, u.department_id \
         FROM sessions s JOIN users u ON u.id = s.user_id \
         WHERE s.token_hash = ? AND s.expires_at > datetime('now') AND u.is_active = 1",
    )
    .bind(token_hash)
    .fetch_optional(&state.pool)
    .await
    .ok()?;

    row.map(|(id, email, role, department_id)| AuthUser {
        id: Some(id),
        email,
        role: Role::parse(&role),
        department_id,
    })
}

pub fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    a.iter().zip(b).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
}

// ---------------------------------------------------------------------------
// Password hashing: PBKDF2-HMAC-SHA256 (single 32-byte block is enough here).
// ---------------------------------------------------------------------------

const ITERATIONS: u32 = 210_000;

fn pbkdf2_sha256(password: &[u8], salt: &[u8], iterations: u32) -> [u8; 32] {
    let mut mac = Hmac::<Sha256>::new_from_slice(password).expect("hmac accepts any key length");
    mac.update(salt);
    mac.update(&1u32.to_be_bytes());
    let mut u: [u8; 32] = mac.finalize().into_bytes().into();
    let mut out = u;
    for _ in 1..iterations {
        let mut mac = Hmac::<Sha256>::new_from_slice(password).expect("hmac accepts any key length");
        mac.update(&u);
        u = mac.finalize().into_bytes().into();
        for (a, b) in out.iter_mut().zip(u.iter()) {
            *a ^= b;
        }
    }
    out
}

pub fn hash_password(password: &str) -> String {
    let salt: [u8; 16] = rand::random();
    let digest = pbkdf2_sha256(password.as_bytes(), &salt, ITERATIONS);
    let engine = base64::engine::general_purpose::STANDARD;
    format!(
        "pbkdf2_sha256${}${}${}",
        ITERATIONS,
        engine.encode(salt),
        engine.encode(digest)
    )
}

pub fn verify_password(password: &str, stored: &str) -> bool {
    let engine = base64::engine::general_purpose::STANDARD;
    let parts: Vec<&str> = stored.split('$').collect();
    if parts.len() != 4 || parts[0] != "pbkdf2_sha256" {
        return false;
    }
    let Ok(iterations) = parts[1].parse::<u32>() else {
        return false;
    };
    let (Ok(salt), Ok(expected)) = (engine.decode(parts[2]), engine.decode(parts[3])) else {
        return false;
    };
    let actual = pbkdf2_sha256(password.as_bytes(), &salt, iterations);
    constant_time_eq(&actual, &expected)
}

/// 32-byte random token, hex encoded - returned once, only its hash is stored.
pub fn new_token() -> String {
    let bytes: [u8; 32] = rand::random();
    hex::encode(bytes)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn password_roundtrip() {
        let stored = hash_password("Secret123!");
        assert!(verify_password("Secret123!", &stored));
        assert!(!verify_password("wrong", &stored));
        assert!(!verify_password("Secret123!", "garbage"));
    }

    #[test]
    fn role_hierarchy() {
        assert!(Role::SuperAdmin.can_manage_users());
        assert!(!Role::HRAdmin.can_manage_users());
        assert!(Role::HRAdmin.can_approve());
        assert!(Role::PayrollOfficer.can_export_payroll());
        assert!(!Role::Member.can_approve());
        let supervisor = AuthUser {
            id: Some(1),
            email: "s@x".into(),
            role: Role::DeptSupervisor,
            department_id: Some(3),
        };
        assert!(supervisor.can_see_department(Some(3)));
        assert!(!supervisor.can_see_department(Some(4)));
        assert!(!supervisor.can_see_department(None));
    }
}
