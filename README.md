<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./logos/logo-titled-color-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="./logos/logo-titled-color-light.png">
    <img src="./logos/logo-titled-color-dark.png" alt="NearDesk" width="420">
  </picture>
</p>

# NearDesk

**A sovereign operator desk for edge AI hardware, owned by a NEAR account.**

One NEAR wallet signs you in, owns your board, pays for AI, signs transactions on other chains and leaves a verifiable trail on chain. Your hardware keeps the private work; the cloud only carries traffic and billing.

**Console:** https://neardesk.vercel.app

---

## What it is

NearDesk pairs a physical board (NVIDIA Jetson Orin / Nano, or the Docker emulator) with a NEAR account and gives the operator one desk to work it from anywhere:

- **Chat with Nova**, the board's agent. It runs tools on the device: shell, files, jobs, hardware telemetry.
- **Approval Gate.** Anything that runs a command, changes an existing file, signs or swaps waits for the operator's approval in the UI.
- **Terminal, files and jobs** on the board, through the browser.
- **Fleet.** Pair, list and manage several boards under one account.
- **NEAR hub.** Chain Signatures addresses (Bitcoin, Ethereum, Solana, Base), NEAR Intents swaps, key report, audit trail, agent earnings and DID.
- **AI credit per account.** Each account has its own credit, allocated by the board owner.

## Try it without a wallet or a board

Open **https://neardesk.vercel.app/judging**. One click gives you a read-only evaluator desk on a live demo board: browse its telemetry, files, jobs and chat history, and ask Nova questions (AI credit for evaluators is set by the board owner). The evaluator session cannot run commands, write files, approve actions, pair boards, swap or move credit, and it expires after two hours.

## How to use it

1. **Open the console** at https://neardesk.vercel.app and sign in with a NEAR wallet. Sign-in is a NEP-413 message signature, and the key must be a FullAccess key on chain.
2. **Pair your board, once.** During local setup the board shows a short code. Enter it in the console while signed in. The board is bound to your account and receives its device token.
3. **From then on, everything is online.** The board only dials out to the cloud relay. It opens no inbound port, so it needs no port forwarding, VPN or public IP. Open the console from any browser and the board is there.
4. **Work the desk.** Talk to Nova, open the terminal, review pending approvals, check telemetry, manage the fleet.
5. **Fund the AI.** The board owner allocates AI credit to accounts from the budget card. New accounts start with none.
6. **Fund the board's wallet only if you want swaps.** Each board has its own NEAR wallet (its identity key). Put in only what you accept to risk; every swap needs your approval and is capped per swap.

## How it works

```mermaid
flowchart LR
    Browser["Browser<br/>NearDesk console (Vercel)"] -->|"/v1/*"| Worker
    subgraph Cloudflare["NearDesk Cloud (Cloudflare)"]
        Worker["Worker"] --> DO["Durable Object relay"]
        Worker --> D1[("D1: credits, devices")]
        Worker --> Gateway["AI gateway"]
    end
    DO <-->|"outbound WebSocket"| Board["Board (Jetson / emulator)<br/>FastAPI + agent"]
    Gateway --> NEARAI["NEAR AI Cloud (TEE)"]
    Board --> MPC["NEAR Chain Signatures"]
    Board --> Intents["NEAR Intents"]
    Board --> Registry["Hardware registry contract"]
```

- **The cloud holds the AI key and the ledger, never the board.** The board sends a tier (`light`, `smart`, `heavy`) and the operator's signed session; the Worker picks the model, charges the account and the desk ceiling, and returns the completion. Spend is integer micro-USD in D1, one conditional SQL statement per rule, so concurrent calls cannot overspend.
- **The cloud decides who reaches a board:** only the account that claimed it. The board re-verifies the operator's signed session itself.
- **A board's identity is its own key.** Each board generates an Ed25519 key on first boot and never exports it. Its DID is `did:near:<hex of that key>`, controlled by the owner's wallet.
- **The link between board and owner lives on chain.** The registry contract accepts a registration only when the board and the owner's wallet (NEP-413) both sign the same declaration. Anyone can re-verify it from the chain alone.
- **What the desk says about the chain is read from the chain.** Addresses come from the MPC signer, audit entries are `anchored` only with a real transaction, and unreadable telemetry is `null`, never a plausible constant.
- **TEE is verified, not assumed.** The cloud fetches attestation for a fresh nonce, checks the TDX binding, has the quote verified and checks NVIDIA's GPU tokens. A tier without attestation is reported as not confidential.

## Security model

| Guard | What it does |
|---|---|
| Approval Gate | Commands, existing-file edits, signatures and swaps wait for the operator. |
| Fail-closed sessions | Without a real shared secret on web, cloud and board, sessions are refused. |
| Outbound-only boards | No inbound connection and no direct browser-to-board path. |
| Per-board wallet limits | One approval is one swap, capped per swap, only if the wallet holds the token and gas. |
| Scoped access key | The board carries only a FunctionCall key for registry methods, with a small gas allowance. |
| Hard AI ceiling | The desk ceiling bounds all AI spend; the owner is bounded by it too. |
| Real audit trail | Entries are hashed and anchored in NEAR blocks. |

## Network

Production runs on **NEAR mainnet**. The hardware registry is deployed at
`8f34aef046575250c7bcbb607e8f53588c615e80d916b8b915c6a060221c03a8`. A single switch (`NEAR_NETWORK`) selects the RPC, the MPC signer and the registry contract.

## Repository

| Path | What |
|---|---|
| `apps/web` | Next.js desk, wallet sign-in routes and proxies to the cloud. |
| `apps/api` | FastAPI board API: tools, approvals, files, jobs, chat sessions, chain signatures, intents, cloud link. |
| `apps/cloud` | Cloudflare Worker, D1 and Durable Object relay: AI gateway, credit ledger, pairing, devices, attestation. |
| `apps/board-agent` | Outbound agent on the board. |
| `apps/board-emu` | Docker fake boards. |
| `contracts/hardware_registry` | NEAR contract for the on-chain hardware registry. |
| `contracts/registry_core` | The registry rules, without a NEAR runtime, tested with real Ed25519. |
| `docs` | [Architecture](docs/ARCHITECTURE.md), [API](docs/API.md), [project context](docs/CONTEXT.md). |
| `AGENTS.md` | The contract for any AI agent working in this repo. |

## Built with

NEAR AI Cloud, NEAR Chain Signatures, NEAR Intents, NEAR DID and a NEAR smart contract in Rust; Cloudflare Workers, D1 and Durable Objects; FastAPI; Next.js on Vercel; NVIDIA Jetson.

## Hackathon tracks

**Privacy and Private AI** · **AI Security and Defense** · **Agent Economy and Unstoppable DeFi**

## License

Apache-2.0. See [LICENSE](LICENSE).
