//! HMAC-SHA256 TOTP for rotating kiosk QR codes (15-second window) - the
//! dynamic fallback when no camera/fingerprint reader is available.
//! Fully offline: the shared secret lives in the backend settings table.

use hmac::{Hmac, Mac};
use sha2::Sha256;

pub const STEP_SECONDS: u64 = 15;

pub fn totp(secret: &[u8], counter: u64) -> u32 {
    let mut mac = Hmac::<Sha256>::new_from_slice(secret).expect("hmac accepts any key length");
    mac.update(&counter.to_be_bytes());
    let digest = mac.finalize().into_bytes();
    let offset = (digest[19] & 0x0f) as usize;
    let code = ((digest[offset] as u32 & 0x7f) << 24)
        | ((digest[offset + 1] as u32) << 16)
        | ((digest[offset + 2] as u32) << 8)
        | (digest[offset + 3] as u32);
    code % 1_000_000
}

pub fn code_at(secret: &[u8], unix_seconds: u64) -> String {
    format!("{:06}", totp(secret, unix_seconds / STEP_SECONDS))
}

pub fn seconds_left(unix_seconds: u64) -> u64 {
    STEP_SECONDS - (unix_seconds % STEP_SECONDS)
}

/// Accept the current step and one step of clock skew in each direction.
pub fn verify(secret: &[u8], unix_seconds: u64, code: &str) -> bool {
    let counter = unix_seconds / STEP_SECONDS;
    (counter.saturating_sub(1)..=counter + 1).any(|c| format!("{:06}", totp(secret, c)) == code.trim())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn roundtrip_and_window() {
        let secret = b"kiosk-shared-secret";
        let now = 1_700_000_000;
        let code = code_at(secret, now);
        assert_eq!(code.len(), 6);
        assert!(verify(secret, now, &code));
        // still valid one step later (skew window)
        assert!(verify(secret, now + STEP_SECONDS, &code));
        // expired after three steps
        assert!(!verify(secret, now + 3 * STEP_SECONDS, &code));
        // wrong code rejected
        assert!(!verify(secret, now, "000000") || code == "000000");
    }

    #[test]
    fn counter_changes_code() {
        let secret = b"s";
        assert_ne!(totp(secret, 1), totp(secret, 2));
    }
}
