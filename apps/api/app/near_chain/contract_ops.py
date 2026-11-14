"""
Real NEAR contract operations, in pure Python.

The desk already builds, signs and broadcasts NEAR transactions by hand
(`app.near_chain.onchain`). This module adds the two operations the hardware
registry needs:

  - deploy a contract (optionally creating its account first),
  - call a method on a contract.

Nothing here is simulated: every function returns the receipt the chain
gave us, or an honest error.
"""

import base64
import hashlib
import json
import logging
import struct
from typing import Any, Dict, Optional

import httpx

from app.near_chain.onchain import post_rpc

logger = logging.getLogger("neardesk.contract")

# 30 TGas is enough for a storage write and leaves room for the receipt.
DEFAULT_GAS = 30_000_000_000_000

# Storage staking: 1e-5 NEAR (10^19 yocto) per byte of contract code.
# A receipt that cannot pay for the code is reverted as a whole, so the
# account creation would disappear with it.
STORAGE_COST_PER_BYTE = 10 ** 19
# Margin on top of the exact storage cost, for the account's own state.
BALANCE_MARGIN_YOCTO = 10 ** 23  # 0.1 NEAR


def storage_cost_for_code(code_bytes: int) -> int:
    """YoctoNEAR needed to store a contract of that size."""
    return code_bytes * STORAGE_COST_PER_BYTE


def initial_balance_for_code(code_bytes: int) -> int:
    """How much to transfer to a fresh account that will host the contract."""
    return storage_cost_for_code(code_bytes) + BALANCE_MARGIN_YOCTO

# Action enum of the NEAR transaction format (near-primitives 0.38).
#   CreateAccount = 0, DeployContract = 1, FunctionCall = 2, Transfer = 3,
#   Stake = 4, AddKey = 5, DeleteKey = 6, DeleteAccount = 7, Delegate = 8
#
# Note the trap: `Stake` sits at 4, so an AddKey serialized with the old
# "AddKey = 4" memory is read by the node as a stake (u128 + public key) and
# the whole transaction is rejected with "unknown KeyTag".
ACTION_CREATE_ACCOUNT = 0
ACTION_DEPLOY_CONTRACT = 1
ACTION_FUNCTION_CALL = 2
ACTION_TRANSFER = 3
ACTION_STAKE = 4
ACTION_ADD_KEY = 5
ACTION_DELETE_KEY = 6
ACTION_DELETE_ACCOUNT = 7

# AccessKeyPermission enum (near-primitives-core 0.38).
#   FunctionCall = 0, FullAccess = 1, GasKeyFunctionCall = 2, GasKeyFullAccess = 3
ACCESS_KEY_PERMISSION_FUNCTION_CALL = 0
ACCESS_KEY_PERMISSION_FULL_ACCESS = 1


def serialize_public_key(pub_bytes: bytes) -> bytes:
    """PublicKey: curve tag (0 = Ed25519) + the 32 raw key bytes."""
    return b"\x00" + pub_bytes


def serialize_create_account_action() -> bytes:
    """Action::CreateAccount (no arguments)."""
    return bytes([ACTION_CREATE_ACCOUNT])


def serialize_deploy_contract_action(code: bytes) -> bytes:
    """Action::DeployContract (the wasm bytes as a borsh byte vector)."""
    return (
        bytes([ACTION_DEPLOY_CONTRACT])
        + len(code).to_bytes(4, "little")
        + code
    )


def _serialize_access_key_permission_full_access() -> bytes:
    """AccessKeyPermission::FullAccess = 1 (FunctionCall is 0)."""
    return bytes([ACCESS_KEY_PERMISSION_FULL_ACCESS])


def _serialize_function_call_permission(
    allowance: Optional[int], receiver_id: str, method_names: Optional[list]
) -> bytes:
    """
    AccessKeyPermission::FunctionCall (0) + FunctionCallPermission.

    `None` allowance means "no allowance", which borsh encodes as a single
    zero byte, followed by the receiver id and the list of method names.
    """
    res = bytearray()
    res.append(ACCESS_KEY_PERMISSION_FUNCTION_CALL)
    if allowance is None:
        res.append(0)  # Option::None
    else:
        res.append(1)
        res.extend(allowance.to_bytes(16, "little"))
    res.extend(len(receiver_id).to_bytes(4, "little"))
    res.extend(receiver_id.encode("utf-8"))
    res.extend(len(method_names or []).to_bytes(4, "little"))
    for name in method_names or []:
        res.extend(len(name.encode("utf-8")).to_bytes(4, "little"))
        res.extend(name.encode("utf-8"))
    return bytes(res)


