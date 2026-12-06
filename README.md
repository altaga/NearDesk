<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./logos/logo-titled-color-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="./logos/logo-titled-color-light.png">
    <img src="./logos/logo-titled-color-dark.png" alt="NearDesk" width="420">
  </picture>
</p>

# NearDesk

**A remote agent desk for edge hardware.**

Pair a board once. It dials out to a cloud relay and never opens an inbound port. From any browser you reach the agent on that board—chat, shell, files, jobs—while every risky action waits in a human **Approval Gate**.

**Console:** https://neardesk.vercel.app · **Try it as a judge, no wallet:** https://neardesk.vercel.app/judges

---

## What it is

NearDesk is an operator desk for remote agents that live on physical boards (NVIDIA Jetson Orin / Nano, or the Docker emulator):

- **Chat with Nova**, the board's agent. Tools run on the device: shell, files, jobs, hardware telemetry.
- **Approval Gate.** Commands, existing-file edits, signatures and spends wait for the operator in the UI.
- **Terminal, files and jobs** on the board, through the browser—via the cloud relay after setup.
- **Fleet.** Pair, list and manage several boards. Online means the board's outbound relay link is up.
- **NEAR as the multichain engine.** Wallet sign-in, board↔owner registry, Chain Signatures (BTC/ETH/SOL/…), Intents swaps, DID and audit anchoring run on NEAR. That is the motor under the desk—not the product headline.
- **AI credit per account.** Allocated by a desk administrator; the cloud holds the AI key and the ledger, never the board.

## Try it without a wallet or a board

Two doors, both one click, neither asks for anything:

- **https://neardesk.vercel.app/judges** gives you a full desk on a throwaway sandbox board. Chat with Nova, use the terminal and files, run jobs and approve what the agent proposes. The board is an emulated Jetson that holds no funds and no real keys, the session lasts four hours, and AI runs on a small shared credit. You cannot pair, unpair or reach any other board.
- **https://neardesk.vercel.app/judging** is the read-only door on a demo board: browse telemetry, files, jobs and chat history, and ask Nova questions. It cannot run commands, write files, approve actions, pair boards or move credit, and it lasts two hours.

The sandbox is shared by every visitor and is not reset automatically yet, so another judge's files may be there.

## How to use it

1. **Open the console** and sign in as the operator (wallet-bound session, fail-closed).
2. **Pair your board, once.** During local setup the board shows a short code. Claim it while signed in. The board is bound to your account and receives its device token.
3. **From then on, everything is online.** The board only dials out to the cloud relay. No port forwarding, VPN or public IP. Open the console from any browser and the agent is there when the relay link is up.
4. **Work the desk.** Talk to Nova, open the terminal, review pending approvals, check telemetry, manage the fleet.
5. **Fund AI credit** from the budget card. New accounts start with none.
6. **Fund the board wallet only if you want on-chain spends.** Each board has its own key; put in only what you accept to risk.

## How it works

```mermaid
flowchart LR
    Browser["Browser<br/>NearDesk console"] -->|"/v1/*"| Worker
    subgraph Cloudflare["NearDesk Cloud"]
        Worker["Worker"] --> DO["Durable Object relay"]
        Worker --> D1[("D1: credits, devices")]
        Worker --> Gateway["AI gateway"]
    end
    DO <-->|"outbound WebSocket"| Board["Board<br/>FastAPI + agent"]
    Gateway --> AI["TEE / cloud models"]
    Board --> Identity["Board key + registry"]
```

- **Path after setup:** `browser → Vercel /v1/* → Worker relay → Durable Object → board's outbound socket`. The web never uses the board's address for day-to-day work.
- **The cloud holds the AI key and the ledger, never the board.** The board sends a tier (`light`, `smart`, `heavy`) and the operator session; the Worker picks the model and charges the account.
- **The cloud decides who reaches a board:** only the account that claimed it. The board re-verifies the operator session itself.
- **A board's identity is its own key.** Ed25519 on first boot, never exported. Optional on-chain registry links board ↔ owner.
- **Nothing on the desk is faked.** Jobs are real OS processes; unreadable telemetry is `null`; audit entries are anchored only with a real transaction.
- **NEAR powers identity and multichain action** (sessions, registry, MPC addresses, intents). The desk leads with the remote agent; NEAR is what makes ownership and cross-chain work real.
- **Optional LAN WebRTC** can accelerate some streams on the same network. It is not the product path and does not replace the relay.

