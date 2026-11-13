import base64
import hashlib
import json
import logging
import secrets
import time
import asyncio
from typing import Dict, Any, Optional, Tuple, List
import httpx
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.exceptions import InvalidSignature
from app.near_chain.onchain import b58decode, b58encode
from app.board.pairing import pairing_manager
from app.board import identity
from app.config import settings
from app.auth.session import issue_session_token

logger = logging.getLogger("neardesk.auth")

RPC_TESTNET = "https://rpc.testnet.near.org"
RPC_MAINNET = "https://rpc.mainnet.near.org"

# NEP-413 audience. The server decides it; the wallet must use it verbatim.
AUTH_RECIPIENT = "neardesk-auth"

# NEP-413 domain separation tag: 2**31 + 413
NEP413_TAG = 2147484061


def _borsh_string(value: str) -> bytes:
    """Borsh string: u32 little endian length + utf8 bytes."""
    raw = value.encode("utf-8")
    return len(raw).to_bytes(4, "little") + raw


def nep413_digest(
    message: str,
    nonce: bytes,
    recipient: str,
    callback_url: Optional[str] = None,
) -> bytes:
    """
    The bytes a NEP-413 wallet signs.

    payload = u32_le(2**31 + 413) || borsh(Payload{
        message, nonce[32], recipient, callbackUrl: Option<String>
    })
    digest = sha256(payload)

    Meteor signs `callback_url` as None (a single zero byte).
    """
    parts = [
        NEP413_TAG.to_bytes(4, "little"),
        _borsh_string(message),
        nonce,
        _borsh_string(recipient),
    ]
    if callback_url is None:
        parts.append(b"\x00")
    else:
        parts.append(b"\x01" + _borsh_string(callback_url))
    return hashlib.sha256(b"".join(parts)).digest()

# Active challenge cache: nonce -> { message, timestamp, board_id, account_id }
_ACTIVE_CHALLENGES: Dict[str, Dict[str, Any]] = {}
CHALLENGE_TTL_SECONDS = 300 # 5 minutes

