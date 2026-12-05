<p align="left">
  <img src="../logos/logo-symbol-color-dark.png" alt="NearDesk Logo" width="64" />
</p>

# NearDesk API Specification

Two hosts, no relay in between:

| Host | Serves | Runs on |
|---|---|---|
| `apps/api` (FastAPI) | the board API: telemetry, files, terminal, fleet, NEAR agent | the edge node |
| `apps/web` (Next.js) | the operator session: `/v1/auth/wallet/*` | Vercel (server functions) |

The web app talks to the board **directly**; there is no tunnel, no relay and
no public URL to keep alive. The wallet login path lives in the web app on
purpose: signing in must work even when the board is unreachable, because it
only needs the NEAR chain.

The `apps/api` endpoints below are listed on `http://localhost:8000`.

---

## 0. Operator Session (read this first)

The API is the authority on **who is asking**. Device/board connectivity is a
separate concern: the desk boots with or without a board attached.

There are two implementations of the same protocol:

| | challenge / verify | who runs it |
|---|---|---|
| Wallet path | `/v1/auth/wallet/challenge`, `/v1/auth/wallet/verify` | the desk web app (Vercel server functions) |
| Node path | `/v1/auth/challenge`, `/v1/auth/verify`, `/v1/auth/sign_challenge` | `apps/api` (the board) |

The wallet path lives in the web app on purpose: **logging in must not depend
on the board being reachable**. It only needs the NEAR chain. Both paths mint
the same kind of session (HMAC-SHA256 with `DESK_AUTH_SECRET`), so a session
issued by one is accepted by the other.

### 1. The web asks the wallet to sign

```
POST /v1/auth/wallet/challenge   { "account_id": "<near account>" }   // optional
-> { "challenge": "...", "nonce": "...", "sign_nonce": "<base64 32B>",
     "recipient": "neardesk-auth", "timestamp": ..., "ttl_seconds": 300 }
```

The wallet signs `challenge` with **NEP-413**: a Borsh payload behind a domain
tag, hashed with SHA-256 and signed with Ed25519.

```
payload = u32_le(2**31 + 413) || borsh(Payload{
    message: string,        // the challenge
    nonce: [u8; 32],        // the sign_nonce
    recipient: string,      // "neardesk-auth"
    callbackUrl: Option<String>,
})
digest = sha256(payload)
signature = ed25519_sign(digest)     # base64
```

The signing public key travels as `ed25519:<base58>`. Meteor signs
`callbackUrl` as `None`; other wallets include the page URL, and both are
accepted.

`recipient` is chosen by the server and must be used verbatim: it is what
stops a signature produced for another dapp from being replayed here. A
signature made for a different message *or* a different recipient is rejected
(401 `INVALID_SIGNATURE`).

The browser and the server share one implementation of this, checked against
the official NEP-413 test vectors (`npm run test:nep413` in `apps/web`).

### 2. The server verifies against the chain

```
POST /v1/auth/wallet/verify
{ "account_id": "...", "public_key": "ed25519:...", "signature": "<base64>",
  "nonce": "...", "sign_nonce": "<base64 32B>", "timestamp": ..., "network": "testnet" }
-> { "verified": true, "role": "operator_owner" | "guest_fenced", "expires_in": 86400 }
  (no session token in the body — desk login mints the HttpOnly cookie via the BFF)
```

The server rebuilds the challenge from the data it issued (never from the
client), checks the signature mathematically, and checks that the public key is
an active access key of the account on NEAR. The nonce is single-use with a
300 s TTL. **No session is issued unless `verified: true`.**

Failure modes are honest and distinct:

| status | code | meaning |
|---|---|---|
| 401 | `INVALID_SIGNATURE` | the signature does not match the challenge |
| 401 | `KEY_NOT_AUTHORIZED` | valid signature, but the key is not an on-chain access key of the account |
| 401 | (challenge expired / already used) | ask for a fresh challenge |
| 503 | `RPC_UNAVAILABLE` | the NEAR RPC did not answer (rate limited): **your wallet is fine, retry** |

