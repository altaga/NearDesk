# Desk end-to-end checks (Playwright, Python)

Drives the real desk in Chromium against the real cloud (Cloudflare Worker + D1 + relay), the Docker
Jetson emulator and the real AI gateway. Only the wallet sign-in is injected (a session signed with the
desk secret for a throw-away test account): a headless browser has no Meteor wallet. The one other
test-side shortcut is `stub_chain_registry`: the desk unlocks when the *on-chain* registry lists a board,
which needs a wallet signature, so that single GET is answered in the browser. Anchoring on chain is not
covered here.

```
# terminal 1: the emulator
cd apps/board-emu && docker compose up -d --build
# terminal 2: the web app, production build, pointed at the real cloud
cd apps/web && npx next build && DESK_CLOUD_URL=<worker url> DESK_AUTH_SECRET=<secret> npx next start -p 3100
# terminal 3
cd apps/web/e2e && python run_all.py
```

Uses the Chromium already installed for Playwright (nothing is downloaded). Screenshots go to `e2e/shots/` (ignored).
Each run makes a few tiny real AI calls (well under a cent) and leaves the emulator unpaired.
