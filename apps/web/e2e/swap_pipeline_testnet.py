"""
Runs INSIDE a board's Python environment (docker exec ... python this_file). It exercises the exact code that signs
a swap deposit (near_chain.swap_exec.send_token_deposit) against real NEAR TESTNET with a real wrapped-NEAR token,
so the signing, nonce, gas, receiver registration and receipt parsing are proven before any mainnet money is used.
It prints one JSON line per step.
"""
import asyncio
import json
import secrets
import sys

from app.near_chain.contract_ops import _sign_and_broadcast
from app.near_chain.onchain import near_onchain
from app.near_chain.swap_exec import BoardWallet, _view_json, send_token_deposit, storage_needed

TOKEN = "wrap.testnet"
YOCTO = 10**24


def out(step, **kw):
    print(json.dumps({"step": step, **kw}), flush=True)


async def main() -> int:
    w = BoardWallet("testnet")
    out("wallet", account=w.account_id)

    # 1. the board's own testnet account gets a little NEAR from the relayer (testnet funds, no value)
    funded = await _sign_and_broadcast(near_onchain, w.account_id, near_onchain.serialize_transfer_action(int(0.6 * YOCTO)), 1)
    out("fund_board_account", ok=funded.get("ok"), tx=funded.get("tx_hash"), error=str(funded.get("error"))[:120] if not funded.get("ok") else None)
    if not funded.get("ok"):
        return 1

    # 2. wrap some NEAR so the board holds a real token (registering itself with the token contract first)
    reg = await _sign_and_broadcast(w, TOKEN, w.serialize_function_call_action("storage_deposit", json.dumps({"registration_only": True}).encode(), 30_000_000_000_000, 1_250_000_000_000_000_000_000), 1)
    out("register_board_with_token", ok=reg.get("ok"), error=str(reg.get("error"))[:120] if not reg.get("ok") else None)
    wrapped = await _sign_and_broadcast(w, TOKEN, w.serialize_function_call_action("near_deposit", b"{}", 30_000_000_000_000, int(0.2 * YOCTO)), 1)
    out("wrap_near", ok=wrapped.get("ok"), tx=wrapped.get("tx_hash"), error=str(wrapped.get("error"))[:120] if not wrapped.get("ok") else None)
    held = await _view_json(w, TOKEN, "ft_balance_of", {"account_id": w.account_id})
    out("board_token_balance", balance=held)

    # 3. a fresh 1Click-style deposit address (a new implicit account, NOT registered with the token)
    receiver = secrets.token_hex(32)
    need = await storage_needed(w, TOKEN, receiver)
    out("receiver_unregistered", receiver=receiver[:16], storage_needed_near=need / YOCTO)
    amount = str(int(0.05 * YOCTO))
    first = await send_token_deposit(w, TOKEN, receiver, amount)
    out("deposit_with_registration", ok=first.get("ok"), registered_receiver=first.get("registered_receiver"), tx=first.get("tx_hash"), error=str(first.get("error"))[:200] if not first.get("ok") else None)
    got = await _view_json(w, TOKEN, "ft_balance_of", {"account_id": receiver})
    out("receiver_balance", balance=got, expected=amount, matches=got == amount)

    # 4. the same receiver again: now registered, so no extra storage is added
    second = await send_token_deposit(w, TOKEN, receiver, amount)
    out("deposit_to_registered", ok=second.get("ok"), registered_receiver=second.get("registered_receiver"), error=str(second.get("error"))[:200] if not second.get("ok") else None)
    got2 = await _view_json(w, TOKEN, "ft_balance_of", {"account_id": receiver})
    out("receiver_balance_after_two", balance=got2, matches=got2 == str(2 * int(amount)))

    # 5. what happens WITHOUT the registration step (the mistake this code prevents): a bare ft_transfer to a fresh address
    other = secrets.token_hex(32)
    bare = await _sign_and_broadcast(w, TOKEN, w.serialize_function_call_action("ft_transfer", json.dumps({"receiver_id": other, "amount": amount}).encode(), 30_000_000_000_000, 1), 1)
    out("bare_ft_transfer_to_unregistered", ok=bare.get("ok"), error=str(bare.get("error"))[:160])
    return 0 if (first.get("ok") and got == amount and second.get("ok") and not bare.get("ok")) else 2


sys.exit(asyncio.run(main()))
