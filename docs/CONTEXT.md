# NearDesk — Shareable Project Context

> **One line:** NearDesk is a sovereign, wallet-native operator desk for edge AI hardware (NVIDIA Jetson boards). One NEAR account owns the board, signs in with a wallet, pays for AI through a NEAR AI Cloud gateway, signs multi-chain transactions through Chain Signatures, and leaves a verifiable on-chain trail of everything the agent does.

Live console: https://neardesk.vercel.app

---

## 1. What it is

NearDesk is a control surface plus an agent runtime for physical AI hardware. An operator pairs a board (Jetson Orin / Nano, or the Docker emulator) to their NEAR account, then talks to an agent ("Nova") that can run shell commands, read and write files, query hardware telemetry, sign transactions on other chains, and swap assets cross-chain. All of this sits behind human approval gates and on-chain key fencing.

The idea is **User-Owned AI on User-Owned Hardware, with a NEAR account as the identity, wallet, billing account and audit anchor.**

## 2. How it is built

| Part | Stack | Role |
|---|---|---|
| `apps/web` | Next.js 16, React 19, Tailwind, deployed on Vercel | Operator console: chat stream, telemetry, fleet, approvals, NEAR hub. Hosts wallet sign-in routes (`/v1/auth/wallet/*`) and thin proxies to the cloud. |
| `apps/api` | FastAPI (Python 3.11) | The board API, running on the Jetson or emulator: tools, approvals, files, memory, chain signatures, intents, on-chain audit. Optional LAN WebRTC is an accel only. |
| `apps/cloud` | Cloudflare Worker + D1 + Durable Objects | The only holder of the NEAR AI key and the AI-credit ledger. Also pairing, device registry and the remote relay. |
| `apps/board-agent` | Python daemon | Runs on the board, dials **outbound** to the cloud relay. The board never exposes an inbound port. |
| `apps/board-emu` | Docker | Fake Jetson (Tegra/sysfs, 2GB memory ceiling) for development and demos. |
| `contracts/hardware_registry` | Rust, near-sdk | On-chain registry of paired hardware. |

## 3. How it works

**Sign-in.** The operator signs in with a NEAR wallet using strict **NEP-413** message signing, and the signing key must be a **FullAccess key on-chain**. No raw-signature fallback exists. The result is a signed session (`DESK_AUTH_SECRET`) that the Vercel app, the Worker and the board each verify independently. Sessions fail closed.

**Pairing and remote access.** The board shows a short one-time code during local setup. The signed-in operator claims it and the board is bound to their NEAR account. The board receives a device token once, stores only its hash server-side, and from then on keeps an outbound WebSocket to a **Durable Object relay** on Cloudflare. The console reaches the board from anywhere through that relay, with no port forwarding, VPN or public IP. The operator's signed session travels through to the board, which verifies it itself, so the cloud is never trusted with the board's authorization decisions.

**AI through the cloud gateway.** A board holds no AI key and no ledger. It sends a *tier* (`light`, `smart` or `heavy`) plus the operator's signed session to `POST /v1/gateway/chat`. The Worker picks the model, charges the account and the desk ceiling, calls **NEAR AI Cloud** (TEE-backed, OpenAI-compatible) and returns the completion.

| Tier | Model (Worker env; change there, not here) |
|---|---|
| light | Qwen/Qwen3.8-27B |
| smart | deepseek-ai/DeepSeek-V4.1-Flash-1017 |
| heavy | z-ai/glm-5.3-flash |

**Money model.** All money is integer micro-USD in D1 (`account_credits`, `desk_totals`, `usage_ledger`, `credit_events`). Every spend rule is one conditional SQL statement (reserve, then settle or release), so concurrent calls cannot overspend. New accounts start with zero credit. Only a desk administrator (Worker secret `DESK_ADMINS`) allocates credit, and an administrator is bounded by the desk ceiling (currently $10), not by an allocation. Unknown models are priced at the most expensive tier, never as free.

**Hybrid routing.** A router decides between deterministic local handling, a local edge model, and the cloud tiers, so private or simple work never has to leave the device.

## 4. Feature list

### Edge and hardware
- Live Jetson telemetry: Tegra stats, thermals, GPU, memory, via sysfs/tegrastats.
- Board emulator in Docker with onboarding endpoints and a memory ceiling that mimics a Nano.
- Local shell, file and hardware tools, executed on the device.
- Terminal and tools through the desk Approval Gate (relay path). Optional LAN WebRTC never runs shell/chat.
- Persistent agent memory manager.
- Fleet pane: list, pair and manage multiple boards per account.
- Onboarding wizard and boot screen for first-time board setup.

### NEAR identity and wallet
- Wallet login via NEP-413 with on-chain FullAccess key verification.
- Agent identity and DID, plus a NEAR agent registry profile with hardware capability declarations.
- Account budget card showing each account's AI credit, spend and allocation.

### NEAR Chain Signatures (MPC)
- One NEAR account derives and controls addresses on Bitcoin, Ethereum, Solana and Base through `v1.signer`, with no bridges and no exposed private keys.

### NEAR Intents
- 1Click cross-chain swaps through the Defuse solver network. The agent sources quotes and initiates swaps, gated by approval.

