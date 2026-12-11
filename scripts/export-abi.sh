#!/usr/bin/env bash
# Copies the compiled LeakTrace ABI to the backend and frontend.
# Run after changing the contract: (cd contracts && forge build) && scripts/export-abi.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/contracts/out/LeakTrace.sol/LeakTrace.json"
python3 -c "import json,sys; print(json.dumps(json.load(open(sys.argv[1]))['abi'], indent=2))" "$SRC" > "$ROOT/backend/core/abi/LeakTrace.json"
mkdir -p "$ROOT/frontend/src/abi"
cp "$ROOT/backend/core/abi/LeakTrace.json" "$ROOT/frontend/src/abi/LeakTrace.json"
echo "ABI exported"
