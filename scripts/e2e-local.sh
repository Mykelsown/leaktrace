#!/usr/bin/env bash
# End-to-end check on a local anvil chain, using cast + curl in place of a browser wallet.
# Needs: anvil running on :8545, contracts deployed (see README), backend on :8000.
# Keys below are anvil's public default test keys. Never use them on a real network.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$PATH:$HOME/.foundry/bin"
RPC=http://127.0.0.1:8545
API=http://127.0.0.1:8000/api
OUT="${E2E_OUT:-$(mktemp -d)}"

OWNER_PK=0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80
PARTNER_PK=0x5de4111afa1a4b94908f83103eb1f1706367c2e68ca870fc3fb9a804cdab365a
NEW_HOLDER=0x90F79bf6EB2c4f870365E785982E1f101E93b906
PARTNER=$(cast wallet address --private-key $PARTNER_PK)

CFG=$(curl -sf $API/config)
LT=$(echo "$CFG" | python3 -c "import json,sys; print(json.load(sys.stdin)['leaktrace_address'])")
USDC=$(echo "$CFG" | python3 -c "import json,sys; print(json.load(sys.stdin)['usdc_address'])")
json() { python3 -c "import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1]))" "$1"; }
step() { printf '\n== %s\n' "$1"; }

step "Owner uploads CSV"
HASH=$(curl -sf -F file=@"$ROOT/sample-data/customers.csv" $API/datasets/upload | json "d['content_hash']")
echo "content hash $HASH"

step "Owner registers dataset onchain (25 USDC, 30 days)"
cast send -q --rpc-url $RPC --private-key $OWNER_PK $LT \
  "registerDataset(bytes32,string,uint256,uint64)" "$HASH" "file:customers.csv" 25000000 2592000
DS=$(( $(cast call --rpc-url $RPC $LT "nextDatasetId()(uint256)") - 1 ))
echo "dataset #$DS"

step "Partner gets test USDC, approves, buys license"
cast send -q --rpc-url $RPC --private-key $OWNER_PK $USDC "mint(address,uint256)" $PARTNER 100000000
cast send -q --rpc-url $RPC --private-key $PARTNER_PK $USDC "approve(address,uint256)" $LT 25000000
cast send -q --rpc-url $RPC --private-key $PARTNER_PK $LT "purchaseLicense(uint256,string)" $DS "model training"
LIC=$(( $(cast call --rpc-url $RPC $LT "nextLicenseId()(uint256)") - 1 ))
echo "license #$LIC owned by $(cast call --rpc-url $RPC $LT "ownerOf(uint256)(address)" $LIC)"

step "Partner signs and downloads a fingerprinted copy"
M=$(curl -sf "$API/licenses/$LIC/download-message?address=$PARTNER")
MSG=$(echo "$M" | json "d['message']"); TS=$(echo "$M" | json "d['timestamp']")
SIG=$(cast wallet sign --private-key $PARTNER_PK "$MSG")
curl -sf -D "$OUT/headers" -o "$OUT/partner-copy.csv" -H 'Content-Type: application/json' \
  -d "{\"address\":\"$PARTNER\",\"timestamp\":$TS,\"signature\":\"$SIG\"}" $API/licenses/$LIC/download
grep -i "x-file-hash\|x-access-tx" "$OUT/headers"
echo "rows: original $(wc -l < "$ROOT/sample-data/customers.csv"), partner copy $(wc -l < "$OUT/partner-copy.csv")"

step "Wrong wallet tries to download with the partner's signature (expect 401)"
curl -s -o /dev/null -w "%{http_code}\n" -H 'Content-Type: application/json' \
  -d "{\"address\":\"$NEW_HOLDER\",\"timestamp\":$TS,\"signature\":\"$SIG\"}" $API/licenses/$LIC/download

step "Owner approves a transfer, partner moves the license to a new holder"
cast send -q --rpc-url $RPC --private-key $OWNER_PK $LT "approveLicenseTransfer(uint256,address)" $LIC $NEW_HOLDER
cast send -q --rpc-url $RPC --private-key $PARTNER_PK $LT "transferFrom(address,address,uint256)" $PARTNER $NEW_HOLDER $LIC

step "Leak: partner's copy shows up with header removed and rows shuffled"
tail -n +2 "$OUT/partner-copy.csv" | shuf > "$OUT/leaked.csv"
curl -sf -F file=@"$OUT/leaked.csv" $API/leaks/detect | python3 -m json.tool

step "Same leaked file again (expect already_reported, no second tx)"
curl -sf -F file=@"$OUT/leaked.csv" $API/leaks/detect | json "(d['found'], d['already_reported'], d['accessor'])"

step "Clean original file (expect found False)"
curl -sf -F file=@"$ROOT/sample-data/customers.csv" $API/leaks/detect | json "d['found']"

step "Onchain leak count and reconcile"
echo "leakCount(#$LIC) = $(cast call --rpc-url $RPC $LT "leakCount(uint256)(uint256)" $LIC)"
curl -sf $API/licenses >/dev/null  # triggers indexer sync
curl -sf $API/reconcile | python3 -m json.tool

step "Recent indexed events"
curl -sf $API/activity | json "'\n'.join(e['name'] for e in d['events'][:12])"
echo -e "\nE2E done. Files in $OUT"
