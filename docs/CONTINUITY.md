# Continuity — honest baseline

NearDesk is an **existing product** extended under ETHGlobal Continuity.

## What already existed

- Outbound-only board pairing and cloud Durable Object relay
- Operator desk (chat/Nova, approvals, files, jobs, fleet)
- Cloud AI gateway + credit ledger (never on device)
- Optional chain infra: wallet sessions, hardware registry, derived addresses, intents

## What this Continuity push changes

- **Thesis:** remote agents on edge hardware. NEAR stays the **multichain engine** (auth, registry, MPC, intents, DID)—infra under the product, not the headline.
- **Breaking (desk IA):** nav view id `near` → `chain`; “NEAR Hub” → “Chain” (still the NEAR-powered tools surface)
- **Landing / SEO / README / login / chat / fleet / header:** relay-first copy; WebRTC labeled optional LAN accel
- **Product:** chat surfaces honest “agent relay down” when the board has no outbound link; fleet shows RELAY UP/DOWN + short agent DID
- **Security / a11y:** Next.js → 16.4.6 (React 19); emulator + Worker CORS tightened; ownership oracle requires service credential; judge tools no longer list vault secrets; WCAG focus-visible / reduced-motion / equal-friction Approval Gate
- **RFC 10017 session:** signed operator token moves to HttpOnly `__Host-nd_session` cookie; BFF proxies use cookie only (ignore client Authorization); verify no longer returns a body token; mutating BFF routes require `X-NearDesk-Requested-With`; session PUT binds to same account; login/dashboard boot from cookie gate
- **Docs:** The ETHGlobal submission lives in the main `README.md`
- **Hardware cutover:** Jetson USB path archives Nebius/Kiro desks; NearDesk API is the active board service

## How to judge

Judge the **new work** (docs, IA, remote-agent UX honesty, security hardenings, and further features shipped during the event window). Do not treat the pre-existing relay/agent stack as if it were built during the hackathon—disclose it and build on it. Submission narrative: the main `README.md`.
