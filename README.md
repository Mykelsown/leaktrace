# LeakTrace

**Every copy of your data is unique. Every leak has a name.**

Companies share data all the time: with B2B partners, with vendors that train ML models on it. Once a file leaves the building, nobody can prove who leaked it. LeakTrace makes every shared copy traceable, and puts the license, every download and every leak report onchain.

Built at the Hackmamba Lagos Hackathon, 11 Dec 2026.

**Live demo:** https://leaktrace-ledger.netlify.app (connect a wallet on Avalanche Fuji)

## How it works

1. **Register.** The data owner uploads a CSV to the LeakTrace server and registers it onchain. Only the file's keccak256 hash goes onchain, never the data.
2. **License.** Partners get an **ERC-721 license NFT** (dataset, purpose, expiry). They buy it with **testnet USDC (ERC-20)** through `approve` then `purchaseLicense`, or the owner issues it directly for a B2B deal.
3. **Download.** The partner signs a message with their wallet. The gateway checks the license **onchain** (holder, expiry, revocation), then serves a copy with hidden **canary rows** unique to that wallet. It records the copy's hash onchain with `logAccess`.
4. **Catch the leak.** If a file turns up somewhere it should not be, upload it to LeakTrace. The backend finds the canary rows, names the license and the wallet that downloaded it, and writes a `LeakReported` event onchain.

The canary rows look like real records: a fresh customer id, a made-up name, an email that matches the name, and other fields copied from real rows. The match still works if the header is removed and the rows are shuffled.

### Design decisions

- **Leaks are attributed to the downloader, not the current holder.** If a license is transferred after a download, a leak of that copy still points at whoever downloaded it (`hasAccessed[licenseId][accessor]`). A test covers this.
- **Transfers need the data owner's approval.** A resold license is itself a leak, so `_update` blocks owner-to-owner transfers unless the dataset owner approved that exact recipient. The approval works only once.
- **The chain is the source of truth for permissions.** The gateway reads `ownerOf` / `isValid` live and does not trust the database for access decisions.
- **The indexer is idempotent.** Events are stored under a unique `(tx_hash, log_index)`, so a worker that processes the same log twice changes nothing. `/api/reconcile` compares every indexed license with live chain state and lists mismatches.
- **The payment is pulled before the mint**, and `_mint` (not `_safeMint`) is used, so there is no receiver callback and no reentrancy window after payment.

## Architecture

```
React + wagmi/viem  ──  wallet: register, buy (approve + purchase), sign download
        │                tx status: approve in wallet → pending → confirmed / failed
        ▼
LeakTrace.sol on Avalanche Fuji  (ERC-721 + AccessControl + SafeERC20, OpenZeppelin)
        │  DatasetRegistered, LicenseIssued, Transfer, LicenseRevoked,
        │  TransferApproved, AccessLogged, LeakReported
        ▼
Django + PostgreSQL
   indexer    contract events → Postgres (idempotent)
   gateway    signature + onchain check → fingerprinted CSV → logAccess
   detect     leaked file → canary match → reportLeak
   reconcile  chain vs DB diff
```

| Path | What it is |
|---|---|
| `contracts/src/LeakTrace.sol` | The license contract |
| `contracts/test/LeakTrace.t.sol` | 19 Foundry tests, including fuzz |
| `backend/core/chain.py` | The only module that talks to the chain |
| `backend/core/services.py` | Indexer, gateway, leak detection, reconcile |
| `backend/core/fingerprint.py` | Canary row generation and matching |
| `frontend/src/` | Data owner, Partner and Leak check tabs, onchain activity feed |
| `scripts/e2e-local.sh` | Full flow on a local chain using cast + curl |

## Deployed contract

