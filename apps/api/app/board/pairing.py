import json
import logging
import time
import base64
from pathlib import Path
from typing import Dict, Any, List, Optional
import httpx
from app.config import settings
from app.board import identity

logger = logging.getLogger("neardesk.pairing")

PAIRING_FILE = settings.DATA_DIR / "pairing_state.json"
# Per-operator hardware registry.
# { "<near_account_id>": [ { board_id, hardware_type, endpoint, ... } ] }
REGISTRY_FILE = settings.DATA_DIR / "fleet_registry.json"

KNOWN_TARGETS = [
    {"type": "usb_gadget", "url": "http://192.168.55.1:8800", "label": "Jetson USB Gadget Link"},
    {"type": "local_node", "url": "http://127.0.0.1:8000", "label": "Jetson Nano (Docker emulator)"}
]

class BoardPairingManager:
    """Manages discovery, USB/LAN pairing, and initial onboarding of Jetson hardware to NEAR."""

    def __init__(self):
        self._ensure_pairing_file()

    def _ensure_pairing_file(self):
        if not PAIRING_FILE.exists():
            initial_state = {
                # The station starts unassigned: the first verified operator
                # claims it. No hardcoded owner, no fake hardware. The board
                # identifies itself with its own serial.
                "paired": False,
                "board_id": identity.board_id(),
                "hardware_type": identity.HARDWARE_TYPE,
                "ip_address": "127.0.0.1",
                "connection_type": identity.CONNECTION_TYPE,
                "near_owner": "",
                "authorized_operators": [],
                "paired_at": None,
                "status": "unassigned"
            }
            PAIRING_FILE.write_text(json.dumps(initial_state, indent=2), encoding="utf-8")

    # -------------------------------------------------------------
    # Per-operator hardware registry
    # -------------------------------------------------------------

    def _read_registry(self) -> Dict[str, List[Dict[str, Any]]]:
        try:
            data = json.loads(REGISTRY_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _write_registry(self, registry: Dict[str, List[Dict[str, Any]]]) -> None:
        REGISTRY_FILE.write_text(json.dumps(registry, indent=2), encoding="utf-8")

    def get_registry(self, account_id: str) -> List[Dict[str, Any]]:
        """Hardware assigned to this operator. Empty means: nothing paired yet."""
        if not account_id:
            return []
        entries = self._read_registry().get(account_id.lower(), [])
        return entries if isinstance(entries, list) else []

    def find_board_owner(self, board_id: str) -> Optional[str]:
        """Which operator already holds this board, if any."""
        for owner, boards in self._read_registry().items():
            for entry in boards:
                if entry.get("board_id") == board_id:
                    return owner
        return None

    def register_board(
        self,
        account_id: str,
        board_id: str,
        hardware_type: str,
        endpoint: str,
        connection_type: str,
    ) -> Dict[str, Any]:
        """
        Add or refresh a board in the operator's registry.

        The entry carries a *signed declaration*: the station signs the
        hardware statement with its own Ed25519 key. Because that key is an
        on-chain access key of the station account, anybody can verify the
        declaration against NEAR without trusting this server.

        The declaration is signed, not yet anchored in a registry contract:
        `on_chain_registration` says which of the two it is.
        """
        registry = self._read_registry()
        key = (account_id or "").lower()
        if not key:
            raise ValueError("An account id is required to register hardware.")

        boards = registry.get(key, [])
        entry = {
            "board_id": board_id,
            "hardware_type": hardware_type,
            "endpoint": endpoint,
            "connection_type": connection_type,
            "paired_at": time.time(),
            "owner": account_id,
        }
        entry.update(self._sign_declaration(entry))

        replaced = False
        for idx, existing in enumerate(boards):
            if existing.get("board_id") == board_id:
                boards[idx] = {**existing, **entry, "paired_at": existing.get("paired_at", entry["paired_at"])}
                replaced = True
                break
        if not replaced:
            boards.append(entry)
        registry[key] = boards
        self._write_registry(registry)
        logger.info(f"HARDWARE REGISTERED: {board_id} -> {account_id}")
        return entry

    def _sign_declaration(self, entry: Dict[str, Any]) -> Dict[str, Any]:
        """
        Sign the hardware declaration with the station key.

        Nothing here is a mock: the signature is verifiable with the station's
        public key, and that key's ownership is verifiable on NEAR.
        """
        try:
            from app.board.keys import board_key
        except Exception as exc:  # pragma: no cover - key material unavailable
            logger.warning(f"Cannot sign hardware declaration: {exc}")
            return {"on_chain_registration": "unsigned"}

        declaration = {
            "kind": "neardesk.hardware.declaration.v1",
            "board_id": entry["board_id"],
            "hardware_type": entry["hardware_type"],
            "endpoint": entry["endpoint"],
            "owner": entry["owner"],
            "board_pubkey": board_key.public_b58,
            "board_account": board_key.account_id,
            "board_did": board_key.did,
            "network": settings.NEAR_NETWORK,
            "issued_at": int(time.time()),
        }
        message = json.dumps(declaration, sort_keys=True, separators=(",", ":")).encode("utf-8")
        signature = board_key.sign(message)
        pub_b58 = board_key.public_b58
        return {
            "declaration": declaration,
            "declaration_signature": base64.b64encode(signature).decode("ascii"),
            "declaration_pubkey": pub_b58,
            # Signed by the station key, verifiable on chain. NOT yet anchored
            # in a registry contract: that part is still pending.
            "on_chain_registration": "signed_pending_anchor",
        }

    def verify_declaration(self, entry: Dict[str, Any]) -> bool:
        """Check the station signature over a registry entry."""
        declaration = entry.get("declaration")
        signature_b64 = entry.get("declaration_signature")
        pub_b58 = entry.get("declaration_pubkey")
        if not (declaration and signature_b64 and pub_b58):
            return False
        try:
            from app.near_chain.onchain import b58decode
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
            from cryptography.exceptions import InvalidSignature

            message = json.dumps(
                declaration, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
            pub_raw = b58decode(pub_b58.replace("ed25519:", ""))
            verifier = Ed25519PublicKey.from_public_bytes(pub_raw)
            verifier.verify(base64.b64decode(signature_b64), message)
            return True
        except (InvalidSignature, Exception):
            return False

    def get_status(self) -> Dict[str, Any]:
        try:
            return json.loads(PAIRING_FILE.read_text(encoding="utf-8"))
        except Exception:
            self._ensure_pairing_file()
            return json.loads(PAIRING_FILE.read_text(encoding="utf-8"))

    async def discover_nodes(self) -> List[Dict[str, Any]]:
        """Scan standard Jetson USB-C and emulator endpoints."""
        discovered = []

        async with httpx.AsyncClient(timeout=1.5) as client:
            for target in KNOWN_TARGETS:
                url = target["url"]
                try:
                    res = await client.get(f"{url}/v1/health")
                    if res.status_code == 200:
                        data = res.json()
                        discovered.append({
                            "label": target["label"],
                            "url": url,
                            "type": target["type"],
                            "reachable": True,
                            "detected_hardware": data.get("board_type", "NVIDIA Jetson Platform"),
                            "status": "online"
                        })
                    else:
                        discovered.append({
                            "label": target["label"],
                            "url": url,
                            "type": target["type"],
                            "reachable": False,
                            "status": f"HTTP {res.status_code}"
                        })
                except Exception:
                    discovered.append({
                        "label": target["label"],
                        "url": url,
                        "type": target["type"],
                        "reachable": False,
                        "status": "unreachable_offline"
                    })

        return discovered

    def release_ownership(self) -> None:
        """Back to the factory state: no owner, no operators. Used when the board is unlinked."""
        try:
            PAIRING_FILE.unlink()
        except FileNotFoundError:
            pass
        # The registry remembers which operator enrolled this serial and refuses everyone else:
        # a factory reset must forget it too, or the next owner is locked out of their own board.
        serial = identity.board_id()
        registry = self._read_registry()
        for account in list(registry):
            kept = [entry for entry in registry[account] if entry.get("board_id") != serial]
            if kept:
                registry[account] = kept
            else:
                del registry[account]
        self._write_registry(registry)
        self._ensure_pairing_file()
        logger.info("BOARD RELEASED: ownership and registry entries cleared, the board is unassigned again")

    def claim_board(
        self,
        board_id: str,
        ip_address: str,
        near_account: str,
        register_hardware: bool = True,
    ) -> Dict[str, Any]:
        """
        Complete pairing ceremony binding a physical Jetson to the NEAR account.

        register_hardware=True also records the board in the operator's hardware
        registry (the pair ceremony). It is False when the node itself is
        merely claimed as the station owner: owning the station is not the
        same as having paired a Jetson.
        """
        new_state = {
            "paired": True,
            "board_id": board_id,
            "hardware_type": identity.HARDWARE_TYPE,
            "ip_address": ip_address,
            "connection_type": "USB-C Gadget Link (192.168.55.1)" if "192.168.55.1" in ip_address else "LAN / Direct Link",
            "near_owner": near_account,
            "authorized_operators": [near_account],
            "paired_at": time.time(),
            "status": "ready"
        }
        PAIRING_FILE.write_text(json.dumps(new_state, indent=2), encoding="utf-8")
        if register_hardware:
            try:
                self.register_board(
                    account_id=near_account,
                    board_id=board_id,
                    hardware_type=new_state["hardware_type"],
                    endpoint=ip_address,
                    connection_type=new_state["connection_type"],
                )
            except ValueError:
                logger.warning("BOARD PAIRED without a registry entry (no account id)")
        logger.info(f"BOARD PAIRED: {board_id} claimed by NEAR account {near_account}")
        return new_state

pairing_manager = BoardPairingManager()