### Security and guardrails
- Human-in-the-loop approval gates: shell commands, file edits, signatures and swaps stay pending until the operator approves in the UI.
- Scoped FunctionCall key fencing: the agent holds a limited access key (restricted contracts such as `v1.signer` and `intents.near`, capped gas allowance), so a prompt-injected agent cannot move master-account funds or delete contracts.
- On-chain audit trail: approved actions are hashed (SHA-256) and anchored in NEAR blocks with explorer links.
- Fail-closed sessions, rate limiting at the Worker, and secrets never printed or stored on boards.

### Agent economy
- Other agents pay the node micro-fees in NEAR for private edge compute and attestation proofs.

### Confidential AI
- Cloud reasoning runs on NEAR AI Cloud inside Intel TDX and NVIDIA Confidential Computing enclaves, with attestation reports verifiable through the API.

## 5. What we are building right now

These are the active workstreams in the repo today:

1. **NearDesk Cloud on Cloudflare (`apps/cloud`).** Worker, D1 database `neardesk`, and the full gateway: `POST /v1/gateway/chat`, `/v1/budget*` routes for balances and owner allocation (`PUT /v1/budget/accounts/:id`), per-tier pricing and worst-case reservation, and rate limiting. This is the move from a device-side JSON budget file to a cloud-held, concurrency-safe ledger.
2. **Pairing and Durable Object relay.** One-time pair codes, hashed device tokens, a `devices` table, and a WebSocket relay protocol (request, response and chunk streaming frames, heartbeats, cancellation) so any paired board is reachable from anywhere through outbound-only connections. The board side lives in `apps/api/app/cloudlink` and `apps/board-agent`.
3. **On-chain hardware registry (`contracts/hardware_registry`).** A Rust NEAR contract where a registration is accepted only when both the **station** (Ed25519 signature over canonical declaration bytes, sent from its own account) and the **operator** (NEP-413 signature) sign the same declaration. The board proposes and publishes it (`registry_chain.py`), the web app reads it back (`/v1/registry`), and anyone can verify it.
4. **Wallet-native auth hardening.** Strict NEP-413 flow, shared session format across Vercel, Worker and board, with interop checks and auth tests.
5. **Console polish.** Fleet views, board identity and dashboard, account budget card, boot screen and the new logo system.

## 6. Why it matters for NEAR

- **A real use of NEAR AI Cloud.** All inference goes through the verifiable TEE endpoints, metered per account by a gateway built for it. It shows how an application layers per-user billing and credit allocation on top of NEAR AI Cloud, which has per-key spend limits but no app-level database.
- **A concrete agentic stack on NEAR.** Chain Signatures for multi-chain control, Intents for settlement, FunctionCall keys for bounded agent authority, DID and registry for identity, and an on-chain audit trail, all working in one product rather than as separate demos.
- **Hardware as a first-class on-chain object.** The hardware registry ties a physical board to a NEAR account with signatures from both sides, a primitive for DePIN-style and agent-owned hardware.
- **One account does everything.** Login, billing, ownership, signing and audit are all the same NEAR account, which is the Chain Abstraction story end to end.
- **Privacy by construction.** Sensitive work stays on the device. Cloud reasoning runs in attested enclaves. The device holds no AI key.
- **Safe agents.** Approval gates plus on-chain key fencing give a practical answer to prompt injection and rogue agents.

Hackathon tracks addressed: **Privacy and Private AI**, **AI Security and Defense**, **Agent Economy and Unstoppable DeFi**.

## 7. Design invariants (for any AI or engineer extending this)

- AI tokens and credits are handled by the cloud, never by a device. Do not add `NEARAI_API_KEY` or a budget file to `apps/api`.
- New accounts have no AI credit. Only a desk administrator allocates it; owning a board grants nothing desk-wide.
- A board accepts sessions only from the account it is paired to.
- Money is integer micro-USD; every spend rule is one conditional SQL statement.
- `DESK_AUTH_SECRET` must be a real secret (at least 16 chars, not a default) on Vercel, the Worker and the board.
- Sign-in is strict NEP-413 plus an on-chain FullAccess key. No raw-signature fallback.
- Anything a board cannot provide (key custody, ledger, rate limits, relay) goes to Cloudflare, not to the device.
- Never print secret values. `secrets.env` and `apps/cloud/.dev.vars` are gitignored.
- Wrangler is run locally from `apps/cloud` with `npx wrangler`, never installed globally.
- Schema changes are new numbered files in `apps/cloud/migrations/`.

## 8. Quick facts

- Frontend: Vercel (`neardesk.vercel.app`). Cloud: Cloudflare Worker `neardesk-cloud` with D1 `neardesk` and a `RELAY` Durable Object. Backend on the board: FastAPI on port 8000.
- Network: NEAR **mainnet** in production (`NEAR_NETWORK` / `NEXT_PUBLIC_NEAR_NETWORK`). Testnet remains available for local/emulator work.
- Design language: Swiss-style dark UI, NEAR emerald accent `#00EC97`.
- More detail: `README.md`, `docs/ARCHITECTURE.md`, `docs/API.md`, `AGENTS.md`, `SECURITY.md`.
