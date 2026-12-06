<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./logos/logo-titled-color-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="./logos/logo-titled-color-light.png">
    <img src="./logos/logo-titled-color-dark.png" alt="NearDesk" width="420">
  </picture>
</p>

# NearDesk

**A remote agent desk for edge hardware: pair a board once, reach its agent from anywhere, approve every risky action.**

> Humans: this README. AI agents: read [`AGENTS.md`](AGENTS.md).

## 🔗 Fast Links

- **TRY IT AS A JUDGE (no wallet, nothing to type):** https://neardesk.vercel.app/judges
- **READ-ONLY EVALUATOR DOOR:** https://neardesk.vercel.app/judging
- **LIVE CONSOLE:** https://neardesk.vercel.app
- **CODE:** https://github.com/altaga/NearDesk
- **SANDBOX RULES:** [`docs/JUDGES-SANDBOX.md`](docs/JUDGES-SANDBOX.md)
- **WHAT IS NEW vs WHAT EXISTED:** [Continuity disclosure](#continuity-disclosure)
- **FOR MACHINES:** [`AGENTS.md`](AGENTS.md)

Everything above is a hosted page or a document. Nobody needs to build or run anything to evaluate NearDesk.

---

## Project, in short

**Name:** NearDesk. **Tagline:** a remote agent desk for edge boards: pair once, reach it from anywhere, approve every risky action.

Edge AI boards such as the NVIDIA Jetson are easy to buy and awkward to reach. The usual answers are an open inbound port, a VPN, or leaving the board on your desk. Giving an agent a shell and a wallet on top of that makes it worse, because nobody can tell what the agent is about to do before it does it.

NearDesk is an operator desk for agents that live on physical boards. You pair a board once, next to it. From then on the board only dials *out* to a cloud relay and accepts no inbound connection. From any browser you reach **Nova**, the agent on that board: chat, terminal, files, jobs and hardware telemetry. The tools run on the device. Every command, every change to an existing file and every spend waits in an **Approval Gate** until the operator approves it, with the evidence in front of them.

NEAR is the multichain engine under the desk, not the pitch. A wallet signs you in, a registry contract ties each board's own key to its owner, Chain Signatures give the board real BTC, ETH and SOL addresses, NEAR Intents carry approved swaps, and the board's DID is `did:near:<its key>`.

**One objective: let an agent work on hardware you own, from anywhere, without ever acting unseen.**

## Try it without a wallet or a board

Two doors, both one click, neither asks for anything:

- **https://neardesk.vercel.app/judges** gives you a full desk on a throwaway sandbox board. Chat with Nova, use the terminal and files, run jobs and approve what the agent proposes. The board is an emulated Jetson that holds no funds and no real keys, the session lasts four hours, and AI runs on a small shared credit. You cannot pair, unpair or reach any other board.
- **https://neardesk.vercel.app/judging** is the read-only door on a demo board: browse telemetry, files, jobs and chat history, and ask Nova questions. It cannot run commands, write files, approve actions, pair boards or move credit, and it lasts two hours.

The sandbox is shared by every visitor and is not reset automatically yet, so another judge's files may be there. If the shared AI credit runs out, chat stops until an administrator tops it up.

## What the desk does

- **Chat with Nova.** Tools run on the device: shell, files, jobs, hardware telemetry.
- **Approval Gate.** Commands, existing-file edits, signatures and spends wait for the operator, with equal-friction approve and reject.
- **Terminal, files and jobs** on the board, through the browser, via the cloud relay after setup.
- **Fleet.** Pair, list and manage several boards. RELAY UP means the board's outbound link is up, and each board shows its short agent DID.
- **AI credit per account.** An administrator allocates it. The cloud holds the AI key and the ledger, never the board.

### The desk, as a judge sees it

These screenshots come from the live `/judges` desk on the sandbox board, in the order a visit goes. The first one is the point of the product: the agent proposes a command and nothing runs until the operator decides.

![Nova proposes a command and the Approval Gate holds it](docs/screenshots/02-approval-gate.png)

*Chat with Nova. The command `uname -a` waits behind the Approval Gate banner, and the Chain panel on the right shows addresses derived through NEAR Chain Signatures.*

The fleet view shows which boards the operator can reach and whether each one's outbound link is up, with no board address involved.

![Remote agent fleet with one board online through the relay](docs/screenshots/01-fleet.png)

*Fleet: the sandbox board is RELAY UP through the outbound cloud path.*

Telemetry and files come from the board itself, through the same relay.

![Board telemetry: CPU, memory, processes and recent activity](docs/screenshots/04-board-telemetry.png)

*Board: CPU, memory, running processes and the recent activity with its real cost per turn.*

![Files on the board's workspace](docs/screenshots/03-machine-files.png)

*Machine: the board's workspace, with terminal, browser and jobs one tab away.*

The sandbox is an emulated board, so its hardware panel reflects the emulator and not a physical Jetson.

### What is real on the desk

Jobs are supervised OS processes, so status, exit code and CPU come from the machine. Telemetry that cannot be read is `null`, never a plausible constant. Audit entries are marked `anchored` only when a real transaction carries the payload hash. Foreign-chain addresses come from the MPC signer's own view call for the board's account, because an address hashed from a name would lose any funds sent to it.

---

## How it's made

### The path of one request

A browser never talks to a board. Every desk call crosses the same chain, and the board only ever dials out.

```mermaid
flowchart LR
    B["Operator browser<br/>Next.js desk"] -->|"/v1/* + HttpOnly cookie"| V["Vercel BFF"]
    V --> W
    subgraph CF["Cloudflare"]
        W["Worker"] --> DO["Durable Object relay"]
        W --> D1[("D1: credits, devices")]
        W --> G["AI gateway"]
    end
    DO <-->|"board dials out (WebSocket)"| A["Board agent<br/>FastAPI + tools + Approval Gate"]
    G --> M["NEAR AI models (TEE) / local model"]
    A --> N["NEAR: registry, Chain Signatures, Intents"]
```

The diagram follows one call from the browser to the board and back. The Worker is the only place that holds the AI key and the credit ledger, so a stolen board leaks neither.

### Components, in the order a request meets them

- **Desk (`apps/web`).** Next.js 16 and React 19 on Vercel. The signed operator session lives in an HttpOnly `__Host-nd_session` cookie and is never stored in `localStorage` (RFC 10017 style BFF). Mutating routes also require a custom CSRF header.
- **Cloud (`apps/cloud`).** Cloudflare Worker, D1 and a Durable Object per board. It pairs boards, decides who may reach one (only the account that claimed it), meters AI in integer micro-USD with one conditional SQL statement per reserve and settle, and verifies TEE attestation.
- **Board (`apps/api`, `apps/board-agent`).** FastAPI on a Jetson Orin, plus an outbound agent. The board re-verifies the operator's signed session itself and refuses any account that does not own it.
- **Hybrid model router.** The board sends a tier (`light`, `smart`, `heavy`) and the cloud picks the model. Small requests can run on a local Ollama model on the Jetson instead.
- **Registry contract (`contracts/`).** Rust on NEAR. A registration needs the board's own Ed25519 signature *and* the owner's NEP-413 wallet signature over the same declaration. The contract indexes boards by key, never by serial.

### The NEAR pieces and why

| NEAR feature | What it does here |
|---|---|
| NEP-413 wallet sign-in | Strict signature plus an on-chain FullAccess key check. No raw-signature fallback. |
| Registry contract (mainnet) | Links a board's key to its owner. Readers re-verify from the chain, never trust the contract's list. |
| Chain Signatures (MPC) | The board's own BTC, ETH and SOL addresses, read from the signer's view call. |
| NEAR Intents | An approved swap deposit is signed by the board's own implicit account: one approval, one swap, capped per swap. |
| NEAR AI (TEE) | Confidential tiers are checked against the TDX report and NVIDIA GPU attestation. A tier without attestation reports `confidential: false`. |

The table lists where each feature carries real weight. The notes below are the parts that took the most care.

### Notable engineering

- **Spending limits live in the wallet, not in a promise.** Each board spends from its own key inside hard limits. There is no shared or operator-held signing key on any device.
- **Attestation is verified, not displayed.** The Worker fetches a report bound to a fresh nonce, checks the binding itself, and has the quote and the GPU tokens verified.
- **A full desk for strangers, safely.** `/judges` sessions are signed with their own secret, which is the only one the sandbox board holds, so a shell there can never mint an operator session. The Worker lets them reach only the sandbox board, and the board refuses every other role.
- **Quiet when a board is off.** While a board reboots, a client-side gate answers repeated reads locally and probes the relay now and then, so production is not flooded with 5xx. Writes are never held back.
- **GPU honesty on the Jetson.** Greetings no longer make the local model call tools, and a boot-time check keeps it on the GPU instead of silently falling back to CPU.

---

## Security model

| Guard | What it does |
|---|---|
| Approval Gate | Commands, existing-file edits, signatures and spends wait for the operator. |
| Fail-closed sessions | Without a real shared secret on web, cloud and board, sessions are refused. |
| Outbound-only boards | No inbound connection and no direct browser-to-board path after setup. |
| Per-board spend limits | One approval is one spend, capped, only if the wallet can fund it. |
| Hard AI ceiling | The desk ceiling bounds all AI spend. |
| Real audit trail | Entries are hashed and anchored when a real tx carries the payload hash. |
| Sandbox isolation | The sandbox host has no sudo, dropped capabilities, resource limits and a firewall that blocks cloud metadata, private ranges and other containers. |
| Sealed session | The signed session lives in an HttpOnly cookie, never in `localStorage`. |

Rules for reporting issues are in [`SECURITY.md`](SECURITY.md).

---

## Continuity disclosure

NearDesk existed before the event. The commit history is the record: the first work is dated 10–14 November 2026, and the Continuity window is 4–6 December 2026.

**Already existed:** outbound-only pairing and the Durable Object relay, the desk (chat, approvals, files, jobs, fleet), the cloud AI gateway and credit ledger, and the chain tooling (wallet sessions, registry, derived addresses, intents).

**New in the window:**

- The product thesis: a remote agent desk first, NEAR as the engine. Relay-first copy, honest "relay down" states, and RELAY UP / RELAY DOWN with the agent's short DID in the fleet.
- **The `/judges` sandbox desk**, with its own session secret, hardened board image, isolated host and Fleet toggle.
- The read-only `/judging` door, enforced at the Worker, the board and the agent's tools.
- Operator session moved to an HttpOnly cookie with a CSRF header and no token in any response body.
- Security hardening: administrators only from `DESK_ADMINS`, boards obey only their owner, pairing race and setup-bearer leak closed, workspace path escapes and SSRF refused, WebRTC shell bypass removed, ownership oracle closed.
- Desk upgrade to Next.js 16 and React 19 with no open advisories.
- Local-model fixes on the Jetson, and a desk that backs off while a board is offline.
- CI for API security tests, the Worker typecheck, and the desk build and its tests.

## Validation

- **Hardware:** the desk runs against a real Jetson Orin board.
- **Tests in CI:** fail-closed auth, judge read-only role, sandbox board, workspace paths, policy, board identity, browser SSRF and local small-talk (API); Worker typecheck; desk build, NEP-413 vectors, offline-board gate and sandbox session.
- **Contract rules:** 22 tests with real Ed25519 signatures in `contracts/registry_core`.
- **Production check:** `/judges` was exercised end to end from a clean browser: file write and read, a chat answered by Nova and billed, and pair and unpair refused.

## Honest gaps

- The sandbox is shared, not reset on a schedule, and its AI credit is small and shared.
- The optional LAN WebRTC path is an accelerator only, never the product path.
- A rare cross-origin local board setup still uses a short-lived in-memory Bearer after sign-in.
- After a board reboot some 503s still reach production (the first batch and the probes). The gate lowers them; it does not remove them.
- The Jetson GPU check lives on the board, not in this repo.
- No demo video is linked yet.

## What's next (planned, not built)

- Reset the sandbox workspace on a schedule.
- Approval Gate policies per board (who may approve what).
- Bring the Jetson GPU check into the repo.

## Challenges we ran into

- A local model that called tools on a plain "hi". We now send small talk to it without tools.
- A board that answered after a reboot on the CPU instead of the GPU, with no error. We added a check that proves the GPU is in use.
- A contract that cannot read access keys, so a named owner still has to be checked on chain by every reader.
- Giving strangers a real shell without handing them the keys: the answer was a separate secret and a board that trusts only that one.

---

## Repository

| Path | What |
|---|---|
| `apps/web` | Next.js desk, auth routes and proxies to the cloud. |
| `apps/api` | FastAPI board API: tools, approvals, files, jobs, chat, cloud link. |
| `apps/cloud` | Cloudflare Worker, D1 and Durable Object relay: AI gateway, ledger, pairing, devices. |
| `apps/board-agent` | Outbound agent on the board. |
| `apps/board-emu` | Docker fake boards, and the hardened image behind `/judges`. |
| `contracts/` | On-chain hardware registry (rules + thin contract). |
| `docs` | Architecture, API, Continuity, the judges sandbox, handoff. |
| `AGENTS.md` | Contract for any AI agent working in this repo: layout, invariants, deploy rules. |
| `SECURITY.md` | How to report issues and the non-negotiable security model. |
| `CONTRIBUTING.md` | PR expectations and architecture rules that block merge. |

CI runs on every pull request: API security and workspace tests, the Worker typecheck, and the desk production build with its tests. Dependency updates arrive as weekly Dependabot PRs.

## Built with

Cloudflare Workers · D1 · Durable Objects · Next.js 16 · React 19 · Vercel · FastAPI · Python · Rust · Docker · NVIDIA Jetson Orin · Ollama · NEAR (NEP-413, registry contract, Chain Signatures, Intents, DID, NEAR AI Cloud TEE)

## License

Apache-2.0. See [LICENSE](LICENSE).