The board API exposes the same contract at `/v1/auth/challenge` and
`/v1/auth/verify` (its challenge also carries `sign_nonce` and `recipient`, so
it accepts NEP-413 signatures too). A node that has no wallet of its own can
use `POST /v1/auth/sign_challenge` (account + nonce) to sign the challenge with
the node key; the same verify endpoint then issues the session.

### 3. Every privileged call carries the session

```
Authorization: Bearer <token>
```

The token is HMAC-SHA256 signed with `DESK_AUTH_SECRET` (payload:
`sub`, `pk`, `role`, `is_owner`, `network`, `iat`, `exp`). The browser cannot
forge one, and the server attributes every action to the operator account.

A board accepts only sessions of the account it is paired to (`403` for any other
account, and for everything except claiming while it is unclaimed). The evaluator
session is accepted only through the board's relay link.

```
GET /v1/auth/session         -> { "authenticated": true, "account_id": "...", "role": "...", "is_owner": false, "expires_at": ... }
GET /v1/auth/wallet/session  -> same, checked by the web app (no board needed)
```

**Requires a session (`401` without a valid token):** `/v1/edge/files*`,
`/v1/memory`, `/v1/approvals*`, `/v1/chat`, `/v1/jobs/*` (write), `/v1/browser/action`,
`/v1/near/derive`, `/v1/near/intents/quote`, `/v1/near/intents/prepare`,
`/v1/near/agent/did/resolve`, `/v1/board/terminal`, `/v1/vault*`, `/v1/brains*`.

**Requires the owner role (`403` for guests):** `/v1/near/account/broadcast_test`.

Open (no session): `/health`, `/v1/telemetry`, `/v1/board/*`, `/v1/budget`,
`/v1/near/account`, `/v1/near/fencing`, `/v1/near/audit`, `/v1/near/attestation`,
`/v1/near/models`, `/v1/near/agent/profile|did|credential|economy`,
`/v1/pair/status`, `/v1/pair/discover`, `/v1/webrtc/*`, `/setup`, `/v1/auth/*`.

### 4. Hardware registry (the fleet)

The registry is **anchored in a NEAR contract**, not in a file of the server.
Nobody central keeps it: the contract stores what the station declares and the
operator consents to, and anybody can read it back and check the signatures.

**How a board names itself.** A board answers with its own serial:
`JetsonNano` + 8 hexadecimal digits in uppercase (`JetsonNano0F9C50D4`), no
`0x` prefix. The serial is assigned on the first boot and kept in the board's
own data directory (`$DATA_DIR/board_id`), so the same board keeps the same
name across restarts and two boards never answer with the same name. The desk
never invents a name for hardware that did not answer: the pairing wizard fills
the identifier with the serial the board reported, and leaves it empty
otherwise. `apps/api/app/board/identity.py` is the single source of that
convention (API, board agent and container entrypoint all follow it).

Production (mainnet) registry: implicit account
`8f34aef046575250c7bcbb607e8f53588c615e80d916b8b915c6a060221c03a8`
(see `AGENTS.md`). Testnet examples below use `registry.neardesk-op-7708.testnet`.
Views: `registrations_for(owner)`, `all_registrations()`, `station_of(board_id)`,
`owner_of(board_id)`, `registration_count()`.

**Reading it (the web app does this, no board and no relay involved):**

`GET /v1/registry` is a server function of the desk web app (session required).
It asks a public RPC for `registrations_for(<operator of the session>)` and
answers with the same shape the fleet pane has always used:

```json
{
  "operator": "operator.testnet",
  "boards": [
    {
      "board_id": "JetsonNano0F9C50D4",
      "hardware_type": "NVIDIA Jetson Nano Developer Kit (4GB)",
      "endpoint": "http://192.168.55.1:8000",
      "connection_type": "on-chain",
      "paired_at": 277395704,
      "owner": "operator.testnet",
      "on_chain_registration": "signed",
      "declaration_verified": true,
      "declaration_pubkey": "ed25519:8fzv1QK..."
    }
  ],
  "count": 1,
  "source": "near-contract"
}
```

