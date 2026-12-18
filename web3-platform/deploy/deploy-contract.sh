#!/bin/sh
# Deploy AttendanceMerkleRegistry to the local Anvil node and publish the
# address to the shared volume consumed by the backend anchor worker.
set -eu

cd /app
mkdir -p shared

echo ">> waiting for anvil at $RPC_URL ..."
i=0
until cast chain-id --rpc-url "$RPC_URL" >/dev/null 2>&1; do
  i=$((i + 1))
  if [ "$i" -gt 60 ]; then
    echo "ERROR: anvil not reachable at $RPC_URL" >&2
    exit 1
  fi
  sleep 2
done
echo ">> anvil is up (chain id $(cast chain-id --rpc-url "$RPC_URL"))"

echo ">> building contracts"
forge build

echo ">> deploying AttendanceMerkleRegistry"
OUT=$(forge create src/AttendanceMerkleRegistry.sol:AttendanceMerkleRegistry \
  --rpc-url "$RPC_URL" \
  --private-key "$DEPLOYER_PRIVATE_KEY" \
  --broadcast --json)

ADDR=$(printf '%s' "$OUT" | sed -n 's/.*"deployedTo"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')
if [ -z "$ADDR" ]; then
  echo "ERROR: deploy failed:" >&2
  echo "$OUT" >&2
  exit 1
fi

printf '%s' "$ADDR" >shared/address.txt
echo ">> deployed at $ADDR (written to shared/address.txt)"
