"""
NEAR Chain Signatures: the foreign-chain addresses a NEAR account controls.

The MPC signer contract derives a key for every (account, path). Its `derived_public_key` view returns that
key, and the address on the foreign chain is a plain encoding of it. So the address shown here is the one the
network can really sign for, for that account, and nobody else can. It is NOT a hash of the account name:
funds sent to a made-up address would be lost, so when the contract cannot be read this reports an error
instead of inventing one.

Domains of the contract: 0 = secp256k1 (Ethereum, Base, Bitcoin ...), 1 = Ed25519 (Solana).
"""

import base64
import json
import logging
from typing import Any, Dict, Optional, Tuple

from app.board.keys import board_key
from app.config import settings
from app.near_chain import addresses
from app.near_chain.onchain import post_rpc

logger = logging.getLogger("neardesk.chain_signatures")

_EVM = {"ethereum", "eth", "base", "arbitrum", "polygon"}
_BTC = {"bitcoin", "btc"}
_SOL = {"solana", "sol"}


class ChainSignaturesClient:
    """Client for NEAR Chain Signatures (MPC cross-chain key derivation & signing)."""

    def __init__(self) -> None:
        self.rpc_url = settings.NEAR_RPC_URL
        self.contract_id = settings.NEAR_MPC_CONTRACT_ID
        self._cache: Dict[Tuple[str, str, str], Dict[str, Any]] = {}

    @property
    def account_id(self) -> str:
        """The account that calls the signer: this board's own account."""
        return board_key.account_id

    async def _view(self, method: str, args: Optional[Dict[str, Any]] = None) -> Optional[str]:
        payload = {
            "jsonrpc": "2.0", "id": "neardesk-mpc", "method": "query",
            "params": {
                "request_type": "call_function", "finality": "final", "account_id": self.contract_id, "method_name": method,
                "args_base64": base64.b64encode(json.dumps(args or {}).encode()).decode(),
            },
        }
        data = await post_rpc(self.rpc_url, payload)
        result = (data or {}).get("result") or {}
        if "result" not in result:
            return None
        return bytes(result["result"]).decode("utf-8").strip().strip('"')

    async def get_mpc_public_key(self) -> Dict[str, Any]:
        root = await self._view("public_key")
        return {"ok": True, "root_key": root} if root else {"ok": False, "error": "The MPC contract could not be read."}

    async def derive_address(self, chain: str, derivation_path: str = "1", custom_account_id: Optional[str] = None) -> Dict[str, Any]:
        """Address of `chain` controlled by `custom_account_id` (default: this board) at `<chain>-<path>`."""
        chain_lower = chain.lower()
        if chain_lower in _SOL:
            family, canonical, domain = "solana", "solana", 1
        elif chain_lower in _BTC:
            family, canonical, domain = "bitcoin", "bitcoin", 0
        elif chain_lower in _EVM:
            family, canonical, domain = "evm", chain_lower, 0
        else:
            return {"error": f"Unsupported foreign chain '{chain}'. Supported: ethereum, base, arbitrum, bitcoin, solana"}

        account = custom_account_id or self.account_id
        path = f"{canonical}-{derivation_path}"
        key = (account, path, str(domain))
        if key in self._cache:
            return dict(self._cache[key])

        raw = await self._view("derived_public_key", {"path": path, "predecessor": account, "domain_id": domain})
        if not raw or ":" not in raw:
            return {"error": "The NEAR MPC signer could not be reached, so no address was derived. Nothing was made up; try again."}
        scheme, encoded = raw.split(":", 1)
        try:
            pub = addresses.b58decode(encoded)
            if domain == 1:
                if scheme != "ed25519" or len(pub) != 32:
                    raise ValueError("unexpected Ed25519 key")
                address = addresses.solana_address(pub)
                supported = ["SOL", "USDC-SPL"]
            else:
                if scheme != "secp256k1" or len(pub) != 64:
                    raise ValueError("unexpected secp256k1 key")
                if family == "evm":
                    address, supported = addresses.evm_address(pub), ["ETH", "USDC", "USDT", "ARB", "BASE_ETH"]
                else:
                    address, supported = addresses.bitcoin_address(pub, settings.NEAR_NETWORK == "testnet"), ["BTC", "Runes", "Ordinals"]
        except ValueError as exc:
            return {"error": f"The MPC contract returned a key this board cannot encode: {exc}"}

        out = {
            "chain": canonical if family != "evm" else chain_lower,
            "chain_family": family,
            "near_account": account,
            "derivation_path": path,
            "derived_address": address,
            "derived_public_key": raw,
            "mpc_contract": self.contract_id,
            "supported_assets": supported,
            "source": "mpc_contract_view",
        }
        self._cache[key] = out
        return dict(out)

    def cached_address(self, chain: str, derivation_path: str = "1", account: Optional[str] = None) -> Optional[str]:
        """The address if it was already derived (for synchronous callers); never computed from a name."""
        canonical = "solana" if chain.lower() in _SOL else "bitcoin" if chain.lower() in _BTC else chain.lower()
        domain = "1" if canonical == "solana" else "0"
        hit = self._cache.get((account or self.account_id, f"{canonical}-{derivation_path}", domain))
        return hit["derived_address"] if hit else None

    async def create_sign_request(self, chain: str, derivation_path: str, payload_hash_hex: str) -> Dict[str, Any]:
        """
        Prepare an MPC sign transaction payload for the NEAR smart contract.
        Requires approval gate prior to broadcast. (Describes the call; it does not send it.)
        """
        derived = await self.derive_address(chain, derivation_path)
        if derived.get("error"):
            return {"status": "failed", "error": derived["error"]}
        domain_id = 1 if derived["chain_family"] == "solana" else 0
        sign_args = {"request": {"payload_v2": {("Eddsa" if domain_id else "Ecdsa"): payload_hash_hex.removeprefix("0x")}, "path": derived["derivation_path"], "domain_id": domain_id}}
        return {
            "status": "pending_approval",
            "action": "near_chain_signature",
            "target_chain": chain,
            "derivation_path": derived["derivation_path"],
            "derived_address": derived["derived_address"],
            "contract_id": self.contract_id,
            "sign_args": sign_args,
            "required_deposit_yocto": "1",
            "description": f"Request NEAR MPC signature for {chain.upper()} on derived address {derived['derived_address']}",
        }


chain_signatures = ChainSignaturesClient()
