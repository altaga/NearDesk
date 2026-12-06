# /judges — the sandbox desk

`/judges` opens a full NearDesk for anyone, with no wallet and nothing to type. It is not the read-only
`/judging` door: the visitor chats, uses the terminal and files, runs jobs and approves what the agent proposes.
It is safe only because everything happens on a **throwaway board** that holds nothing.

## What a visitor gets

- A session with role `judge_sandbox` (4 hours, HttpOnly cookie) for an account with no key behind it.
- One emulated Jetson, set aside by a desk administrator (Fleet → **Judges sandbox**). The visitor owns it, and nothing else.
- AI from the credit an administrator allocated to the sandbox account (starts at 0), inside the desk ceiling.

## What keeps it contained

| Layer | Rule |
|---|---|
| Secret | Sandbox sessions are signed with `SANDBOX_AUTH_SECRET`, never `DESK_AUTH_SECRET`. The sandbox board holds only the sandbox secret, so a shell there cannot mint an operator session. |
| Board | `SANDBOX_BOARD=1`: it accepts `judge_sandbox` sessions only (every other role is refused), only through its relay link, and never a setup route. A normal board refuses `judge_sandbox`. |
| Cloud | A sandbox session reaches only boards flagged `sandbox`. It cannot pair, unpair, allocate credit, or open any other board. |
| Host | The container runs unprivileged without sudo, with all capabilities dropped, 1 GB / 1 CPU / 256 processes, on its own network. Firewall rules block the cloud metadata service, private ranges, other containers and the host. The internet stays open. |
| Money | No funds, no real keys, no operator account. |

## Not done yet

- The workspace is not reset on a schedule.
- All visitors share one board and one AI allowance.
- `SANDBOX_ENABLED=1` and `SANDBOX_AUTH_SECRET` on Vercel, the Worker secret, migration `0005` and the claim of the board by an administrator are deployment steps (see the PR).

Tests: `apps/api/tests/test_sandbox_board.py`, `npm run test:sandbox-session` in `apps/web`.