class NearAuthManager:
    """
    Sovereign Cryptographic Authentication Manager for NearDesk.
    Enforces true ED25519 challenge-response verification against real NEAR on-chain access keys.
    Zero mockups, zero bypasses: requires mathematical signature verification.
    """

    # The public NEAR testnet RPC throttles by IP (HTTP 429). The access key
    # list of an account changes rarely, so it is cached briefly to keep the
    # login path usable. A key revoked on-chain may stay valid for at most
    # this window.
    KEY_CACHE_TTL_SECONDS = 15.0

    def __init__(self):
        self._key_cache: Dict[str, Tuple[float, List[str]]] = {}

    def generate_challenge(self, account_id: str) -> Dict[str, Any]:
        """Generate a cryptographically random, timestamped challenge nonce for the operator."""
        board_status = pairing_manager.get_status()
        board_id = board_status.get("board_id") or identity.board_id()
        
        nonce = secrets.token_hex(16)
        ts = int(time.time())
        
        message = (
            f"NearDesk Sovereign Auth\n"
            f"Board: {board_id}\n"
            f"Account: {account_id}\n"
            f"Nonce: {nonce}\n"
            f"Timestamp: {ts}"
        )

        # NEP-413 material: NEAR wallets sign sha256(message) || nonce || recipient,
        # never the message bytes. The client needs both to ask the wallet for
        # the right signature.
        sign_nonce = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
        recipient = AUTH_RECIPIENT
        
        _ACTIVE_CHALLENGES[nonce] = {
            "message": message,
            "timestamp": ts,
            "board_id": board_id,
            "account_id": account_id,
            "sign_nonce": sign_nonce,
            "recipient": recipient
        }
        
        # Clean expired
        now = time.time()
        expired = [k for k, v in _ACTIVE_CHALLENGES.items() if now - v["timestamp"] > CHALLENGE_TTL_SECONDS]
        for k in expired:
            _ACTIVE_CHALLENGES.pop(k, None)
            
        logger.info(f"[Auth] Generated challenge for {account_id} (nonce={nonce})")
        return {
            "challenge": message,
            "nonce": nonce,
            "board_id": board_id,
            "account_id": account_id,
            "sign_nonce": sign_nonce,
            "recipient": recipient,
            "timestamp": ts,
            "ttl_seconds": CHALLENGE_TTL_SECONDS
        }

    async def verify_signature(
        self,
        account_id: str,
        public_key: str,
        signature: str,
        nonce: str,
        network: str = "testnet",
        sign_nonce: Optional[str] = None,
        recipient: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Cryptographically verifies:
        1. Nonce was issued by this board and is not expired.
        2. Public key is a legitimate, active access key on NEAR blockchain.
        3. ED25519 signature mathematically matches the challenge message.
        4. Verifies whether account_id matches the board's registered owner.
        """
        # 1. Nonce check
        challenge_data = _ACTIVE_CHALLENGES.get(nonce)
        if not challenge_data:
            logger.warning(f"[Auth] Invalid or expired nonce: {nonce}")
            return {
                "verified": False,
                "error": "Challenge expired or invalid nonce. Request a fresh challenge.",
                "code": "EXPIRED_CHALLENGE"
            }
            
        expected_account = challenge_data["account_id"]
        if expected_account.lower() != account_id.lower():
            return {
                "verified": False,
                "error": f"Challenge was issued for {expected_account}, got {account_id}.",
                "code": "ACCOUNT_MISMATCH"
            }
            
        message_bytes = challenge_data["message"].encode("utf-8")

        # 2. Query NEAR RPC to verify public_key belongs to account_id
        rpc_url = RPC_MAINNET if network == "mainnet" else RPC_TESTNET
        cleaned_pk = public_key if public_key.startswith("ed25519:") else f"ed25519:{public_key}"
        
        onchain_keys = await self._fetch_onchain_access_keys(account_id, rpc_url)
        if onchain_keys is None:
            # The chain did not answer. Fail closed, but say the truth: this is
            # a connectivity/rate-limit problem, not a missing account.
            logger.warning(f"[Auth] NEAR RPC unavailable while checking keys for {account_id}")
            return {
                "verified": False,
                "error": "The NEAR chain RPC is not answering right now (rate limited or unreachable). Try again in a moment.",
                "code": "RPC_UNAVAILABLE"
            }
        if not onchain_keys:
            # Fallback check: if account is an implicit account, public key hash is account_id
            is_implicit = False
            try:
                raw_pk = b58decode(cleaned_pk.replace("ed25519:", ""))
                if raw_pk.hex() == account_id.lower():
                    is_implicit = True
            except Exception:
                pass
                
            if not is_implicit:
                logger.warning(f"[Auth] Account {account_id} not found on NEAR {network} RPC")
                return {
                    "verified": False,
                    "error": f"Account {account_id} has no registered access keys on NEAR {network}.",
                    "code": "ACCOUNT_NOT_ONCHAIN"
                }

        if onchain_keys and cleaned_pk not in onchain_keys:
            logger.warning(f"[Auth] Key {cleaned_pk} is not authorized for account {account_id} on-chain")
            return {
                "verified": False,
                "error": f"Public key {cleaned_pk} is not an authorized on-chain access key for {account_id}.",
                "code": "KEY_NOT_AUTHORIZED"
            }

        # 3. Verify ED25519 mathematical signature
        #
        # Two encodings are accepted, both against the same key and the same
        # challenge message:
        #  - NEP-413 (what NEAR wallets produce):
        #        payload = sha256(message) || nonce(32B) || recipient
        #  - raw Ed25519 over the message bytes (the node's own key, and any
        #    signer that does not implement NEP-413).
        try:
            pubkey_raw = b58decode(cleaned_pk.replace("ed25519:", ""))
            if len(pubkey_raw) != 32:
                return {"verified": False, "error": "Invalid Ed25519 public key length (must be 32 bytes)."}

            # Decode signature: try base64, then base58
            try:
                sig_raw = base64.b64decode(signature)
            except Exception:
                sig_raw = b58decode(signature)
                
            if len(sig_raw) != 64:
                return {"verified": False, "error": f"Invalid Ed25519 signature length (expected 64 bytes, got {len(sig_raw)})."}

            verifier = ed25519.Ed25519PublicKey.from_public_bytes(pubkey_raw)

            # Strict NEP-413 (what NEAR wallets produce): domain tag + Borsh
            # payload, bound to this challenge's message, nonce and recipient.
            # There is deliberately no raw-message fallback: a signature made
            # for another purpose or audience must not log in here.
            verified = False
            signature_mode = "nep413"
            try:
                nonce_bytes = base64.b64decode(sign_nonce or "")
            except Exception:
                nonce_bytes = b""
            if len(nonce_bytes) != 32:
                return {
                    "verified": False,
                    "error": "Missing or malformed NEP-413 nonce.",
                    "code": "INVALID_SIGNATURE",
                }
            if nonce_bytes != base64.b64decode(challenge_data["sign_nonce"]):
                return {
                    "verified": False,
                    "error": "The signed nonce is not the one issued for this challenge.",
                    "code": "INVALID_SIGNATURE",
                }
            digest = nep413_digest(
                challenge_data["message"],
                nonce_bytes,
                challenge_data["recipient"],
                None,
            )
            try:
                verifier.verify(sig_raw, digest)
                verified = True
            except InvalidSignature:
                verified = False

            if not verified:
                logger.warning(f"[Auth] Cryptographic verification FAILED: Invalid signature for {account_id}")
                return {
                    "verified": False,
                    "error": "Cryptographic signature verification failed: signature does not match private key for this challenge.",
                    "code": "INVALID_SIGNATURE"
                }

        except InvalidSignature:
            logger.warning(f"[Auth] Cryptographic verification FAILED: Invalid signature for {account_id}")
            return {
                "verified": False,
                "error": "Cryptographic signature verification failed: signature does not match private key for this challenge.",
                "code": "INVALID_SIGNATURE"
            }
        except Exception as ex:
            logger.error(f"[Auth] Error verifying signature: {ex}")
            return {"verified": False, "error": f"Verification error: {str(ex)}", "code": "VERIFICATION_ERROR"}

        # Consume challenge nonce (Single-use to prevent replay attacks)
        _ACTIVE_CHALLENGES.pop(nonce, None)

        # 4. Check ownership status
        board_status = pairing_manager.get_status()
        registered_owner = board_status.get("near_owner", "").lower()
        authorized_ops = [x.lower() for x in board_status.get("authorized_operators", [])]
        is_owner = (account_id.lower() == registered_owner) or (account_id.lower() in authorized_ops) or (not registered_owner)
        
        # If the board is unassigned, this authenticated operator automatically claims it.
        # Claiming the STATION is not pairing hardware: it must not create an
        # entry in the operator's hardware registry.
        if not registered_owner:
            pairing_manager.claim_board(
                board_id=board_status.get("board_id") or identity.board_id(),
                ip_address=board_status.get("ip_address", "127.0.0.1"),
                near_account=account_id,
                register_hardware=False,
            )
            is_owner = True

        # Generate cryptographic session token (HMAC signed, unforgeable)
        token = issue_session_token(
            account_id=account_id,
            public_key=cleaned_pk,
            role="operator_owner" if is_owner else "guest_fenced",
            is_owner=is_owner,
            network=network,
        )

        role = "operator_owner" if is_owner else "guest_fenced"
        logger.info(f"✅ [Auth SUCCESS] {account_id} cryptographically verified! Owner={is_owner}, Role={role}")

        return {
            "verified": True,
            "account_id": account_id,
            "public_key": cleaned_pk,
            "is_owner": is_owner,
            "role": role,
            "token": token,
            "expires_in": 86400,
            "signature_verified_at": time.time(),
            "signature_mode": signature_mode,
            "fencing_mode": "Fenced Root Execution" if is_owner else "Sandboxed Guest"
        }

    async def _fetch_onchain_access_keys(self, account_id: str, rpc_url: str) -> Optional[List[str]]:
        """
        Fetch active access keys from NEAR JSON-RPC.

        Returns:
        - list[str]  -> the account's access keys (possibly empty, meaning the
                        account really has none registered).
        - None       -> the chain could not be reached / rate limited. This is
                        NOT the same as "the account has no keys" and must never
                        be reported as if it were: the public testnet RPC
                        throttles by IP (HTTP 429) and a hiccup there would
                        lock the operator out of their own desk.
        """
        last_error: Optional[Exception] = None
        cached = self._key_cache.get(account_id)
        if cached and (time.time() - cached[0]) < self.KEY_CACHE_TTL_SECONDS:
            return cached[1]
        for attempt in range(4):
            try:
                async with httpx.AsyncClient(timeout=8.0) as client:
                    res = await client.post(
                        rpc_url,
                        json={
                            "jsonrpc": "2.0",
                            "id": "neardesk-key-verify",
                            "method": "query",
                            "params": {
                                "request_type": "view_access_key_list",
                                "finality": "final",
                                "account_id": account_id
                            }
                        }
                    )
                    if res.status_code == 429:
                        raise RuntimeError("RPC returned HTTP 429 (rate limited)")
                    if res.status_code != 200:
                        raise RuntimeError(f"RPC returned HTTP {res.status_code}")
                    data = res.json()
                    # Only FullAccess keys may sign in: a FunctionCall key is a
                    # limited key (typically handed to a dApp), never an operator.
                    keys = [
                        k.get("public_key")
                        for k in data.get("result", {}).get("keys", [])
                        if (k.get("access_key") or {}).get("permission") == "FullAccess"
                    ]
                    result = [k for k in keys if k]
                    self._key_cache[account_id] = (time.time(), result)
                    return result
            except Exception as ex:
                last_error = ex
                logger.warning(
                    f"[Auth] RPC attempt {attempt + 1}/4 failed for {account_id}: {ex}"
                )
                if attempt < 3:
                    await asyncio.sleep(1.5 * (2 ** attempt))

        logger.error(f"[Auth] RPC error checking keys for {account_id}: {last_error}")
        return None

near_auth_manager = NearAuthManager()
