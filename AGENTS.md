# NearDesk — agent contract

Short rules for any AI agent working in this repo. Keep them current when the architecture changes.

## Layout

| Path | What |
|---|---|
| `apps/web` | Next.js desk UI, deployed on Vercel (`neardesk.vercel.app`). Holds the wallet sign-in routes under `/v1/auth/wallet/*`, thin proxies to the cloud (`/v1/budget*`, `/v1/cloud/*`), and the catch-all `/v1/*` that carries every board call through the cloud relay. |
| `apps/api` | FastAPI board API (Jetson / emulator). Tools, approvals, files, chain signatures, and `app/cloudlink/` (pairing + outbound relay link). |
| `apps/cloud` | Cloudflare Worker + D1 + Durable Object relay: the **only** holder of the NEAR AI key, the AI-credit ledger, and the board registry (pairing, devices, relay). |
| `apps/board-emu` | Docker fake boards. |
| `apps/board-agent` | Outbound WebSocket agent on the board. |

## Invariants — do not break these

- **AI tokens and credits are handled by the cloud, never by a device.** Boards hold no NEAR AI key and keep no ledger. A board sends a *tier* (`light` / `smart` / `heavy`) plus the operator's signed session to `POST /v1/gateway/chat`; the Worker picks the model, charges the account and the desk ceiling, and returns the completion. Do not re-add `NEARAI_API_KEY` or any budget file to `apps/api`.
- **New accounts have no AI credit.** Only the board owner allocates credit (`PUT /v1/budget/accounts/:id`). The owner is bounded by the desk ceiling, not by an allocation.
- **Money is integer micro-USD in D1.** Every spend rule is one conditional SQL statement (reserve → settle/release), so concurrent calls cannot overspend.
- **Sessions fail closed.** `DESK_AUTH_SECRET` must be a real secret (>= 16 chars, not a default) on Vercel, the Worker and the board, or sessions are refused. Sign-in is strict NEP-413 + a FullAccess on-chain key; never add a raw-signature fallback.
- **Setup is the only local part; everything after is online.** A board is paired once, next to it: it shows a code (`POST /v1/setup/cloud/pair`), the signed-in operator claims it (`POST /v1/pair/claim`), and the board receives a device token. From then on the board only dials OUT to the cloud relay (`/v1/agent/connect`); it accepts no inbound connection and the web never uses its address. All desk traffic is `browser -> /v1/* (Vercel) -> /v1/relay/* (Worker) -> Durable Object -> board's own API`. `/v1/setup/cloud*` refuse anything that came through the relay. Do not add a direct browser-to-board path outside setup.
- **The cloud decides who reaches a board:** only the account that claimed it (its owner). The board re-verifies the operator's signed session itself.
- **A board's identity is its own key, tied to its owner on chain.** Each board generates an Ed25519 key on first boot (`apps/api/app/board/keys.py`, stays on the board). Its DID is `did:near:<hex of that key>` (a NEAR implicit account), controlled by the owner's wallet. The link to the owner is the registry contract (`registry-v2.neardesk-op-7708.testnet`, source in `contracts/hardware_registry`, rules in `contracts/registry_core`): a registration needs the board's own signature AND the owner's NEP-413 wallet signature over the same declaration. The gas-paying "station" account is a relayer, not the identity. Anyone can re-verify the link from the chain alone (`near_agent/did_verify.py`, and `verifyChainEntry` in `apps/web/src/lib/server/registry.ts`): readers must NEVER trust the contract's list, because the contract does not check that the key which signed for an owner is the owner's. Only the board's owner may request or publish a registration.
- **The registry contract indexes boards by their KEY (the board account, hex of the key), never by the serial** (the serial is a label anyone can reuse). The rules live in `contracts/registry_core` (no NEAR runtime, 22 tests with real Ed25519: `cargo test` there) and the contract is a thin layer. Build the wasm with `--cfg near` (`contracts/build.ps1` does): without it near-sdk uses pure-Rust fallbacks that are not for on-chain use and panics carry no message. Rust toolchain is repo-local (`.toolchain`), never global. Deploy with `apps/api/scripts/deploy_registry.py` (from the emulator container). A contract cannot read access keys, so for NAMED owners readers must still check the key on chain.
- **NEAR RPC goes through provider fallback** (`apps/web/src/lib/rpc.ts`, `post_rpc` in `onchain.py`): FastNear first, then the others. The public rpc.*.near.org endpoints throttle (HTTP 429) or answer "deprecated"; never hardcode a single provider.
- **TEE claims are verified, never assumed.** `GET /v1/attestation?tier=` (Worker, `apps/cloud/src/attestation`) fetches a report bound to a fresh nonce, checks the TDX `report_data` binding itself, has Phala verify the quote and checks NVIDIA's GPU JWTs against NVIDIA's keys. A tier whose model has no attestation (external provider) is reported `confidential: false`. Test with `node --experimental-strip-types scripts/attest-selftest.mjs` in `apps/cloud`.
- **Each board spends from its own wallet, inside hard limits.** The board key is a NEAR implicit account (the DID's); `near_chain/swap_exec.py` signs an approved NEAR Intents swap deposit with it on mainnet. One approval = one swap (idempotent), only swaps that start on NEAR, capped at `SWAP_MAX_USD` per swap, refused unless the wallet really holds the token and gas. The operator funds the wallet with only what they accept to risk (`GET /v1/near/wallet`). Never add a shared or operator-held signing key to the board.
- **Nothing on the desk is faked.** Jobs are real supervised processes (`apps/api/app/jobs/manager.py`: status, exit code and CPU come from the OS); the browser reports the engine it really has; there are no invented daemons or placeholder pages. Anything that runs a command (agent or operator) waits in the Approval Gate. The agent writes new files freely, but an existing file only changes through an approved diff (`chat/desk_tools.py:propose_or_write`), unless it is a file the agent itself wrote and nobody has touched since. Chat lives in persistent sessions with detached turns (`chat/sessions.py`, `chat/turns.py`); the browser polls progress because every call crosses the relay.
- **What the desk says about the chain is read from the chain.** Foreign-chain addresses come from the MPC signer's `derived_public_key` view for the BOARD's own account (`near_chain/mpc.py`, encodings in `addresses.py`, checked against published vectors): never hash a name into an address, funds sent there would be lost. Audit entries are `anchored` only with a real transaction that carries the payload hash; otherwise they say `not_anchored` and why. The key report lists the real access keys. Agent earnings are the sum of payments the chain confirms (sender, receiver, amount, once per tx). Telemetry values that cannot be read are `null`, never plausible constants. Test with `flow_truth.py` (uses real testnet).
- **Never print secret values.** `secrets.env` is gitignored; `apps/cloud/.dev.vars` too.

## Cloudflare

- **Wrangler is local to the repo, never global.** Run it from `apps/cloud` as `npx wrangler ...` or `npm run ...`. If it is missing, `npm install` there.
- Credentials come from `secrets.env` (`CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` — the same Cloudflare account as MetaDesk and Nebius Desk). Export them for the command only.
- Worker secrets: `NEARAI_API_KEY`, `DESK_AUTH_SECRET` via `npx wrangler secret put <NAME>` (pipe the value on stdin; do not echo it).
- D1 is `neardesk`. Change the schema only with a new numbered file in `apps/cloud/migrations/`, then `npx wrangler d1 migrations apply neardesk --remote`.
- Test the relay end to end with `node scripts/e2e-pairing.mjs` (needs an unpaired emulator on 127.0.0.1:8000; leaves it unpaired).
- Test locally first: `npx wrangler d1 migrations apply neardesk --local`, `npx wrangler dev --local --port 8787`, then `node scripts/e2e-local.mjs` (reads `.dev.vars`, makes a few tiny real NEAR AI calls).
- Anything a board cannot provide (key custody, ledger, rate limits, future relay) goes to Cloudflare, not to the device.

## Vercel

- Deploy from `apps/web` with the project token in `secrets.env` (`VERCEL_TOKEN`). Production env holds `DESK_AUTH_SECRET` and `DESK_CLOUD_URL`. There is no board URL in Vercel: boards are reached only through the cloud relay.
