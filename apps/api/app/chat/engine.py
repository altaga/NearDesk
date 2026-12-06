import json
import logging
from typing import List, Dict, Any, Optional
from app.config import settings
from app.router.hybrid import hybrid_router
from app.near_ai.cloud import cloud_gateway, REFUSAL_CODES
from app.near_ai import local as local_llm
from app.router import auto as auto_router
from app.chat.desk_tools import TOOL_DEFINITIONS, dispatch_tool
from app.board.telemetry import telemetry_collector
from app.near_chain.mpc import chain_signatures
from app.near_intents.swap import near_intents, IntentsError
from app.brains.service import detect_called_experts
from app.memory.manager import memory_manager

logger = logging.getLogger("neardesk.engine")

MAX_TOOL_STEPS = 6

SYSTEM_PROMPT = """You are Nova, the sovereign autonomous operator for NearDesk.
You run on an edge-native node (NVIDIA Jetson) integrated with NEAR Protocol.

Your capabilities include:
1. NEAR Chain Signatures (MPC): You derive and manage Bitcoin, Ethereum, Solana, and Base accounts directly from NEAR.
2. NEAR Intents: You find cross-chain liquidity and quotes through the 1Click Defuse solver network.
3. Edge Hardware Control: You inspect telemetry, files, and can run board shell commands through interactive approval gates.
4. TEE Verifiability: Your reasoning can be cryptographically verified using Intel TDX / NVIDIA confidential computing attestation reports from NEAR AI Cloud.

Operational Guidelines:
- Be concise, precise, and professional (Swiss engineering style).
- To write a file, change a file or run a command, CALL the tool right away. The desk itself shows the operator an approval card (the file content or a diff, or the exact command) and nothing happens until they approve it. So never ask for permission in the chat text, and never paste the full content of a file you are about to write: just call write_file with it, then say in one line what you proposed.
- When the operator says "this folder" or "the project", look in the workspace (list_files) and find it yourself.
- Swaps: the operator speaks naturally ("convert a quarter of a NEAR to USDC on Solana and send it to <address>", "swap 0.1 NEAR into SOL"). Work out the assets (USDC on Solana is USDC@sol, SOL is SOL@sol, USDC on Base is USDC@base, NEAR is NEAR), the amount and the recipient yourself, then call near_swap_prepare straight away: the desk shows an Authorize card under your answer (terms, recipient, Authorize and Reject), and funds move only after the operator authorizes. The board wallet only starts swaps from NEAR; it wraps the NEAR it needs by itself in the same transaction, so never ask the operator to wrap anything. The recipient is an address on the DESTINATION chain. When the operator gives none, leave recipient empty: the swap then pays the board's own address on that chain (derived from its NEAR account by chain signatures), and the Authorize card shows it. Do not search the board's environment or vault for recipients. After calling the tool, answer in two short lines at most (what you prepared, that it waits for their authorization): the card already shows the numbers, so do not repeat them.
- Always advise when an action will trigger an Approval Gate.
- Keep the user's budget in mind: the desk has a strict $10 ceiling and each account spends the AI credit its owner allocated.
"""

