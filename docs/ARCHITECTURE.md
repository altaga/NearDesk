<p align="left">
  <img src="../logos/logo-symbol-color-dark.png" alt="NearDesk Logo" width="64" />
</p>

# NearDesk System Architecture

NearDesk is a modular monorepo for a **remote agent desk**: browser desk → cloud relay → outbound-only board agent. NEAR is the multichain engine underneath (auth, registry, MPC, Intents, DID)—not the product headline. Binding invariants live in `AGENTS.md`.

---

## 1. High-Level Topology

```
Operator browser (Next.js on Vercel)
   │  same-origin /v1/*  + HttpOnly __Host-nd_session
   ▼
Desk BFF (apps/web route handlers)
   │  cookie → Bearer to cloud
   ▼
NearDesk Cloud (Cloudflare Worker + D1 + Durable Object)
   │  AI gateway + credit ledger + pairing + relay
   ▲
   │ outbound WebSocket (/v1/agent/connect)
Board agent (apps/board-agent) ──► Board API (apps/api on Jetson / emu)
   │ Approval Gate, tools, files, jobs, telemetry
   └─ NEAR engine on board: registry key, Chain Signatures, Intents (when used)
```

Day-to-day desk traffic never dials the board address. Setup/pairing is the only local step. Optional LAN WebRTC is an accel only.

---

## 2. Component Breakdown

### A. Desk (`apps/web`)
- Next.js 16 (React 19) operator UI: chat, machine, board, library, chain, fleet.
- Wallet sign-in (`/v1/auth/wallet/*`), BFF session cookie, CSRF companion header on mutators.
- Proxies: `/v1/budget*`, `/v1/cloud/*`, catch-all `/v1/*` → Worker relay.
- No board URL in Vercel env for day-to-day work.

### B. Cloud (`apps/cloud`)
- Only holder of the NEAR AI key and the micro-USD credit ledger (D1).
- Pairing, devices, Durable Object relay, TEE attestation checks.
- Boards send a tier (`light` / `smart` / `heavy`); Worker picks model and charges.

### C. Board API (`apps/api`)
- FastAPI on the device: tools, approvals, files, jobs, chat sessions, `cloudlink/`.
- Board holds its own Ed25519 key / DID; no AI key and no credit ledger on device.
- Risky actions wait in the Approval Gate until the operator authorizes them.

### D. Board agent & emulator (`apps/board-agent`, `apps/board-emu`)
- **board-agent:** outbound WebSocket client to the cloud relay.
- **board-emu:** Docker fake boards for local pairing / e2e without Jetson hardware.

### E. Contracts (`contracts/`)
- `registry_core` + `hardware_registry`: board key ↔ owner link on NEAR. Readers verify from chain; never trust the contract list alone for named owners.

---

## 3. Continuity note

Older diagrams that showed browser HTTP directly to port 8000, or AI budget ledgers on the board API, are obsolete. Prefer this file, `AGENTS.md`, and `docs/CONTINUITY.md`.