def serialize_add_key_action(
    pub_bytes: bytes,
    permission: bytes,
    access_key_nonce: int = 0,
) -> bytes:
    """
    Action::AddKey (5) = public key + AccessKey { nonce: u64, permission }.

    The u64 nonce of the access key is mandatory: without it the transaction
    is misaligned and the node refuses to decode it.
    """
    out = bytearray()
    out.append(ACTION_ADD_KEY)
    out.extend(serialize_public_key(pub_bytes))
    out.extend(struct.pack("<Q", access_key_nonce))
    out.extend(permission)
    return bytes(out)


def _failure_text(failure: Any) -> str:
    """The human readable reason of a failed receipt (a contract panic message when there is one)."""
    try:
        kind = failure["ActionError"]["kind"]
        execution = kind["FunctionCallError"]["ExecutionError"]
        return str(execution)[:300]
    except Exception:
        return json.dumps(failure, default=str)[:300]


async def _sign_and_broadcast(
    client,
    receiver_id: str,
    actions: bytes,
    action_count: int,
) -> Dict[str, Any]:
    """
    Build, sign and broadcast a transaction.

    `client` is the `NearOnChainClient` instance: it holds the key, the
    account id and the RPC url.
    """
    pub_bytes = client.pub_key.public_bytes_raw()

    key_info = await client.get_access_key(client.account_id, pub_bytes)
    if not key_info:
        return {
            "ok": False,
            "error": f"Could not read the access key nonce of {client.account_id}.",
        }

    block_hash = await client.get_latest_block_hash()
    if not block_hash:
        return {"ok": False, "error": "Could not read the latest block hash."}

    nonce = int(key_info.get("nonce", 0)) + 1

    tx_body = bytearray()
    tx_body.extend(client.serialize_string(client.account_id))
    tx_body.extend(client.serialize_public_key(pub_bytes))
    tx_body.extend(struct.pack("<Q", nonce))
    tx_body.extend(client.serialize_string(receiver_id))
    tx_body.extend(block_hash)
    tx_body.extend(struct.pack("<I", action_count))
    tx_body.extend(actions)

    signature = client.priv_key.sign(hashlib.sha256(tx_body).digest())
    signed_tx = bytearray(tx_body)
    signed_tx.append(0)  # Ed25519
    signed_tx.extend(signature)

    payload = {
        "jsonrpc": "2.0",
        "id": "neardesk-contract-tx",
        "method": "broadcast_tx_commit",
        "params": [base64.b64encode(bytes(signed_tx)).decode("ascii")],
    }

    try:
        async with httpx.AsyncClient(timeout=40.0) as http:
            res = await http.post(client.rpc_url, json=payload)
            data = res.json()
    except Exception as exc:  # pragma: no cover - network failure
        logger.error(f"Contract transaction could not be broadcast: {exc}")
        return {"ok": False, "error": str(exc)}

    error = data.get("error")
    if error:
        logger.error(f"Contract transaction rejected: {error}")
        return {"ok": False, "error": error}

    result = data.get("result") or {}
    transaction = result.get("transaction") or {}

    # A transaction can be accepted by the chain while the contract call INSIDE it fails (a panic in
    # the contract): that failure is in the receipts' outcomes, not in the transaction's own status.
    # Reading only the first would report a rejected registration as a success.
    failure = None
    status = result.get("status")
    if isinstance(status, dict) and status.get("Failure"):
        failure = status["Failure"]
    for entry in result.get("receipts_outcome") or []:
        outcome_body = entry.get("outcome") or {}
        for log_line in outcome_body.get("logs") or []:
            logger.info(f"[contract] {log_line}")
        entry_status = outcome_body.get("status")
        if isinstance(entry_status, dict) and entry_status.get("Failure") and failure is None:
            failure = entry_status["Failure"]
    outcome = "failure" if failure else "success"
    error_text = None
    if failure:
        error_text = _failure_text(failure)
        logger.error(f"[contract] failure: {error_text}")

    base_exp = (
        "https://nearblocks.io"
        if getattr(client, "network", "testnet") == "mainnet"
        else "https://testnet.nearblocks.io"
    )
    tx_hash = transaction.get("hash", "")

    return {
        "ok": outcome == "success",
        "outcome": outcome,
        "error": error_text,
        "tx_hash": tx_hash,
        "explorer_url": f"{base_exp}/txns/{tx_hash}" if tx_hash else "",
        "account_id": client.account_id,
        "receiver_id": receiver_id,
        "receipt": result,
    }


