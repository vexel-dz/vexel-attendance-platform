"""Optional local Anvil Merkle root anchoring.

Design note: instead of pulling `web3`/`eth-account` into the air-gapped app
image, the root is anchored as the input data of a zero-value transaction sent
from Anvil's unlocked dev account (`eth_sendTransaction`). Standard library
only, no ABI/selector needed, and the root is permanently recorded on the
local chain - readable back from the transaction.

The contract-based variant (AttendanceMerkleRegistry) lives in the Rust
reference implementation; both anchor the same Merkle root.
"""

import json
import logging
import os
import time
import urllib.request

logger = logging.getLogger("vexel")


def rpc(url: str, method: str, params: list):
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    request = urllib.request.Request(
        url, data=payload, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        body = json.loads(response.read().decode())
    if body.get("error"):
        raise RuntimeError(body["error"].get("message", "RPC error"))
    return body.get("result")


def _rpc_url(rpc_url: str | None = None) -> str:
    return rpc_url or os.environ.get("ANVIL_RPC_URL", "http://anvil:8545")


def anchor_root(root_hex: str, *, rpc_url: str | None = None, from_account: str | None = None) -> str:
    """Send the 32-byte Merkle root as tx data on the local chain. Returns the tx hash."""
    url = _rpc_url(rpc_url)
    root = root_hex.removeprefix("0x").lower()
    if len(root) != 64 or any(c not in "0123456789abcdef" for c in root):
        raise ValueError("root must be 32 bytes of hex")
    accounts = rpc(url, "eth_accounts", [])
    if not accounts:
        raise RuntimeError("anvil exposes no unlocked accounts")
    sender = from_account or accounts[0]
    return rpc(
        url,
        "eth_sendTransaction",
        [{"from": sender, "to": sender, "value": "0x0", "data": "0x" + root}],
    )


def read_anchored_root(tx_hash: str, *, rpc_url: str | None = None) -> str:
    """Read back the anchored root from a transaction's input data."""
    transaction = rpc(_rpc_url(rpc_url), "eth_getTransactionByHash", [tx_hash]) or {}
    return transaction.get("input", "")


def spawn_worker() -> None:
    """Hourly worker: Merkle root of the audit chain -> local Anvil."""
    import threading

    def loop() -> None:
        from sqlalchemy import select

        from database import SessionLocal
        from models import AuditLog
        from services.merkle import merkle_root

        interval = int(os.environ.get("ANCHOR_INTERVAL_SECS", "3600"))
        while True:
            try:
                with SessionLocal() as db:
                    hashes = [
                        h
                        for h in db.execute(
                            select(AuditLog.hash)
                            .where(AuditLog.hash.is_not(None))
                            .order_by(AuditLog.id)
                        ).scalars()
                        if h
                    ]
                if hashes:
                    root = merkle_root(hashes)
                    tx_hash = anchor_root(root)
                    logger.info("audit Merkle root %s anchored on-chain: %s", root, tx_hash)
            except Exception as exc:  # noqa: BLE001 - anchoring is optional, never fatal
                logger.warning("anchor pass skipped: %s", exc)
            time.sleep(interval)

    threading.Thread(target=loop, daemon=True).start()