- A chain that cannot be read answers **503** with `chain_error: true`. That is
  not an empty registry: the client has to say "the chain did not answer",
  never "you have no boards".
- `paired_at` is the block height where the registration landed.

**Writing it (the station publishes, the operator consents):**

`POST /v1/registry/proposal` (session required, on the station) returns the
declaration and the station's signature over it:

```json
{
  "contract": "registry.neardesk-op-7708.testnet",
  "declaration": { "kind": "neardesk.hardware.declaration.v1", "...": "..." },
  "declaration_message": "{\"board_id\":\"...\",\"endpoint\":\"...\"}",
  "operator_nonce": "<32 bytes, hex>",
  "operator_recipient": "registry.neardesk-op-7708.testnet",
  "station_signature": "<Ed25519 over declaration_message, hex>",
  "station_pubkey": "ed25519:8fzv1QK..."
}
```

`declaration_message` is the exact text both sides sign (sorted keys, no
whitespace). The operator signs **that** text with the wallet, NEP-413, with
`operator_nonce` and `operator_recipient`, and hands the signature back:

`POST /v1/registry/publish` (session required, on the station):

```json
{
  "declaration": { "...": "..." },
  "station_signature": "<hex>",
  "station_pubkey": "ed25519:...",
  "operator_signature": "<NEP-413 signature, hex>",
  "operator_pubkey": "ed25519:..."
}
```

The station sends the transaction, so the chain proves which station declared
the board, and the contract checks **both** signatures before storing anything.
A bad operator signature is rejected with `401` and no gas is spent.

`GET /v1/fleet/registry` (session required) is the older, board-side view (the
JSON file of the station). The page no longer depends on it.

`POST /v1/pair/claim` (session required) enrolls a board locally:

```json
{ "board_id": "JetsonNano0F9C50D4", "ip_address": "192.168.55.1" }
```

Any verified operator may enroll a board that nobody owns yet (that is how a
new operator gets its first hardware). A board already registered by another
operator returns `403`.

---

## 1. System & Telemetry

### `GET /v1/health`
Returns system status, active LLM mode, and whether Jetson hardware is detected.

### `GET /v1/telemetry`
Returns real-time hardware telemetry:
```json
{
  "timestamp": 1731234567.89,
  "board_type": "NVIDIA Jetson Edge Node",
  "is_jetson": true,
  "cpu_percent": 18.4,
  "memory": {
    "total_mb": 8192,
    "used_mb": 2450,
    "percent": 29.9
  },
  "gpu": {
    "device": "NVIDIA Tegra Orin GPU",
    "load_percent": 34.0,
    "temperature_c": 48.5,
    "power_watts": 12.4
  },
  "status": "online"
}
```

### `GET /v1/budget`
Returns real-time financial spend against the strict $10.00 ceiling:
```json
{
  "max_budget_usd": 10.0,
  "warning_budget_usd": 8.0,
  "total_spent_usd": 0.0412,
  "remaining_budget_usd": 9.9588,
  "percent_used": 0.41,
  "total_calls": 3,
  "hard_limit_reached": false
}
```

### Board identity (DID) and its on-chain link to the owner

`GET /v1/near/agent/did` returns the board's own DID document (`did:near:<64 hex>`, controlled by the owner's wallet). `GET /v1/near/agent/did/verify` re-checks, from the registry contract alone, that the board really belongs to that wallet: the board's own signature, the owner's NEP-413 signature, that the owner's key is theirs, and that the identity is self-consistent. `POST /v1/registry/proposal` and `/publish` are owner-only.

### Per-account AI budget

> Served by the **NearDesk cloud** (`apps/cloud`, a Cloudflare Worker + D1), not by a board. Boards hold no NEAR AI key and keep no ledger; the web app reaches these endpoints at the same `/v1/budget*` paths through thin proxies. `POST /v1/chat` on a board forwards the operator's session to the cloud gateway (`POST /v1/gateway/chat`), which picks the model for the tier and charges the account.