## Security model

| Guard | What it does |
|---|---|
| Approval Gate | Commands, existing-file edits, signatures and spends wait for the operator. |
| Fail-closed sessions | Without a real shared secret on web, cloud and board, sessions are refused. |
| Outbound-only boards | No inbound connection and no direct browser-to-board path after setup. |
| Per-board spend limits | One approval is one spend, capped, only if the wallet can fund it. |
| Hard AI ceiling | The desk ceiling bounds all AI spend. |
| Real audit trail | Entries are hashed and anchored when a real tx carries the payload hash. |
| Sandbox isolation | `/judges` sessions are signed with their own secret, the only one the sandbox board holds, so a shell there cannot mint an operator session. The Worker lets them reach only the sandbox board, and the board refuses every other role. |
| Sealed session | The signed session lives in an HttpOnly `__Host-nd_session` cookie, never in `localStorage`, and mutating routes need a CSRF header. |

## Recent changes

- **`/judges` sandbox desk.** A full desk for evaluators on a throwaway board with its own session secret, firewalled host and a capped AI credit. See [`docs/JUDGES-SANDBOX.md`](docs/JUDGES-SANDBOX.md).
- **Quiet when a board is offline.** While a board reboots, the desk backs off its background reads and probes now and then, instead of filling the logs with 5xx. Writes are never held back.
- **Local model fixes on the Jetson.** Greetings no longer make the local model call tools, and a boot-time check keeps the model on the GPU.
- **Next.js 16 and React 19** on the desk, with no open advisories in its dependencies.
- **Session and access hardening.** HttpOnly cookie session, CSRF header, administrators only from `DESK_ADMINS`, boards obeying only their owner, pairing and setup leaks closed, and a read-only judge tool surface.
- **Docs.** The ETHGlobal submission story is in [`docs/ETHGLOBAL.md`](docs/ETHGLOBAL.md).

## Continuity

This repo is an existing product under active extension (ETHGlobal Continuity). Pre-existing work stays disclosed in git history and docs; new work during the event is additive and open source. Pitch focus: **remote agents on outbound-only hardware**, not a chain marketing page.

## Repository

| Path | What |
|---|---|
| `apps/web` | Next.js desk, auth routes and proxies to the cloud. |
| `apps/api` | FastAPI board API: tools, approvals, files, jobs, chat, cloud link. |
| `apps/cloud` | Cloudflare Worker, D1 and Durable Object relay: AI gateway, ledger, pairing, devices. |
| `apps/board-agent` | Outbound agent on the board. |
| `apps/board-emu` | Docker fake boards, and the hardened image behind `/judges`. |
| `contracts/` | On-chain hardware registry (rules + thin contract). |
| `docs` | Architecture, API, Continuity, ETHGlobal story, the judges sandbox, handoff. |
| `AGENTS.md` | Contract for any AI agent working in this repo: layout, invariants, deploy rules. |
| `SECURITY.md` | How to report issues and the non-negotiable security model. |
| `CONTRIBUTING.md` | PR expectations and architecture rules that block merge. |
| `.github/workflows/ci.yml` | API security tests, Worker typecheck, desk production build. |
| `.github/dependabot.yml` | Weekly dependency update PRs for web, cloud, api, contracts. |

### Checks

```bash
npm run test:api:security   # fail-closed auth, judge readonly, workspace paths
npm run typecheck:cloud     # Worker TypeScript
npm run build:web           # desk production build
```

The desk and the board each have their own session tests (`npm run test:sandbox-session`, `test:board-gate` in `apps/web`; `tests/test_sandbox_board.py` in `apps/api`).

See also `CONTRIBUTING.md` and `SECURITY.md`.

## Built with

Cloudflare Workers, D1 and Durable Objects; FastAPI; Next.js 16 on Vercel; Docker for the sandbox board; NVIDIA Jetson; NEAR as the multichain engine (wallet auth, registry, Chain Signatures, Intents, DID).

## License

Apache-2.0. See [LICENSE](LICENSE).
