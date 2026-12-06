# Desk upgrade: Next.js 14 to 15 (2026-12-05)

## Why

Next.js 14 is [no longer supported](https://nextjs.org/support-policy), and the desk had open security
advisories against it, some of them critical. Next.js 15 receives security releases until
**2027-01-31**.

## Versions

### Desk (`apps/web`)

| Package | Before | After |
|---|---|---|
| `next` | 14.2.35 | **15.5.29** |
| `react`, `react-dom` | ^18.3.1 | **^19.3.1** |
| `@types/react` | ^18.3.3 | ^19.3.3 |
| `@types/react-dom` | ^18.3.0 | ^19.3.0 |
| `postcss` | ^8.4.47 | ^8.5.33 (also forced on the copy inside `next`) |
| `nanoid` under `@meteorwallet/sdk` | vulnerable range | 5.1.16 (override) |
| `lucide-react` | ^0.453.0 | ^0.577.0 |
| `tailwind-merge` | ^2.5.4 | ^2.6.2 |

### Cloud (`apps/cloud`)

| Package | Before | After |
|---|---|---|
| `wrangler` | 4.151.0 | 4.166.0 |
| `@cloudflare/workers-types` | 5.20261014.1 | 5.20261119.1 |
| `typescript` | 5.7.2 | 5.9.3 |
| `ws` | transitive | 8.23.0 (override) |

### Registry contract and CI

- `near-sdk` 5.30.1 to 5.30.2 with `default-features = false`, which drops the unmaintained `wee_alloc`
  allocator. The deployed contract does not change until it is redeployed.
- `actions/checkout`, `actions/setup-node` and `actions/setup-python` moved to v7.

## Code changes Next.js 15 required

- Dynamic route params are now a `Promise`. These handlers await them:
  - `src/app/v1/[...rest]/route.ts` (every board call through the relay)
  - `src/app/v1/cloud/[...path]/route.ts` (pairing and fleet)
  - `src/app/v1/budget/accounts/[id]/route.ts` (AI credit allocation)
- `tsconfig.json` sets `"target": "ES2017"`.
- `next-env.d.ts` references the generated route types.

## Dependabot

- React packages are grouped.
- Major version bumps are no longer proposed for web and cloud: a major is a migration, done by hand.
- Python requirements hold minimums, so a minimum is raised only when needed.

## Security advisories

Of the 19 alerts open before the upgrade, 16 closed: `next` (9), `postcss` (3), `nanoid` (3) and
`wee_alloc` (1).

Three stay open, all through `@meteorwallet/sdk`:

| Package | Severity | Why it stays |
|---|---|---|
| `elliptic` | low | No patched release exists. |
| `decode-uri-component` | high, medium | The fix is ESM-only and `query-string` 7 loads it with `require`; forcing it breaks the SDK. |

The wallet SDK also carries its own nested React 18 under `@meteorwallet/utils`. The desk loads only
`MeteorWallet` from the SDK.

## Verify

```bash
cd apps/web && npm ci && npx tsc --noEmit && npm run build && npm run test:nep413
cd apps/cloud && npm ci && npm run typecheck && npm audit
```

If a local build fails with `Can't resolve './icons/fingerprint.js'`, the `.next` cache predates the
`lucide-react` bump: delete `apps/web/.next` and build again.

## Next step

Move to Next.js 16 before 2027-01-31: see [UPGRADE-NEXT-16.md](UPGRADE-NEXT-16.md).