A desk administrator (an account in the Worker secret `DESK_ADMINS`) hands out AI **credit** (USD) to NEAR accounts, inside the desk ceiling above.
Every chat call is charged to the caller's account at the real price of the model that served
it, so a Heavy request draws more than a Light one. Accounts with no credit cannot use the AI.
An administrator is never blocked by an allocation (only by the desk ceiling) but is metered for
visibility. Total allocations can never exceed the ceiling, and an allocation can never be set
below what the account already spent. A call is refused up front if the balance cannot cover
its worst case.

| Endpoint | Who | What |
|---|---|---|
| `GET /v1/budget/me` | any session | Own `allocated_usd`, `spent_usd`, `remaining_usd`, tokens, calls; `unmetered: true` for an administrator |
| `GET /v1/budget/accounts` | administrator | Every account plus `ceiling_usd`, `allocated_usd`, `unallocated_usd` |
| `PUT /v1/budget/accounts/{account_id}` | administrator | Body: exactly one of `{"allocated_usd": 2.5}` (set total) or `{"add_usd": 1}` (top up) |

`POST /v1/chat` refuses with `ok: false` and `error.code` of `NO_ACCOUNT_BUDGET` or
`ACCOUNT_BUDGET_EXHAUSTED`, and returns the caller's updated `account_budget` on success.

---

## 2. NEAR Integration

### The registry contract

The hardware registry is a NEAR contract written in Rust (`near-sdk` 5.30),
living in `contracts/hardware_registry`:

```bash
# build (toolchain local to the repo, no global install)
powershell -ExecutionPolicy Bypass -File contracts\build.ps1

# deploy (creates the sub account of the station if needed, then initializes)
cd apps\api
.venv\Scripts\python.exe scripts\deploy_registry.py
```

- The account is a **sub account of the station** (`registry.<station>`): only
  the parent can create it, and the station is the one that publishes.
- The station gets an access key on that account with `FunctionCall` permission
  limited to the registry methods; the contract keeps its own full access key.
- The contract code costs storage (1e-5 NEAR per byte): a deploy that cannot
  pay for it is reverted **as a whole**, and the account disappears with it.
- A transaction with no `FunctionCall` action carries no gas, so the `init`
  call that the deploy triggers never runs: the contract stays without state
  and every view traps. The deploy script calls `new` explicitly, with gas,
  right after the deployment.

The declaration both sides sign:

```json
{
  "kind": "neardesk.hardware.declaration.v1",
  "board_id": "JetsonNano0F9C50D4",
  "owner": "<operator account id>",
  "station": "<station account id>",
  "hardware_type": "NVIDIA Jetson Nano Developer Kit (4GB)",
  "endpoint": "http://192.168.55.1:8000",
  "network": "testnet",
  "issued_at": 1794500000,
  "operator_nonce": "<32 bytes, hex>",
  "operator_recipient": "registry.neardesk-op-7708.testnet"
}
```

The contract checks the station's plain Ed25519 signature over those bytes and
the operator's NEP-413 signature over the same bytes (`sha256` of the NEP-413
payload), and it takes the station from `predecessor_account_id`: a
declaration that names another station is rejected on chain.

### `POST /v1/near/derive`
Derives foreign blockchain addresses using NEAR Chain Signatures.
- **Request:**
```json
{
  "chain": "ethereum",
  "derivation_path": "1"
}
```
- **Response:**
```json
{
  "chain": "ethereum",
  "chain_family": "evm",
  "near_account": "neardesk-operator.testnet",
  "derivation_path": "ethereum,1",
  "derived_address": "0x4a9d...38bc",
  "mpc_contract": "v1.signer-prod.testnet",
  "supported_assets": ["ETH", "USDC", "USDT"]
}
```

### `POST /v1/near/intents/quote`
Live swap quote from the **1Click solver network**
(`https://1click.chaindefuser.com/v0`). There is no simulated price: when the
solver network cannot answer, the endpoint answers `502` with the reason.

- **Request:**
```json
{
  "asset_in": "SOL",
  "asset_out": "NEAR",
  "amount_in": "2.0",
  "slippage_bps": 50
}
```

