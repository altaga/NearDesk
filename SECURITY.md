# Security

NearDesk is a remote agent desk: browser → Vercel BFF → Cloudflare relay → outbound-only board. Report vulnerabilities privately; do not open a public issue with exploit details.

## Report

Email the maintainer via the GitHub account that owns [altaga/NearDesk](https://github.com/altaga/NearDesk), or use GitHub Security Advisories on that repo.

## Non-negotiables (product)

- Operator sessions are HMAC-signed with `DESK_AUTH_SECRET` (≥ 16 chars, never a default). Missing or weak secrets fail closed.
- Desk browser auth is the HttpOnly `__Host-nd_session` cookie (RFC 10017). Mutating BFF routes require `X-NearDesk-Requested-With: desk`.
- Boards hold no AI key and no credit ledger. AI spend is reserved/settled in Cloudflare D1.
- After pairing, boards only dial out to the cloud relay. Setup endpoints refuse relay traffic.
- Risky actions wait in the Approval Gate. Resolve is idempotent (one approval → one execution).
- Sign-in is strict NEP-413 + an on-chain FullAccess key. No raw-signature fallback.

## Scope notes

- Optional LAN WebRTC is an acceleration path, not a bypass of the Approval Gate.
- Desk administration comes only from the Worker's `DESK_ADMINS` list, and a board accepts only its own owner's session.
- `/judging` is a read-only evaluator door on demo boards only; it must never gain write paths.
- Production desk network is NEAR **mainnet** (`NEAR_NETWORK` / `NEXT_PUBLIC_NEAR_NETWORK`).

See `AGENTS.md` for the full agent contract.