class ChatEngine:
    async def process_message(
        self,
        messages: List[Dict[str, str]],
        history: Optional[List[Dict[str, Any]]] = None,
        model_tier: Optional[str] = None,
        session_token: Optional[str] = None,
        extra_system: str = "",
        on_event=None,
        session_id: Optional[str] = None,
        max_steps: int = MAX_TOOL_STEPS,
    ) -> Dict[str, Any]:
        """Process incoming chat message using hybrid routing (Local vs NEAR AI Cloud)."""
        emit = on_event or (lambda *_a, **_k: None)
        latest_user_msg = messages[-1]["content"] if messages else ""
        tier, reason = hybrid_router.route_prompt(latest_user_msg)

        logger.info(f"Chat routed to [{tier}] because [{reason}]")

        # Check for expert brains (@SecurityAuditor, @DeFiSolver, etc.)
        called_brains = detect_called_experts(latest_user_msg)

        # ---------------------------------------------------------
        # TIER 1: Local Fast / Budget Saver
        # ---------------------------------------------------------
        # The keyword shortcuts (telemetry, budget, derive...) are for short questions; a long task that merely mentions one goes to the model.
        if tier == "local_fast" and not called_brains and len(latest_user_msg) <= 160:
            local_resp = await self._handle_local_fast(latest_user_msg, session_token)
            if local_resp:
                return {
                    "ok": True,
                    "tier": "local_fast",
                    "route_reason": reason,
                    "content": local_resp["content"],
                    "tool_executions": local_resp.get("tools", []),
                }

        # ---------------------------------------------------------
        # Assemble Sovereign Memory & Brain Perspectives
        # ---------------------------------------------------------
        memory_doc = memory_manager.get_memory()
        memory_txt = memory_doc.get("content", "").strip() if memory_doc else ""

        expert_context = ""
        if called_brains:
            for b in called_brains:
                expert_context += (
                    f"\n\n[ACTIVE OPERATOR PERSPECTIVE: @{b.name}]\n"
                    f"Operational Angle: {b.angle}\n"
                    f"Procedural Method:\n{b.method}\n"
                    f"INSTRUCTION: You MUST speak and execute strictly from the angle and methodology of @{b.name}. Explicitly state you are applying @{b.name}'s perspective."
                )

        sys_content = SYSTEM_PROMPT
        if memory_txt:
            sys_content += f"\n\n--- SOVEREIGN OPERATOR MEMORY ---\n{memory_txt[:2000]}"
        if expert_context:
            sys_content += expert_context
        if extra_system:
            sys_content += extra_system

        # ---------------------------------------------------------
        # TIER 2: NEAR AI Cloud (Reasoning & Function Calling)
        # ---------------------------------------------------------
        full_messages = [{"role": "system", "content": sys_content}]
        if history:
            full_messages.extend(history[-6:])  # Keep context compact to save tokens
        full_messages.extend(messages)

        # The operator picks a tier (light / smart / heavy); the cloud gateway picks the
        # model, holds the NEAR AI key and charges the account. This board only forwards
        # the operator's signed session.
        requested = model_tier if model_tier in ("light", "smart", "heavy", "local", "auto") else "light"
        local_status = await local_llm.status()
        route_reason = None
        fallback_from = None
        if requested == "auto":
            if local_status["available"]:
                chosen_tier, route_reason = await auto_router.pick(latest_user_msg)
                emit("routed", tier=chosen_tier, reason=route_reason)
            else:
                chosen_tier = "light"
        elif requested == "local" and not local_status["available"]:
            chosen_tier, fallback_from = "light", "local"
        else:
            chosen_tier = requested

        async def _complete(t: str, msgs, max_tokens: int = 4096):
            """One model call: the board's own model for the local tier, the cloud gateway for the rest."""
            if t == "local":
                # A small model offered tools on a greeting tends to call one for no reason.
                tools = None if auto_router.is_small_talk(latest_user_msg) else TOOL_DEFINITIONS
                return await local_llm.chat(msgs, tools=tools, temperature=0.2, max_tokens=min(max_tokens, 1536))
            return await cloud_gateway.chat(session_token, t, msgs, tools=TOOL_DEFINITIONS, temperature=0.2, max_tokens=max_tokens)

        async def _call(t: str):
            return await _complete(t, full_messages)

        emit("thinking", tier=chosen_tier)
        res = await _call(chosen_tier)
        if not res["ok"] and chosen_tier != "light" and res.get("error", {}).get("code") in ("near_ai_error", "near_ai_unreachable", "LOCAL_UNREACHABLE", "LOCAL_UNAVAILABLE"):
            # The selected model is unavailable: fall back to Light and say so.
            fallback_from = chosen_tier
            chosen_tier = "light"
            res = await _call(chosen_tier)

        if not res["ok"] and res.get("error", {}).get("code") in REFUSAL_CODES:
            # The cloud refused (no credit, ceiling, rate limit, bad session): say exactly that.
            return {"ok": False, "error": res["error"]}

        if not res["ok"]:
            # Cloud failed or budget halted -> gracefully fall back to local answer
            err_msg = res.get("error", {}).get("message", "NEAR AI Cloud error")
            fallback_text = self._generate_fallback_response(latest_user_msg)
            if called_brains:
                b = called_brains[0]
                fallback_text = (
                    f"[Perspective: @{b.name}]\n"
                    f"*Angle: {b.angle}*\n\n"
                    f"{fallback_text}\n\n"
                    f"**Methodological Steps:**\n{b.method}"
                )
            return {
                "ok": True,
                "tier": "local_fallback",
                "route_reason": f"cloud_unavailable_{err_msg[:30]}",
                "content": f"[NearDesk Edge Operator]\n{fallback_text}\n\n*(Note: Cloud reasoning was skipped: {err_msg})*",
                "tool_executions": [],
            }

        # The agent loop. The model may call tools; it then needs to SEE their results to
        # answer. Bounded, and it stops the moment an action needs the operator's approval:
        # nothing risky runs until a human says so.
        cloud_result = res["result"]
        tool_executions = []
        metering = dict(res.get("metering", {}) or {})
        account_budget = res.get("account_budget")
        convo = list(full_messages)
        stopped_for = None
        steps = 0
        while True:
            message_obj = cloud_result["choices"][0].get("message", {})
            content = message_obj.get("content", "") or ""
            tool_calls = message_obj.get("tool_calls") or []
            if not tool_calls:
                break
            if steps >= max_steps:
                stopped_for = "step_limit"
                break
            steps += 1
            convo.append({"role": "assistant", "content": content, "tool_calls": tool_calls})
            needs_approval = False
            for index, tc in enumerate(tool_calls):
                fn_name = tc.get("function", {}).get("name")
                args_raw = tc.get("function", {}).get("arguments", "{}")
                args_invalid = False
                try:
                    args = json.loads(args_raw)
                except Exception:
                    args, args_invalid = {}, True
                emit("tool", name=fn_name, arguments=args)
                if args_invalid:
                    # Usually a long argument (a whole file) cut off by the output limit. Say so, so the model can retry smaller.
                    tool_output = {"ok": False, "error": "Your tool call arguments were not valid JSON (probably cut off because they were too long). Retry with a much shorter payload: for a long file, write it in parts with append=true."}
                else:
                    tool_output = await dispatch_tool(fn_name, args, session_token, session_id)
                emit("tool_result", name=fn_name, ok=not (isinstance(tool_output, dict) and tool_output.get("error")), approval=bool(isinstance(tool_output, dict) and tool_output.get("requires_approval")))
                tool_executions.append({"tool": fn_name, "arguments": args, "output": tool_output})
                convo.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id") or f"call_{steps}_{index}",
                    "content": json.dumps(tool_output, default=str)[:6000],
                })
                if isinstance(tool_output, dict) and tool_output.get("requires_approval"):
                    needs_approval = True
            if needs_approval:
                stopped_for = "awaiting_approval"
                break
            # Long agent runs re-send the whole conversation every step. Old tool results (pages, listings) have
            # done their job by then: keep only a short head of each so the prompt does not balloon.
            tool_idx = [i for i, m in enumerate(convo) if m.get("role") == "tool"]
            for i in tool_idx[:-len(tool_calls) * 2 or None] if len(tool_idx) > len(tool_calls) * 2 else []:
                if len(convo[i]["content"]) > 700:
                    convo[i] = {**convo[i], "content": convo[i]["content"][:700] + " ...[older result shortened]"}
            emit("thinking", tier=chosen_tier, step=steps)
            nxt = await _complete(chosen_tier, convo)
            if not nxt["ok"]:
                # The follow-up could not run (credit used up, cloud hiccup). Keep what the tools produced.
                stopped_for = (nxt.get("error") or {}).get("code") or "followup_failed"
                break
            cloud_result = nxt["result"]
            account_budget = nxt.get("account_budget") or account_budget
            for key in ("prompt_tokens", "completion_tokens", "cost_usd"):
                metering[key] = (metering.get(key) or 0) + ((nxt.get("metering") or {}).get(key) or 0)

        content = content.strip()
        if not content:
            content = self._format_tool_results_summary(tool_executions)
        if stopped_for == "awaiting_approval" and not any(t.get("tool") == "near_swap_prepare" for t in tool_executions):
            content = (content + "\n\n" if content else "") + "This needs your approval before it runs. Review it in the approvals panel."
        elif stopped_for in REFUSAL_CODES:
            content = (content + "\n\n" if content else "") + "(I could not continue: this account has no AI budget left for another step.)"

        return {
            "ok": True,
            "account_budget": account_budget,
            "tier": chosen_tier,
            "route": "near_cloud",
            "model": res.get("model") or cloud_result.get("model"),
            "fallback_from": fallback_from,
            "route_reason": route_reason,
            "content": content,
            "tool_executions": tool_executions,
            "agent_steps": steps,
            "stopped_for": stopped_for,
            "metering": metering,
        }

    async def _handle_local_fast(self, prompt: str, session_token: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Handles telemetry, budget, derivation and quotes locally without spending tokens."""
        lower = prompt.lower()

        # Telemetry
        if any(w in lower for w in ["metrics", "cpu", "gpu", "ram", "temp", "hardware"]):
            metrics = telemetry_collector.get_metrics()
            g = metrics['gpu']
            _fmt = lambda v, unit: 'not available on this board' if v is None else f'{v}{unit}'
            content = (
                f"### NearDesk Hardware Telemetry\n\n"
                f"- **Node:** `{metrics['board_type']}`\n"
                f"- **CPU Load:** `{metrics['cpu_percent']}%`\n"
                f"- **RAM:** `{metrics['memory']['used_mb']} MB / {metrics['memory']['total_mb']} MB ({metrics['memory']['percent']}%)`\n"
                f"- **GPU / NPU:** `{g['device'] or 'not detected'}` ({_fmt(g['load_percent'], '%')})\n"
                f"- **Temperature:** `{_fmt(g['temperature_c'], ' °C')}` | **Power:** `{_fmt(g['power_watts'], ' W')}`  (source: {g['source']})"
            )
            return {"content": content, "tools": [{"tool": "get_board_metrics", "output": metrics}]}

        # Budget
        if any(w in lower for w in ["budget", "spent", "balance", "cost", "token"]):
            b = await cloud_gateway.budget(session_token)
            if not b:
                return None  # the cloud ledger could not be read: no invented numbers
            content = (
                f"### NearDesk AI Cloud Budget Status\n\n"
                f"- **Ceiling Limit:** `${b['max_budget_usd']:.2f} USD`\n"
                f"- **Total Spent:** `${b['total_spent_usd']:.4f} USD` ({b['percent_used']}%)\n"
                f"- **Remaining:** `${b['remaining_budget_usd']:.4f} USD`\n"
                f"- **Total Cloud Calls:** `{b['total_calls']}`\n"
                f"- **Tokens Processed:** `{b['total_prompt_tokens'] + b['total_completion_tokens']}`"
            )
            return {"content": content, "tools": [{"tool": "near_budget_status", "output": b}]}

        # Chain Signatures (Derive Address)
        if any(w in lower for w in ["derive", "solana address", "ethereum address", "bitcoin address", "btc address"]):
            chain = "ethereum"
            if "solana" in lower or "sol" in lower:
                chain = "solana"
            elif "bitcoin" in lower or "btc" in lower:
                chain = "bitcoin"
            elif "base" in lower:
                chain = "base"
            
            res = await chain_signatures.derive_address(chain=chain, derivation_path="1")
            if res.get("error"):
                return {"content": f"I could not derive that address: {res['error']}", "tools": [{"tool": "near_derive_address", "output": res}]}
            content = (
                "### NEAR Chain Signatures Derived Address\n\n"
                f"- **Foreign Network:** `{res['chain'].upper()}`\n"
                f"- **Derived Address:** `{res['derived_address']}`\n"
                f"- **Controlled by NEAR account:** `{res['near_account']}` (this board)\n"
                f"- **Derivation Path:** `{res['derivation_path']}`\n"
                f"- **MPC Contract:** `{res['mpc_contract']}`\n\n"
                "The key behind this address is derived by the NEAR MPC network for this board's account; only this account can ask it to sign."
            )
            return {"content": content, "tools": [{"tool": "near_derive_address", "output": res}]}

        # Intents quote: answered here only when the message names an amount and both assets ("quote 2.5 SOL to NEAR");
        # anything vaguer goes to the model, which can ask or use the swap tools. Never a quote for something the
        # operator did not ask.
        if any(w in lower for w in ["quote", "swap rate", "swap 1", "swap sol", "swap near"]):
            import re as _re

            m = _re.search(r"(\d+(?:[.,]\d+)?)\s*([A-Za-z][A-Za-z0-9_]*(?:@[a-z]+)?)\s*(?:to|->|→|into|a|en)\s*([A-Za-z][A-Za-z0-9_]*(?:@[a-z]+)?)", prompt)
            if not m:
                return None
            amount, asset_in, asset_out = m.group(1).replace(",", "."), m.group(2), m.group(3)
            # a recipient on the destination chain, when the operator gave one (0x address, or "recipient <address>")
            rm = _re.search(r"(0x[0-9a-fA-F]{40})", prompt) or _re.search(r"recipient[:\s]+([A-Za-z0-9._-]{20,})", prompt, _re.I)
            recipient = rm.group(1) if rm else ""
            try:
                q = await near_intents.get_quote(asset_in, asset_out, amount, recipient=recipient or None)
            except IntentsError as exc:
                content = (
                    "### Swap quote\n\n"
                    "- **Status:** the solver network did not answer\n"
                    f"- **Reason:** {exc}\n\n"
                    "No price is shown because none could be read from the 1Click solver network."
                )
                return {
                    "content": content,
                    "tools": [{"tool": "near_intent_quote", "output": {"ok": False, "error": str(exc)}}],
                }

            def num(value, places=6):
                try:
                    return f"{float(value):,.{places}f}".rstrip("0").rstrip(".")
                except (TypeError, ValueError):
                    return str(value)

            content = (
                f"### Swap quote: {num(q['amount_in'])} {q['asset_in']} to {q['asset_out']}\n\n"
                f"- **You pay:** `{num(q['amount_in'])} {q['asset_in']}` on {q['chain_in']}\n"
                f"- **You receive:** `about {num(q['amount_out'])} {q['asset_out']}` on {q['chain_out']}\n"
                f"- **Guaranteed minimum:** `{num(q['min_amount_out'])} {q['asset_out']}`\n"
                f"- **Value:** `${num(q.get('amount_out_usd'), 2)}`\n"
                f"- **Settles in:** about {q.get('time_estimate')} seconds\n"
                f"- **Quote:** `{str(q.get('quote_id'))[:8]}`\n\n"
                "Nothing has moved. Ask me to prepare it and it goes to the approval card for you to authorize."
            )
            output = {**q, "request": {"asset_in": asset_in, "asset_out": asset_out, "amount_in": amount, "recipient": recipient}}
            return {"content": content, "tools": [{"tool": "near_intent_quote", "output": output}]}

        return None

    def _generate_fallback_response(self, prompt: str) -> str:
        return f"Acknowledged operator request: '{prompt}'. Executing edge-native routines without cloud token consumption."

    def _format_tool_results_summary(self, tool_executions: List[Dict[str, Any]]) -> str:
        if not tool_executions:
            return "Command processed."
        summaries = []
        for te in tool_executions:
            out = te.get("output")
            if te.get("tool") == "near_swap_prepare" and isinstance(out, dict):
                if out.get("approval_id"):
                    summaries.append("Prepared the swap. It waits for your authorization in the card below.")
                else:
                    summaries.append(f"I could not prepare the swap: {out.get('error') or 'the solver network refused it'}.")
                continue
            summaries.append(f"Executed tool `{te['tool']}` with result: `{str(out)[:120]}...`")
        return "\n".join(summaries)

chat_engine = ChatEngine()