async def read_contract(
    rpc_url: str,
    contract_id: str,
    method_name: str,
    args: Optional[Dict[str, Any]] = None,
    finality: str = "final",
) -> Dict[str, Any]:
    """
    Read a view method of the contract (no transaction, no gas).

    This is what the web app uses: a public RPC and the contract account id,
    with no server in between.
    """
    args_bytes = json.dumps(args or {}, separators=(",", ":")).encode("utf-8")
    payload = {
        "jsonrpc": "2.0",
        "id": "neardesk-contract-view",
        "method": "query",
        "params": {
            "request_type": "call_function",
            "account_id": contract_id,
            "method_name": method_name,
            "args_base64": base64.b64encode(args_bytes).decode("ascii"),
            "finality": finality,
        },
    }

    data = await post_rpc(rpc_url, payload, timeout=20.0)
    if data is None:
        logger.error("Contract view call failed: the RPC could not be read")
        return {"ok": False, "error": "The NEAR RPC could not be read."}
    error = data.get("error")
    if error:
        logger.error(f"Contract view call rejected: {error}")
        return {"ok": False, "error": error}

    result = data.get("result") or {}

    # A trapped contract is reported inside the result, not as an RPC error.
    contract_error = result.get("error")
    if contract_error:
        logger.error(f"Contract view call failed: {contract_error}")
        return {"ok": False, "error": contract_error}

    raw = result.get("result") or []
    decoded = b""
    if raw:
        try:
            first = raw[0]
            if isinstance(first, int):
                # Some nodes answer with the raw bytes instead of base64.
                decoded = bytes(bytearray(raw))
            else:
                decoded = base64.b64decode(first)
        except Exception:
            decoded = b""

    return {
        "ok": True,
        "bytes": decoded,
        "json": _decode_json(decoded),
        "logs": result.get("logs") or [],
    }


def _decode_json(raw: bytes) -> Any:
    """The contract answers with JSON bytes."""
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return None


async def call_contract(
    client,
    contract_id: str,
    method_name: str,
    args: Dict[str, Any],
    gas: int = DEFAULT_GAS,
    deposit_yocto: int = 0,
) -> Dict[str, Any]:
    """Call a method on a contract and wait for the receipt."""
    args_bytes = json.dumps(args, separators=(",", ":")).encode("utf-8")
    action = client.serialize_function_call_action(
        method_name, args_bytes, gas, deposit_yocto
    )
    return await _sign_and_broadcast(client, contract_id, action, 1)


async def deploy_contract(
    client, contract_id: str, wasm_bytes: bytes
) -> Dict[str, Any]:
    """Deploy a contract to an account that already exists."""
    action = serialize_deploy_contract_action(wasm_bytes)
    return await _sign_and_broadcast(client, contract_id, action, 1)


async def create_account_and_deploy(
    client,
    account_id: str,
    keys: list,
    wasm_bytes: bytes,
    initial_balance_yocto: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Create an account and deploy the contract into it.

    The actions are the standard "deploy to a fresh account" set: CreateAccount,
    Transfer (the initial balance), one AddKey per key and DeployContract.

    `keys` is a list of (public key bytes, permission bytes) tuples. The
    permission bytes come from the serializers above, so the caller decides
    which key gets full access and which one is restricted to the registry.

    The transferred amount covers the storage staking of the contract code:
    if the receipt cannot pay for it, the whole receipt (and the account) is
    reverted.
    """
    if initial_balance_yocto is None:
        initial_balance_yocto = initial_balance_for_code(len(wasm_bytes))

    actions = bytearray()

    actions.extend(serialize_create_account_action())

    actions.extend(client.serialize_transfer_action(initial_balance_yocto))

    for pub_bytes, permission in keys:
        actions.extend(serialize_add_key_action(pub_bytes, permission))

    actions.extend(serialize_deploy_contract_action(wasm_bytes))

    return await _sign_and_broadcast(client, account_id, bytes(actions), 3 + len(keys))