`asset_in` / `asset_out` accept a symbol (`NEAR`, `USDC`, `ETH`, `BTC`, `SOL`),
a symbol with a chain (`USDC@sol`), or a raw asset id from the live catalog
(`nep141:wrap.near`). `NEAR` resolves to the native `wNEAR` token and
`USDC_NEAR` / `USDT_NEAR` are kept as aliases.

- **Response:**
```json
{
  "ok": true,
  "source": "near_intents_1click",
  "asset_in": "SOL", "asset_out": "wNEAR",
  "asset_in_id": "nep141:sol.omft.near", "asset_out_id": "nep141:wrap.near",
  "chain_in": "sol", "chain_out": "near",
  "amount_in": "2.0", "amount_in_base": "2000000000",
  "amount_out": "47.671656...", "amount_out_base": "47671656...",
  "amount_out_usd": "163.28...", "amount_in_usd": "163.26...",
  "min_amount_out": "47.432...", "min_amount_out_base": "47432802...",
  "slippage_bps": 50, "expiration": 589, "deadline": "2026-11-12T23:42:45Z",
  "time_estimate": 10, "withdraw_fee": "0", "refund_fee": "0",
  "quote_id": "8ce4add9-1354-4933-aee2-94cba72ba2be",
  "quote_signature": "ed25519:5mby...", "quote_timestamp": "2026-11-12T23:32:45Z",
  "recipient": "operator.testnet", "refund_to": "operator.testnet"
}
```

**Recipients.** 1Click delivers to an address *of the destination chain* and
refunds always go back to NEAR:
- `recipient`: the address of the destination chain. For a NEAR destination it
  must be an **implicit account (64 hex characters)**; named accounts are
  rejected by the solver API. For other chains it is an address of that chain
  (`0x…` for EVM, base58 for Solana, a Bitcoin address, …).
- `refundTo`: the NEAR account (named or implicit) that gets the refund.

The desk keeps one recipient per family: `NEAR_INTENTS_RECIPIENT` (implicit NEAR
account) and `NEAR_INTENTS_RECIPIENT_EVM|SOL|BTC|TRON|STELLAR|APTOS|SUI|MIDEN|HYPERCORE`.
A destination chain without a configured recipient fails with an explicit
message instead of quoting with a wrong address.

### `POST /v1/near/intents/prepare`
Builds a swap intent on top of a **live quote** and puts it behind the operator
approval gate. The desk quotes and gates the intent; it does not sign the
Intents deposit transaction, so nothing is broadcast.
- **Request:** same as the quote, plus an optional `recipient`.
- **Response:**
```json
{
  "requires_approval": true,
  "approval_id": "160258c7-2029-49b7-a174-558d61c760a9",
  "status": "pending_operator_approval",
  "intent": {
    "status": "pending_approval",
    "action": "near_intent_swap",
    "asset_in": "wNEAR", "asset_out": "USDC",
    "amount_in": "2", "expected_out": "6.812047",
    "min_amount_out": "6.777986",
    "recipient": "operator.testnet",
    "quote_id": "5a4bfb9e-...", "execution": "quote_only",
    "description": "Execute NEAR Intent cross-chain swap: 2 wNEAR -> 6.812047 USDC to operator.testnet"
  }
}
```
Resolving that approval records `execution_result.status = "not_executed"`: the
quote was approved, but no swap was broadcast.

### `GET /v1/near/attestation`
Fetches cryptographic TEE hardware attestation proof from NEAR AI Cloud.

---

## 3. Agent & Chat

### `POST /v1/chat`
Sends messages to Nova (the board agent). Automatically executes tool dispatches or raises Approval Gates when high-risk actions are proposed.

---

## 4. Human-in-the-Loop Guardrails

### `GET /v1/approvals`
Lists all actions waiting for operator sign-off.

### `POST /v1/approvals/{id}/resolve`
Approves or rejects a queued action:
```json
{
  "approved": true,
  "resolved_by": "operator"
}
```
