use anyhow::{bail, Result};

#[derive(Clone, Debug)]
pub struct Config {
    pub bind_addr: String,
    pub database_url: String,
    pub rpc_url: String,
    pub chain_id: u64,
    pub contract_address_file: String,
    pub anchorer_private_key: String,
    pub anchor_interval_secs: u64,
    pub admin_token: String,
    /// LAN allow-list for check-ins (CIDR). Empty = unrestricted.
    pub allowed_cidrs: Vec<String>,
    /// Encrypted backup output directory (Docker volume).
    pub backup_dir: String,
    /// 32-byte hex key for backup encryption. Empty = backups disabled.
    pub backup_key: String,
    pub backup_interval_secs: u64,
    /// When true, punches must carry a registered kiosk token.
    pub require_kiosk_token: bool,
}

fn env_or(key: &str, default: &str) -> String {
    std::env::var(key).unwrap_or_else(|_| default.to_string())
}

impl Config {
    pub fn from_env() -> Result<Self> {
        let admin_token = std::env::var("ADMIN_TOKEN").unwrap_or_default();
        if admin_token.is_empty() || admin_token.to_uppercase().starts_with("CHANGE_ME") {
            bail!(
                "ADMIN_TOKEN is missing or a placeholder - generate one with \
                 `openssl rand -hex 32` and set it in .env"
            );
        }
        Ok(Self {
            bind_addr: env_or("BIND_ADDR", "0.0.0.0:3000"),
            database_url: env_or("DATABASE_URL", "sqlite:///data/attendance.db"),
            rpc_url: env_or("RPC_URL", "http://anvil:8545"),
            chain_id: std::env::var("CHAIN_ID")
                .ok()
                .and_then(|v| v.parse().ok())
                .unwrap_or(31337),
            contract_address_file: env_or(
                "CONTRACT_ADDRESS_FILE",
                "/data/contracts/address.txt",
            ),
            anchorer_private_key: std::env::var("ANCHORER_PRIVATE_KEY").unwrap_or_default(),
            anchor_interval_secs: std::env::var("ANCHOR_INTERVAL_SECS")
                .ok()
                .and_then(|v| v.parse().ok())
                .unwrap_or(3600),
            admin_token,
            allowed_cidrs: std::env::var("ALLOWED_CIDRS")
                .unwrap_or_default()
                .split(',')
                .map(str::trim)
                .filter(|v| !v.is_empty())
                .map(str::to_string)
                .collect(),
            backup_dir: env_or("BACKUP_DIR", "/data/backups"),
            backup_key: std::env::var("BACKUP_KEY").unwrap_or_default(),
            backup_interval_secs: std::env::var("BACKUP_INTERVAL_SECS")
                .ok()
                .and_then(|v| v.parse().ok())
                .unwrap_or(21600),
            require_kiosk_token: env_or("REQUIRE_KIOSK_TOKEN", "0") == "1",
        })
    }

    pub fn lan_domain(&self) -> String {
        std::env::var("DOMAIN").unwrap_or_else(|_| "vexel-soft.dz".to_string())
    }
}
