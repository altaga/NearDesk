# Desk upgrade: Next.js 15 to 16 (2026-12-05)

## Why

Next.js 16 is the [Active LTS](https://nextjs.org/support-policy) line. Next.js 15 only receives security
releases until 2027-01-31. Previous step: [UPGRADE-NEXT-15.md](UPGRADE-NEXT-15.md).

## Version

`next` 15.5.29 to **16.4.6**, pinned. 16.5.0 had been published three days earlier, so it was not taken.
React stays on 19.3.1. Requires Node.js 20.9 or later.

## What changed

| File | Change | Reason |
|---|---|---|
| `apps/web/package.json` | removed the `lint` script | `next lint` no longer exists, and the desk had no ESLint setup |
| `apps/web/tsconfig.json` | `jsx: react-jsx`, include `.next/dev/types` | required by Next.js 16 |
| `apps/web/next-env.d.ts` | imports the generated route types | written by Next.js 16 |
| `apps/web/next.config.mjs` | `agentRules: false` | `next dev` otherwise writes its own `AGENTS.md`; the repo has one |

Builds use **Turbopack**, the new default. The desk has no custom webpack config, middleware or
`next/image` options, and its route params were already awaited, so no application code changed.

## Verified locally

- `npm run build`, `tsc --noEmit`, NEP-413 vectors match, `npm ls` clean.
- `next dev` and the production build answer 200 on `/`, `/login` and `/dashboard`.
- Against a local Worker: budget allocation (`[id]`), cloud proxy (`[...path]`), the board catch-all
  (`[...rest]`), session lookup, and a 403 for a non-administrator.
- In a browser: `/judging` opens the dashboard; "Connect Meteor Wallet" gets a challenge, loads the wallet
  SDK and asks for its popup (the test browser blocks popups).

Not verified locally: signing in with a wallet to the end, and board calls with a board paired.

## Security advisories

`npm audit` for the web is unchanged: the open items come from `@meteorwallet/sdk` (see the previous
document).