| | |
|---|---|
| Network | Avalanche Fuji C-Chain (43113) |
| LeakTrace | [`0x1DEA2a156Fa5Dd50e12EfB0E9D7834Ec2004BbA8`](https://testnet.snowtrace.io/address/0x1DEA2a156Fa5Dd50e12EfB0E9D7834Ec2004BbA8) (verified) |
| Payment token | Circle testnet USDC [`0x5425890298aed601595a70AB815c96711a31Bc65`](https://testnet.snowtrace.io/token/0x5425890298aed601595a70AB815c96711a31Bc65) |
| Deploy tx | [`0xd7402ee3...cb59ca84`](https://testnet.snowtrace.io/tx/0xd7402ee3e0200354d3e46f7226edea3872736af36958b20352f6682cfb59ca84) (block 62467135) |
| Example leak report | [`0x0217d03e...a269d65b`](https://testnet.snowtrace.io/tx/0x0217d03ed7e3e78ce46f443c8d6360de8a312776e89ff06c6c118918a269d65b) |

## Run it locally

Needs Foundry, Python 3.12+, Node 20+ and PostgreSQL.

```bash
# 1. contracts
cd contracts
forge install OpenZeppelin/openzeppelin-contracts@v5.7.0 foundry-rs/forge-std --no-git
forge test
anvil   # in its own terminal

# 2. deploy to anvil (anvil's public test keys; local only)
PRIVATE_KEY=0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80 \
OPERATOR_ADDRESS=0x70997970C51812dc3A010C7d01b50e0d17dc79C8 \
forge script script/Deploy.s.sol --rpc-url local --broadcast
# prints the LeakTrace and MockUSDC addresses

# 3. backend
cd ../backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env    # fill LEAKTRACE_ADDRESS, USDC_ADDRESS, OPERATOR_PRIVATE_KEY (anvil account #1)
createdb leaktrace
.venv/bin/python manage.py migrate
.venv/bin/python manage.py runserver   # API on :8000
.venv/bin/python manage.py run_indexer # optional: background indexer (the API also syncs on read)

# 4. frontend
cd ../frontend
npm install && npm run dev            # http://localhost:5173

# 5. full flow without a browser
../scripts/e2e-local.sh
```

## Deploy to Avalanche Fuji

1. Create a **test-only** deployer wallet and a separate operator wallet. Get Fuji AVAX for both from the Avalanche faucet. Get Fuji USDC from the Circle faucet for any wallet that will buy a license.
2. `cp contracts/.env.example contracts/.env` and fill it in. Check the USDC address against Circle's docs.
3. Deploy and verify:
   ```bash
   cd contracts && source .env
   forge script script/Deploy.s.sol --rpc-url fuji --broadcast --verify
   ```
4. In `backend/.env` set `RPC_URL=https://avalanche-fuji-c-chain-rpc.publicnode.com`, `CHAIN_ID=43113`, `LEAKTRACE_ADDRESS`, `USDC_ADDRESS`, `OPERATOR_PRIVATE_KEY`, `INDEXER_START_BLOCK` (the deploy block) and `EXPLORER_URL=https://testnet.snowtrace.io`.
5. Restart the backend and open the frontend. MetaMask will offer to switch to Fuji.
6. Fill in the "Deployed contract" table above.

## Host it for free

- **Database:** a free Neon Postgres project. Copy its connection string.
- **API:** a second Vercel project with root directory `backend`. Vercel detects Django, collects static files and runs migrations through `[tool.vercel.scripts]` in `pyproject.toml`. Set `DJANGO_DEBUG=false`, `DJANGO_ALLOWED_HOSTS=.vercel.app`, `DJANGO_SECRET_KEY`, `FINGERPRINT_SECRET`, `DATABASE_URL`, `OPERATOR_PRIVATE_KEY` (the wallet holding `OPERATOR_ROLE`), `CORS_ALLOWED_ORIGINS` (the frontend URL) and the chain values from `.env.example`.
- **Frontend:** Netlify builds `frontend` using `netlify.toml` and proxies `/api/*` to the API project, so the browser talks to one origin and never needs to reach `vercel.app` directly (useful on networks that block it).

Uploaded CSVs are stored in Postgres, so they survive restarts on hosts with ephemeral disks. Vercel limits request bodies to 4.5 MB, so keep uploaded CSVs under that.

## Tests

```bash
cd contracts && forge test        # 19 tests: payment, permissions, expiry, transfer gating, leak attribution, fuzz
cd backend && .venv/bin/pytest    # 13 tests: fingerprinting, idempotent indexer, signed downloads, leak reporting, reconcile
scripts/e2e-local.sh              # live flow on anvil
```

## Limitations

- Fingerprinting covers CSV files. A leaker who knows the scheme and deletes rows they cannot verify could remove canaries. More canary rows and column-level watermarks would make that harder.
- The gateway holds the operator key and the fingerprint secret. In production these would sit in a KMS or HSM.
- Public RPCs rate-limit aggressively. The indexer uses one `eth_getLogs` per block range and API reads resync at most every `SYNC_MIN_INTERVAL` seconds; for a shared network (like a venue) use a private RPC key.
- The indexer does not handle chain reorgs. On Fuji this is low risk, and a confirmation delay would close the gap.
- Testnet only. No token is launched: payments use Circle's testnet USDC on Fuji, and `MockUSDC` exists only for tests and local anvil runs.

## Built with

Solidity, Foundry, OpenZeppelin Contracts v5.7, Django 6, web3.py 8, PostgreSQL, React 19, Vite, wagmi 3, viem 2, TanStack Query. The frontend started from the Vite `react-ts` template.
