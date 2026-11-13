import asyncio, json
from app.near_chain.onchain import near_onchain
from app.near_chain.contract_ops import _sign_and_broadcast
from app.board.keys import board_key
async def main():
    amt=int(0.06*10**24)
    res=await _sign_and_broadcast(near_onchain, board_key.account_id, near_onchain.serialize_transfer_action(amt), 1)
    print(json.dumps({"ok":res.get("ok"),"tx":res.get("tx_hash"),"sender":near_onchain.account_id,"err":str(res.get("error"))[:120]}))
asyncio.run(main())
