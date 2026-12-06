# NearDesk — AI handoff (Continuity window)

Snapshot for another agent. Read `AGENTS.md` first — it is the binding contract.
Prefer this file + `docs/CONTINUITY.md` + the main `README.md` over any older NEAR-first pitch.

## Product thesis

NearDesk is a **remote agent desk** for outbound-only edge boards (browser → cloud relay → board agent, Approval Gate, real jobs). **NEAR is the multichain engine** under that desk (wallet auth, registry, Chain Signatures, Intents, DID)—required where those paths exist; do not UI-lead as if NEAR itself were the product. Optional LAN WebRTC is an accel, never “zero cloud.”

## Layout

| Path | What |
|---|---|
| `apps/web` | Next.js desk (Vercel). Wallet routes, BFF cookie session, proxies to cloud + relay catch-all. |
| `apps/api` | FastAPI on Jetson / emulator. Tools, approvals, files, chain, `cloudlink/`. |
| `apps/cloud` | Cloudflare Worker + D1 + Durable Object. AI key, credit ledger, pairing, relay. |
| `apps/board-agent` | Outbound WebSocket agent on the board. |
| `apps/board-emu` | Docker fake boards. |

## Auth (RFC 10017)

- Durable session: HttpOnly `__Host-nd_session` (`Secure; SameSite=Strict; Path=/`).
- localStorage: UI metadata only (account, role label)—never the signed token.
- BFF proxies / registry: **cookie only** (`sessionTokenFromCookie`) — ignore client `Authorization`.
- Mutating BFF routes require `X-NearDesk-Requested-With: desk`.
- Verify does **not** return a body token; rare local board setup uses `POST /v1/auth/wallet/session` (mints a short-lived setup Bearer; never echoes the HttpOnly cookie).
- Session PUT must stay on the same account when a cookie already exists.
- Boot login/dashboard from cookie gate (`checkSession`), not localStorage alone.

## Continuity vs pre-existing

Pre-existing: pairing, outbound relay, Nova, Approval Gate, cloud ledger, chain tools.
This window: remote-agent reframe, `near` → `chain` IA, cookie session hardenings, CORS/Next patches, Continuity docs, Jetson cutover away from Nebius/Kiro desks.

## Ops notes

- Branch may be ahead of a deleted GitHub `origin` — recreate remote only when the operator asks.
- Never print `secrets.env` / `.dev.vars`.
- Wrangler: `npx wrangler` from `apps/cloud` only.
- Jetson USB: `192.168.55.1`, user `altaga`; NearDesk API under `~/neardesk`.

## Live

- Desk: https://neardesk.vercel.app (redeploy after Continuity commits to match local)
- Judging door: `/judging` when `JUDGING_ENABLED=1`
