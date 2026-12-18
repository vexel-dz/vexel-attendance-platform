"""Manual live check for the Anvil anchor service.

Anchors a Merkle root on a temporary Anvil node and reads it back:

    docker network create anchor-test
    docker run -d --rm --name anvil-test --network anchor-test \
        ghcr.io/foundry-rs/foundry:latest "anvil --host 0.0.0.0"
    docker run --rm --network anchor-test -v "$PWD/app:/app" -w /app \
        -e ANVIL_RPC_URL=http://anvil-test:8545 vexel-attendance-app:latest \
        python app/tests/anchor_live_check.py

Not collected by pytest (no test_ prefix).
"""

from services.anchor import anchor_root, read_anchored_root
from services.merkle import merkle_root

root = merkle_root(["ab" * 32, "cd" * 32])
tx_hash = anchor_root(root)
retrieved = read_anchored_root(tx_hash)
assert retrieved == "0x" + root, f"anchored root mismatch: {retrieved} != 0x{root}"
print(f"LIVE ANCHOR OK tx={tx_hash} root={root}")
