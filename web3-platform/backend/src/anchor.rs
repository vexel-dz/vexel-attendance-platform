//! Background worker anchoring Merkle roots of the audit chain on-chain.
//!
//! Runs against the local Anvil node through AttendanceMerkleRegistry.
//! The contract address is read from the shared volume written by the
//! one-shot `contract-deploy` service.

use std::{str::FromStr, time::Duration};

use alloy::{
    primitives::{Address, B256},
    providers::ProviderBuilder,
    signers::local::PrivateKeySigner,
    sol,
};
use anyhow::{anyhow, Context, Result};
use sqlx::SqlitePool;

use crate::{config::Config, merkle};

sol! {
    #[sol(rpc)]
    contract AttendanceMerkleRegistry {
        function anchor(bytes32 root, uint64 count) external returns (uint256 id);
        function anchorCount() external view returns (uint256);
        function verify(bytes32 root) external view returns (bool);
    }
}

pub fn spawn(cfg: Config, pool: SqlitePool) {
    tokio::spawn(async move {
        // The node and the contract deployer may come up after us.
        tokio::time::sleep(Duration::from_secs(20)).await;
        loop {
            match anchor_once(&cfg, &pool).await {
                Ok(true) => tracing::info!("audit Merkle root anchored on-chain"),
                Ok(false) => {}
                Err(err) => tracing::warn!("anchor pass skipped: {err:#}"),
            }
            tokio::time::sleep(Duration::from_secs(cfg.anchor_interval_secs)).await;
        }
    });
}

async fn anchor_once(cfg: &Config, pool: &SqlitePool) -> Result<bool> {
    let address_hex = std::fs::read_to_string(&cfg.contract_address_file).unwrap_or_default();
    let address_hex = address_hex.trim();
    if address_hex.is_empty() {
        return Err(anyhow!("contract address not deployed yet"));
    }
    let address = Address::from_str(address_hex).context("invalid contract address")?;

    let last_id: i64 = sqlx::query_scalar("SELECT COALESCE(MAX(last_id), 0) FROM anchors")
        .fetch_one(pool)
        .await?;
    let hashes: Vec<String> =
        sqlx::query_scalar("SELECT hash FROM audit_log WHERE id > ? ORDER BY id")
            .bind(last_id)
            .fetch_all(pool)
            .await?;
    if hashes.is_empty() {
        return Ok(false);
    }
    let max_id: i64 = sqlx::query_scalar("SELECT MAX(id) FROM audit_log")
        .fetch_one(pool)
        .await?;

    let root_hex = merkle::merkle_root(&hashes);
    let root = B256::from_str(&format!("0x{root_hex}")).context("invalid merkle root")?;

    let signer = PrivateKeySigner::from_str(&cfg.anchorer_private_key)
        .context("invalid ANCHORER_PRIVATE_KEY")?;
    let provider = ProviderBuilder::new()
        .wallet(signer)
        .connect_http(cfg.rpc_url.parse()?);
    let registry = AttendanceMerkleRegistry::new(address, &provider);

    let receipt = registry
        .anchor(root, hashes.len() as u64)
        .send()
        .await?
        .get_receipt()
        .await?;

    sqlx::query("INSERT INTO anchors (merkle_root, leaf_count, last_id, tx_hash) VALUES (?, ?, ?, ?)")
        .bind(&root_hex)
        .bind(hashes.len() as i64)
        .bind(max_id)
        .bind(format!("{:#x}", receipt.transaction_hash))
        .execute(pool)
        .await?;

    Ok(true)
}
