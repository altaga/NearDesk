# NearDesk — ETHGlobal Continuity story

**Live desk:** https://neardesk.vercel.app  
**Read-only evaluator door:** https://neardesk.vercel.app/judging  
**License:** Apache-2.0

## One-liner

A remote agent desk for outbound-only edge boards: pair once, reach the agent from anywhere through a cloud relay, keep every risky action behind a human Approval Gate. NEAR is the multichain engine underneath.

## The problem

Edge AI hardware (Jetson and similar) usually forces a bad tradeoff: open inbound ports / VPN, or stay unreachable. Operators also cannot safely let an agent run shell and spend without a real human gate. Marketing often sells “P2P zero-cloud” while the real path still needs a durable link.

## What we ship

- **Outbound-only boards.** After a one-time local pair, the board dials the cloud relay. No public IP required for day-to-day desk use.
- **Path:** browser → Vercel `/v1/*` → Cloudflare Worker → Durable Object → board outbound WebSocket → board API.
- **Nova on the board.** Chat, files, jobs, telemetry—tools execute on the device; AI completions and credit live in the cloud.
- **Approval Gate.** Commands, existing-file diffs, and spends wait for equal-friction human approve/reject with evidence shown.
- **Fleet honesty.** RELAY UP / RELAY DOWN and short agent DID on each paired board.
- **NEAR as multichain engine.** Wallet sessions, hardware registry, Chain Signatures, Intents, DID—ownership and cross-chain action—not the product headline.

## Continuity disclosure

NearDesk existed before this event (desk, relay, pairing, approvals, chain tools). Continuity work in this window reframes and hardens the remote-agent product: IA/nav break (`near` → `chain`), relay-first UX, RFC 10017 `__Host-nd_session` HttpOnly cookies (no token in localStorage), CSRF companion headers on BFF mutators, cookie-only relay proxies, security patches (Next.js advisories, CORS allowlists, ownership oracle closed, judge tool surface shrunk), and accessibility baselines. See `docs/CONTINUITY.md` and git history for before vs during.

## Architecture (judge skim)

```
Operator browser ──► Desk (Vercel)
                       │
                       ▼
                 NearDesk Cloud (Worker + D1 + Durable Object)
                       ▲
                       │ outbound WebSocket
                 Board agent (FastAPI + tools + Approval Gate)
```

## Evidence

- Hosted console and `/judging` read-only path (when `JUDGING_ENABLED`)
- Real jobs/telemetry (no faked desk metrics)
- TEE attestation verified for confidential tiers; others report `confidential: false`
- On-chain registry + board key identity when registered

## Gaps (honest)

- Same-origin desk traffic uses HttpOnly `__Host-nd_session`. A short-lived in-memory Bearer exists only after `POST /v1/auth/wallet/session` for rare cross-origin local board setup; verify no longer returns a token in JSON.
- Production Vercel may lag local Continuity commits until redeployed—judge the git window + live demo after deploy.
- Do not treat optional LAN WebRTC as the product path—it is an accel only.

## Built with

Cloudflare Workers / D1 / Durable Objects · Next.js · FastAPI · NVIDIA Jetson · NEAR (auth, registry, Chain Signatures, Intents, DID)
