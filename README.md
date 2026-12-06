<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./logos/logo-titled-color-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="./logos/logo-titled-color-light.png">
    <img src="./logos/logo-titled-color-dark.png" alt="NearDesk" width="420">
  </picture>
</p>

# NearDesk

**A remote agent desk for edge hardware: pair a board once, reach its agent from anywhere, approve every risky action.**

<p align="center">
  <img src="./docs/brand/neardesk-cover-1920x1080.png" alt="NearDesk: your AI, your hardware, your decision. A Jetson Orin Nano developer kit next to the NearDesk logo" width="900">
</p>

> Humans: this README. AI agents: read [`AGENTS.md`](AGENTS.md).

## 🔗 Fast Links

- **TRY IT AS A JUDGE (no wallet, read-only):** https://neardesk.vercel.app/judging
- **LIVE CONSOLE:** https://neardesk.vercel.app
- **CODE:** https://github.com/altaga/NearDesk
- **WHAT IS NEW vs WHAT EXISTED:** [Continuity disclosure](#continuity-disclosure)
- **FOR MACHINES:** [`AGENTS.md`](AGENTS.md)

Everything above is a hosted page or a document. Nobody needs to build or run anything to evaluate NearDesk.

---

## Project, in short

**Name:** NearDesk. **Tagline:** a remote agent desk for edge boards: pair once, reach it from anywhere, approve every risky action.

Edge AI boards such as the NVIDIA Jetson are easy to buy and awkward to reach. The usual answers are an open inbound port, a VPN, or leaving the board on your desk. Giving an agent a shell and a wallet on top of that makes it worse, because nobody can tell what the agent is about to do before it does it.

![The NVIDIA Jetson Orin Nano Developer Kit used in the demo](docs/screenshots/hardware-jetson-orin-nano.png)

*The board behind the demo: an NVIDIA Jetson Orin Nano Developer Kit on a desk, with a single USB cable to the laptop used for setup.*

NearDesk is an operator desk for agents that live on physical boards. You pair a board once, next to it. From then on the board only dials *out* to a cloud relay and accepts no inbound connection. From any browser you reach **Nova**, the agent on that board: chat, terminal, files, jobs and hardware telemetry. The tools run on the device. Every command, every change to an existing file and every spend waits in an **Approval Gate** until the operator approves it, with the evidence in front of them.

NEAR is the multichain engine under the desk, not the pitch. A wallet signs you in, a registry contract ties each board's own key to its owner, Chain Signatures give the board real BTC, ETH and SOL addresses, NEAR Intents carry approved swaps, and the board's DID is `did:near:<its key>`.

**One objective: let an agent work on hardware you own, from anywhere, without ever acting unseen.**

## Try it without a wallet or a board

**https://neardesk.vercel.app/judging** is the read-only door on a demo board: browse telemetry, files, jobs and chat history, and ask Nova questions. It cannot run commands, write files, approve actions, pair boards or move credit, and the session lasts two hours. If the shared AI credit runs out, chat stops until an administrator tops it up.

## What the desk does

- **Chat with Nova.** Tools run on the device: shell, files, jobs, hardware telemetry.
- **Approval Gate.** Commands, existing-file edits, signatures and spends wait for the operator, with equal-friction approve and reject.
- **Terminal, files and jobs** on the board, through the browser, via the cloud relay after setup.
- **Fleet.** Pair, list and manage several boards. RELAY UP means the board's outbound link is up, and each board shows its short agent DID.
- **AI credit per account.** An administrator allocates it. The cloud holds the AI key and the ledger, never the board.

### The Approval Gate

The Gate is the part of the desk that makes an agent on real hardware acceptable. Reading is free, and so is creating a new file. Anything that runs a command, changes an existing file, signs or spends stops and waits for a person.

```mermaid
flowchart LR
    N["Nova proposes an action"] --> K{"What is it?"}
    K -->|"a read, or a new file"| R["Runs on the board"]
    K -->|"a command, an edit to an existing file, a signature, a spend"| G["Approval Gate"]
    G --> E["Operator sees the evidence:<br/>the command, the diff or the swap card"]
    E -->|Approve| X["Runs once, on the board"]
    E -->|Reject| Z["Nothing happens"]
```

The branch is decided on the board, not in the prompt. An existing file only changes through an approved diff, unless it is a file the agent itself wrote and nobody has touched since.

### The desk, as a judge sees it

These screenshots come from the desk on an emulated Jetson board, in the order a visit goes. The first one is the point of the product: the agent proposes a command and nothing runs until the operator decides.

![Nova proposes a command and the Approval Gate holds it](docs/screenshots/02-approval-gate.png)

*Chat with Nova. The command `uname -a` waits behind the Approval Gate banner, and the Chain panel on the right shows addresses derived through NEAR Chain Signatures.*

The fleet view shows which boards the operator can reach and whether each one's outbound link is up, with no board address involved.

![Remote agent fleet with one board online through the relay](docs/screenshots/01-fleet.png)

*Fleet: the emulated board is RELAY UP through the outbound cloud path.*

Telemetry and files come from the board itself, through the same relay.

![Board telemetry: CPU, memory, processes and recent activity](docs/screenshots/04-board-telemetry.png)

*Board: CPU, memory, running processes and the recent activity with its real cost per turn.*

![Files on the board's workspace](docs/screenshots/03-machine-files.png)

*Machine: the board's workspace, with terminal, browser and jobs one tab away.*

The Chain tools show what the board can spend and where that limit is set.

![Board wallet: the board's own NEAR account and its per-swap cap](docs/screenshots/06-chain.png)

*Chain tools, Board wallet: the board's own NEAR account, the one its DID names. A per-swap cap of $25 applies, and an empty wallet says so plainly ("not funded yet") instead of showing a made-up balance.*

The board in these screenshots is an emulator, so its hardware panel reflects the emulator and not a physical Jetson.

### Pairing a board

Setup is the only part that happens next to the board. After it, the board never accepts an inbound connection again. The sequence is short: the board asks for a code, the signed-in operator claims it, and the board receives a device token.

```mermaid
sequenceDiagram
    autonumber
    participant B as Board (Jetson)
    participant C as Cloud (Worker)
    participant O as Operator (signed in)
    B->>C: Ask for a pairing code
    C-->>B: Code and a poll token
    B-->>O: Shows the code on its own screen
    O->>C: Claim the code with the signed session
    B->>C: Poll with the token
    C-->>B: Device token
    B->>C: Dial out (WebSocket) and stay connected
    Note over B,C: From here on the board accepts no inbound connection
```

Signing in comes first, and it is deliberately narrow. The wallet is asked for the account address and balance, and nothing else.

![Meteor Wallet connect request: it may know the wallet address and balance, and may not call methods or sign transactions](docs/screenshots/setup-01-wallet-connect.png)

*The wallet's own prompt. NearDesk may know the address and the balance of the account. The prompt states what it does not allow: calling methods or signing transactions on the operator's behalf.*

With a USB cable plugged into the Jetson, the desk finds the board on its own.

![Hardware Discovery: the Jetson found over USB and a field to name the node](docs/screenshots/setup-02-hardware-discovery.png)

*Hardware Discovery. The Jetson is detected through its USB link, shown online, and the operator gives the node its name before continuing.*

### On a real Jetson, on mainnet

The screenshots above come from an emulated board. The frames below are from the demo recording: a real NVIDIA Jetson Orin Nano with the desk in production on NEAR mainnet, in the order of the demo. They cover identity, local work, confidential reasoning, metering and one approved swap.

Identity comes first. Pairing a board ends in a registration that only the board and its owner can make together.

```mermaid
flowchart LR
    K["Board generates its own Ed25519 key<br/>(never leaves the board)"] --> D["Board DID: did:near: plus<br/>the hex of that key"]
    K --> S1["Board signs the declaration"]
    W["Owner's wallet"] --> S2["Owner signs the same declaration<br/>(NEP-413)"]
    S1 --> R["Registry contract on NEAR mainnet"]
    S2 --> R
    R --> V["Anyone re-verifies the link<br/>from the chain alone"]
```

Both signatures are needed, so neither a stolen board nor a stolen wallet can claim the other on its own. Readers never trust the contract's list: they check the link on the chain.

![Provisioning step 2 of 3: the board's account identifier bound to its key](docs/screenshots/demo-01-onchain-identity.png)

*Provisioning, step 2 of 3. The desk shows the board's own account identifier, bound cryptographically to the key that never leaves the board. Access is FunctionCall-only, with derived BTC, ETH and SOL addresses, and the desk waits for the board to connect out to the cloud.*

The last provisioning step lists what is armed before anything is enrolled.

![Provisioning step 3 of 3: guardrails verification and on-chain registration](docs/screenshots/demo-02-registration-guardrails.png)

*Provisioning, step 3 of 3. Physical Approval Gates are armed, a hard $10 AI budget cap is set and the outbound relay is named. Then the board and the owner's wallet both sign the registration, so the link to the owner is on chain and not only on this screen.*

Once registered, the key report can be read from the chain, so the desk shows what the account can really do.

![Key Fencing: the real access keys of the account on chain](docs/screenshots/demo-11-key-fencing.png)

*Key Fencing. The desk lists the account's real access keys and explains the difference that matters: a FullAccess key can move every token and delete the account, while a FunctionCall key can only call the contracts it names.*

With the board registered, local work starts. Nova reads the project on the Jetson and proposes a handover note, and the operator approves it before it is written.

![HANDOVER.md written by Nova into the demo project on the board](docs/screenshots/demo-03-handover-note.png)

*Files: `HANDOVER.md` in `/demo-project`, written by Nova on the board. It explains how to run the tests, the current status and the open items, all taken from the project's own files.*

Everything Nova starts on the board is a real supervised process, and the Jobs tab shows how each one ended.

![Jobs tab: a failed recipe, a completed recipe and a failed check, each with its own status](docs/screenshots/demo-09-jobs.png)

*Jobs. Status and exit code come from the operating system. One deploy recipe fails and another completes, and the page shows both as they are.*

The same goes for the hardware. The numbers on the Board tab are read from the Jetson, and a value that cannot be read is shown as missing.

![Board tab on the real Jetson: CPU, memory, GPU load, temperature and top processes](docs/screenshots/demo-10-board-telemetry.png)

*Board telemetry on the real Jetson Orin Nano: CPU, memory, GPU load and temperature, plus the busiest processes on the machine, including a model server process.*

Cloud reasoning is where privacy is at stake, so the desk checks it instead of trusting a label.

```mermaid
flowchart LR
    A["Worker asks for a report<br/>bound to a fresh nonce"] --> B["Checks the TDX report_data<br/>binding itself"]
    B --> C["Phala verifies the quote"]
    C --> D["NVIDIA GPU tokens checked<br/>against NVIDIA's keys"]
    D --> E["confidential: true"]
    A -. "the model has no attestation" .-> F["confidential: false"]
```

A tier whose model cannot attest is reported as not confidential, not hidden. The verification runs in the Worker, so a board cannot vouch for itself.

![AI Budget tab: Confidential AI (TEE) attestation checks for the Light tier](docs/screenshots/demo-04-tee-attestation.png)

*AI Budget, Confidential AI (TEE). The desk asks for a fresh attestation bound to a nonce and lists each check: report received, nonce echoed, Intel TDX confidential VM, NVIDIA GPU evidence verified against NVIDIA's keys. The Light tier reads "Verified confidential".*

The other half of control is cost. A board never holds the AI key or a ledger, so every model call goes through the Worker, which reserves the credit before the call and settles the real cost after it.

```mermaid
sequenceDiagram
    participant B as Board
    participant W as Worker
    participant D as D1 ledger
    participant M as Model
    B->>W: Tier (light, smart or heavy) and the signed session
    W->>D: Reserve credit (one conditional SQL statement)
    W->>M: Completion with the model chosen for that tier
    M-->>W: Answer and token usage
    W->>D: Settle the real cost and release the rest
    W-->>B: Completion
```

Money is kept as integer micro-USD, and each reserve or settle is a single conditional statement, so concurrent calls cannot overspend. The ledger and the provider should tell the same story.

![NEAR AI Cloud usage: $9.77 credit remaining, $0.23 spent, 580 requests](docs/screenshots/demo-05-ai-usage-metering.png)

*Metering on the provider side: $9.77 left of a $10 limit, $0.23 spent, 580 requests and about 1.6 million tokens. Account details were cropped out of this frame.*

Now the stakes go up. The agent prepares a cross-chain swap, and nothing moves until the operator authorizes it.

```mermaid
stateDiagram-v2
    [*] --> Quote
    Quote --> Review: Nova prepares the swap
    Review --> Authorize: The operator reads the card
    Review --> [*]: Reject
    Authorize --> Settle: One approval, one swap
    Settle --> [*]: Solvers deliver, both transactions inspectable
```

Three rules sit under the flow. A swap must start on NEAR, it is capped per swap, and it is refused unless the board's wallet really holds the token and the gas. One approval is one swap, and repeating it does nothing.

![Authorize this swap card: amount paid, amount received, guaranteed minimum and recipient](docs/screenshots/demo-06-swap-authorization.png)

*Swap authorization card on mainnet: what the board pays, what it receives, the guaranteed minimum and the recipient, along the steps Quote, Review, Authorize, Settle. One approval is one swap.*

After the approval the board acts on its own, inside its cap.

![Swap settled: deposit sent on NEAR and USDC delivered, with links to both transactions](docs/screenshots/demo-07-swap-settled.png)

*Settlement. The board wraps the NEAR it needs and sends one deposit transaction from its own wallet. The card follows the swap until solvers settle it, then shows the delivered USDC with links to both transactions.*

The proof does not live in the desk.

![Public NEAR explorer showing the board's own account and its transactions](docs/screenshots/demo-08-onchain-proof.png)

*The board's own account on a public NEAR explorer: the outgoing transaction that carried the swap deposit and the transfers that funded the wallet. Anyone can check it without trusting NearDesk.*

Earnings follow the same rule. The Revenue tab counts a payment only after the chain confirms it.

![Agent Revenue tab: the board's paid services and its earnings so far](docs/screenshots/demo-12-agent-revenue.png)

*Autonomous node revenue. Other agents can buy services from the board by paying in NEAR, such as an address derivation, a swap quote or a file verification. The counter reads 0.000 NEAR, because no payment has been confirmed yet.*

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
- **Quiet when a board is off.** While a board reboots, a client-side gate answers repeated reads locally and probes the relay now and then, so production is not flooded with 5xx. Writes are never held back.
- **GPU honesty on the Jetson.** Greetings no longer make the local model call tools, and a boot-time check keeps it on the GPU instead of silently falling back to CPU.

---

## Security model

Each part of the system holds only what it needs, and nothing that would let it act alone. A compromised board has no AI key and no ledger. A compromised desk has no board address and no signing key.

```mermaid
flowchart TB
    subgraph Browser["Browser"]
        B1["HttpOnly session cookie only"]
    end
    subgraph Vercel["Vercel desk (BFF)"]
        V1["Attaches the session. Knows no board address."]
    end
    subgraph Cloudflare["Cloudflare"]
        C1["NEAR AI key, credit ledger,<br/>board registry and relay"]
    end
    subgraph Board["Board (Jetson)"]
        D1["Its own key, tools and Approval Gate.<br/>No AI key, no ledger."]
    end
    subgraph NEAR["NEAR"]
        N1["Registry contract, MPC signer, Intents"]
    end
    Browser --> Vercel --> Cloudflare
    Board -- "dials out" --> Cloudflare
    Board --> NEAR
```

The picture shows who holds what. The guards below are what keeps each boundary in place.

| Guard | What it does |
|---|---|
| Approval Gate | Commands, existing-file edits, signatures and spends wait for the operator. |
| Fail-closed sessions | Without a real shared secret on web, cloud and board, sessions are refused. |
| Outbound-only boards | No inbound connection and no direct browser-to-board path after setup. |
| Per-board spend limits | One approval is one spend, capped, only if the wallet can fund it. |
| Hard AI ceiling | The desk ceiling bounds all AI spend. |
| Real audit trail | Entries are hashed and anchored when a real tx carries the payload hash. |
| Sealed session | The signed session lives in an HttpOnly cookie, never in `localStorage`. |

Rules for reporting issues are in [`SECURITY.md`](SECURITY.md).

---

## Continuity disclosure

NearDesk existed before the event. The commit history is the record: the first work is dated 10–14 November 2026, and the Continuity window is 4–6 December 2026.

**Already existed:** outbound-only pairing and the Durable Object relay, the desk (chat, approvals, files, jobs, fleet), the cloud AI gateway and credit ledger, and the chain tooling (wallet sessions, registry, derived addresses, intents).

**New in the window:**

- The product thesis: a remote agent desk first, NEAR as the engine. Relay-first copy, honest "relay down" states, and RELAY UP / RELAY DOWN with the agent's short DID in the fleet.
- The read-only `/judging` door, enforced at the Worker, the board and the agent's tools.
- Operator session moved to an HttpOnly cookie with a CSRF header and no token in any response body.
- Security hardening: administrators only from `DESK_ADMINS`, boards obey only their owner, pairing race and setup-bearer leak closed, workspace path escapes and SSRF refused, WebRTC shell bypass removed, ownership oracle closed.
- Desk upgrade to Next.js 16 and React 19 with no open advisories.
- Local-model fixes on the Jetson, and a desk that backs off while a board is offline.
- CI for API security tests, the Worker typecheck, and the desk build and its tests.

---

## Repository

| Path | What |
|---|---|
| `apps/web` | Next.js desk, auth routes and proxies to the cloud. |
| `apps/api` | FastAPI board API: tools, approvals, files, jobs, chat, cloud link. |
| `apps/cloud` | Cloudflare Worker, D1 and Durable Object relay: AI gateway, ledger, pairing, devices. |
| `apps/board-agent` | Outbound agent on the board. |
| `apps/board-emu` | Docker fake boards. |
| `contracts/` | On-chain hardware registry (rules + thin contract). |
| `docs` | Architecture, API, Continuity, handoff. |
| `AGENTS.md` | Contract for any AI agent working in this repo: layout, invariants, deploy rules. |
| `SECURITY.md` | How to report issues and the non-negotiable security model. |
| `CONTRIBUTING.md` | PR expectations and architecture rules that block merge. |

CI runs on every pull request: API security and workspace tests, the Worker typecheck, and the desk production build with its tests. Dependency updates arrive as weekly Dependabot PRs.

## Built with

Cloudflare Workers · D1 · Durable Objects · Next.js 16 · React 19 · Vercel · FastAPI · Python · Rust · Docker · NVIDIA Jetson Orin · Ollama · NEAR (NEP-413, registry contract, Chain Signatures, Intents, DID, NEAR AI Cloud TEE)

## License

Apache-2.0. See [LICENSE](LICENSE).
