"""
The board's own identity key.

Every board generates an Ed25519 key on its first boot and keeps it on its own disk (owner-only
permissions); the secret never leaves the board. Everything that says "this board" derives from the
public half:

- the board's NEAR **implicit account id** is the hex of the public key (a real NEAR account id that
  exists by definition, with no gas and no creation step), and
- the board's **DID** is `did:near:<that id>`.

So the identity is unique per board and verifiable by anyone, and it is *not* the account of whoever
pays the gas for transactions. The board is tied to its owner's wallet on chain, in the hardware
registry contract, by a declaration that both the board (with this key) and the owner (with the
wallet) sign (see registry_chain.py and near_agent/did_verify.py).
"""

import json
import os
import time
from typing import Optional

from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives import serialization

from app.config import settings
from app.near_chain.onchain import b58encode

KEY_PATH = settings.DATA_DIR / "board_key.json"

# multicodec prefix for an Ed25519 public key (0xed, 0x01), used by did:key / multibase encodings.
_ED25519_MULTICODEC = bytes([0xED, 0x01])


class BoardKey:
    def __init__(self) -> None:
        self._private: Optional[ed25519.Ed25519PrivateKey] = None

    # ------------------------------------------------------------ storage
    def _load_or_create(self) -> ed25519.Ed25519PrivateKey:
        if self._private is not None:
            return self._private
        try:
            data = json.loads(KEY_PATH.read_text(encoding="utf-8"))
            self._private = ed25519.Ed25519PrivateKey.from_private_bytes(bytes.fromhex(data["secret_hex"]))
            return self._private
        except (OSError, ValueError, KeyError):
            pass
        private = ed25519.Ed25519PrivateKey.generate()
        secret = private.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
        KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
        KEY_PATH.write_text(json.dumps({"secret_hex": secret.hex(), "created_at": int(time.time())}) + "\n", encoding="utf-8")
        try:
            os.chmod(KEY_PATH, 0o600)
        except OSError:
            pass
        self._private = private
        return private

    # ----------------------------------------------------------- identity
    @property
    def public_raw(self) -> bytes:
        return self._load_or_create().public_key().public_bytes_raw()

    @property
    def public_b58(self) -> str:
        """The key in NEAR's own notation: ed25519:<base58>."""
        return f"ed25519:{b58encode(self.public_raw)}"

    @property
    def account_id(self) -> str:
        """The board's NEAR implicit account id (64 hex characters)."""
        return self.public_raw.hex()

    @property
    def did(self) -> str:
        return f"did:near:{self.account_id}"

    @property
    def multibase(self) -> str:
        """publicKeyMultibase for Ed25519VerificationKey2020: 'z' + base58btc(0xed01 || key)."""
        return "z" + b58encode(_ED25519_MULTICODEC + self.public_raw)

    def sign(self, message: bytes) -> bytes:
        return self._load_or_create().sign(message)


board_key = BoardKey()
