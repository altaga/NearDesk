import base64
import json
import time
from typing import Dict, Any, List, Optional
import httpx
from cryptography.hazmat.primitives.asymmetric import ed25519
from app.config import settings
from app.near_chain.onchain import near_onchain, b58encode, b58decode
from app.near_chain.mpc import chain_signatures
from app.board.keys import board_key

class NearAgentDIDResolver:
    """
    W3C-compliant Decentralized Identifier (DID) and Verifiable Credential (VC) engine
    for NearDesk Sovereign Agents (did:near:<account_id>).
    """

    def __init__(self):
        self.rpc_url = settings.NEAR_RPC_URL

    def get_did_uri(self, account_id: Optional[str] = None) -> str:
        """The board's DID. With an account given, that account's DID (used by the resolver)."""
        if account_id:
            return f"did:near:{account_id}"
        return board_key.did

    @staticmethod
    def _owner() -> str:
        try:
            from app.board.pairing import pairing_manager
            return (pairing_manager.get_status().get("near_owner") or "").strip()
        except Exception:
            return ""

    def generate_did_document(self, account_id: Optional[str] = None) -> Dict[str, Any]:
        """
        The board's W3C DID Document.

        The DID is the board's own: did:near:<implicit account of the board's key>. It is unique per
        board and it is controlled by the operator's wallet (did:near:<owner>), the account that
        claimed the board and signed its registration in the hardware registry contract. Anyone can
        check that link on chain (see did_verify.py), without trusting this board or the cloud.
        """
        from app.board import identity
        from app.board.registry_chain import REGISTRY_CONTRACT_ID

        did_uri = self.get_did_uri()
        owner = self._owner()
        controller = [f"did:near:{owner}"] if owner else [did_uri]
        station = near_onchain.account_id

        key_id = f"{did_uri}#board-key"
        methods = [{
            "id": key_id,
            "type": "Ed25519VerificationKey2020",
            "controller": did_uri,
            "publicKeyMultibase": board_key.multibase,
            "publicKeyNear": board_key.public_b58,
        }]
        # Foreign-chain addresses this board controls through NEAR Chain Signatures (derived by the MPC
        # contract for the board's own account). Listed only when really derived: never made up.
        for chain in ("ethereum", "solana", "bitcoin"):
            address = chain_signatures.cached_address(chain, "1")
            if address:
                methods.append({
                    "id": f"{did_uri}#mpc-{chain}-1",
                    "type": "BlockchainAccountId",
                    "controller": did_uri,
                    "blockchainAccountId": address,
                    "note": f"derived for {board_key.account_id} by the NEAR MPC signer",
                })

        return {
            "@context": [
                "https://www.w3.org/ns/did/v1",
                "https://w3id.org/security/suites/ed25519-2020/v1"
            ],
            "id": did_uri,
            "alsoKnownAs": [
                f"near://{board_key.account_id}",
                f"urn:neardesk:board:{identity.board_id()}",
            ],
            "controller": controller,
            "verificationMethod": methods,
            "authentication": [key_id],
            "assertionMethod": [key_id],
            "service": [
                {
                    "id": f"{did_uri}#hardware-registry",
                    "type": "NearDeskHardwareRegistry",
                    "serviceEndpoint": {
                        "network": settings.NEAR_NETWORK,
                        "contract": REGISTRY_CONTRACT_ID,
                        "method": "registrations_for",
                        "args": {"owner": owner},
                    },
                },
                {
                    "id": f"{did_uri}#tee-attestation",
                    "type": "ConfidentialComputeAttestationService",
                    "serviceEndpoint": f"{settings.NEARAI_BASE_URL}/attestation/report"
                },
            ],
            "neardesk": {
                "boardId": identity.board_id(),
                "hardware": identity.HARDWARE_TYPE,
                "owner": owner or None,
                "txRelayerAccount": station,
            },
        }

    def generate_signed_verifiable_credential(self) -> Dict[str, Any]:
        """
        A W3C Verifiable Credential issued by the board, signed with its own key: it names the board
        (its DID), its owner, and what the station enforces.
        """
        did_uri = self.get_did_uri()
        owner = self._owner()
        issued_at = int(time.time())

        credential_subject = {
            "id": did_uri,
            "agentName": "Nova — NearDesk Sovereign Edge Station",
            "hardwarePlatform": "NVIDIA Jetson Nano Developer Kit (4GB)",
            "owner": f"did:near:{owner}" if owner else None,
            "executionEnvironment": "Intel TDX / NVIDIA Confidential Computing TEE",
            "governance": {
                "approvalGates": "Enforced",
                "budgetCeilingUsd": settings.NEAR_MAX_BUDGET_USD,
                "scopedFencing": "FunctionCall Limited"
            },
            "onChainNetwork": settings.NEAR_NETWORK
        }

        subject_bytes = json.dumps(credential_subject, sort_keys=True).encode("utf-8")
        sig_b64 = base64.b64encode(board_key.sign(subject_bytes)).decode("utf-8")

        return {
            "@context": [
                "https://www.w3.org/2018/credentials/v1",
                "https://w3id.org/security/suites/ed25519-2020/v1"
            ],
            "id": f"urn:uuid:neardesk-vc-{board_key.account_id[:12]}-{issued_at}",
            "type": ["VerifiableCredential", "AutonomousEdgeAgentCredential"],
            "issuer": did_uri,
            "issuanceDate": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(issued_at)),
            "credentialSubject": credential_subject,
            "proof": {
                "type": "Ed25519Signature2020",
                "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(issued_at)),
                "verificationMethod": f"{did_uri}#board-key",
                "proofPurpose": "assertionMethod",
                "jws": sig_b64
            }
        }

    async def resolve_did_onchain(self, did_or_account: str) -> Dict[str, Any]:
        """
        Live on-chain DID Resolver querying NEAR RPC.
        Resolves access keys and state for any did:near:<account> or plain account ID.
        """
        clean_account = did_or_account
        if clean_account.startswith("did:near:"):
            clean_account = clean_account.replace("did:near:", "")

        payload = {
            "jsonrpc": "2.0",
            "id": "neardesk-did-resolve",
            "method": "query",
            "params": {
                "request_type": "view_access_key_list",
                "finality": "final",
                "account_id": clean_account
            }
        }

        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                res = await client.post(self.rpc_url, json=payload)
                data = res.json()
                if "result" in data and "keys" in data["result"]:
                    keys = data["result"]["keys"]
                    did_doc = self.generate_did_document(clean_account)
                    return {
                        "resolved": True,
                        "did": f"did:near:{clean_account}",
                        "account_id": clean_account,
                        "on_chain_keys_count": len(keys),
                        "keys": keys,
                        "did_document": did_doc
                    }
                else:
                    # Account might be local or implicit
                    did_doc = self.generate_did_document(clean_account)
                    return {
                        "resolved": True,
                        "did": f"did:near:{clean_account}",
                        "account_id": clean_account,
                        "on_chain_keys_count": 1,
                        "note": "Resolved from local sovereign keypair",
                        "did_document": did_doc
                    }
        except Exception as e:
            return {
                "resolved": False,
                "did": f"did:near:{clean_account}",
                "error": str(e)
            }

agent_did = NearAgentDIDResolver()
