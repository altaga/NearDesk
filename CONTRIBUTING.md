# Contributing to NearDesk

NearDesk is a remote agent desk for outbound-only edge boards. Contributions should preserve the product invariants in `AGENTS.md` and the honesty rule: **no mocks in product paths**.

## Before you open a PR

1. Read `AGENTS.md` (layout + non-negotiables) and `SECURITY.md`.
2. Prefer small, reviewable PRs: one concern per change (auth, budget, relay, board API, docs).
3. Run what you touched:
   - API: `npm run test:api:security` (or `npm run test:api`)
   - Cloud: `npm run typecheck:cloud`
   - Web: `npm run build:web`
4. Never commit secrets (`secrets.env`, `.dev.vars`, tokens, private keys).

## Architecture rules that block merge

- AI credits and the NEAR AI key live only in the Cloudflare Worker / D1 — never on a board.
- Sessions fail closed (`DESK_AUTH_SECRET` ≥ 16, no defaults). Desk browser auth is `__Host-nd_session` (HttpOnly); no `localStorage` tokens.
- After pairing, boards dial **out** to the relay. Do not add a day-to-day browser→board path.
- Approval Gate: risky actions wait for the operator; resolve is idempotent.
- `/judging` stays read-only on demo boards only.

## Local layout

| Path | Role |
|---|---|
| `apps/web` | Next.js desk (Vercel) |
| `apps/cloud` | Worker + D1 + Durable Object relay |
| `apps/api` | Board FastAPI |
| `apps/board-agent` | Outbound WebSocket agent |
| `apps/board-emu` | Docker fake boards |
| `contracts/` | Registry (wasm) |

Wrangler and Vercel tokens stay in `secrets.env` (gitignored). Use `npx wrangler` from `apps/cloud`, never a global install. **Vercel desk deploys are altaga / `victor-altamiranos-projects` only — never `opendome`.**

## Security reports

Do not file public issues with exploit detail. Use GitHub Security Advisories or contact the maintainer — see `SECURITY.md`.
