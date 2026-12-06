import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
from typing import Literal

# Find repository root secrets.env or container mount if present
REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent

candidate_secrets = [
    Path(os.environ.get("SECRETS_FILE", "")) if os.environ.get("SECRETS_FILE") else None,
    Path("/home/jetson/secrets.env"),
    Path("/opt/neardesk/secrets.env"),
    Path("/app/secrets.env"),
    REPO_ROOT / "secrets.env",
    Path(".env")
]

SECRETS_FILE = next((p for p in candidate_secrets if p is not None and p.exists() and p.is_file()), Path(".env"))

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=SECRETS_FILE if SECRETS_FILE.exists() else ".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    # NEAR AI Cloud (public reads only: model catalog, TEE attestation).
    # This board holds NO NEAR AI key and keeps NO credit ledger: inference and
    # AI credits are handled by the NearDesk cloud gateway (apps/cloud).
    NEARAI_BASE_URL: str = Field(default="https://cloud-api.near.ai/v1")
    DESK_CLOUD_URL: str = Field(default="", description="NearDesk cloud gateway (the Cloudflare Worker in apps/cloud)")

    # HARD BUDGET CEILING (USD) - STRICTLY RESPECTED
    NEAR_MAX_BUDGET_USD: float = Field(default=10.0, description="Desk ceiling shown in identity docs; enforced by the cloud")
    NEAR_BUDGET_WARNING_USD: float = Field(default=8.0, description="Soft alert threshold")

    # NEAR Blockchain Configuration
    NEAR_NETWORK: Literal["testnet", "mainnet"] = Field(default="testnet")
    NEAR_RPC_URL: str = Field(default="")  # empty = the default of NEAR_NETWORK (see the end of this file)
    NEAR_MAINNET_RPC_URL: str = Field(default="https://rpc.mainnet.fastnear.com")
    # Hard cap, in USD, for one swap the board signs with its own wallet.
    SWAP_MAX_USD: float = Field(default=25.0)
    NEAR_ACCOUNT_ID: str = Field(default="")
    NEAR_PRIVATE_KEY: str = Field(default="")
    
    # NEAR Chain Signatures (MPC Contract)
    NEAR_MPC_CONTRACT_ID: str = Field(default="")  # empty = the default of NEAR_NETWORK
    
    # NEAR Intents API (1Click Cross-Chain Swap & Defuse)
    NEAR_INTENTS_API_URL: str = Field(default="https://1click.chaindefuser.com/v0")
    NEAR_INTENTS_JWT: str = Field(default="")
    # 1Click only accepts an implicit NEAR account (64 hex characters) as the
    # swap recipient; named accounts are rejected by the solver API.
    NEAR_INTENTS_RECIPIENT: str = Field(default="")
    # Recipients for the other destination chains. 1Click delivers to an address
    # of the destination chain, so every chain family needs its own address.
    NEAR_INTENTS_RECIPIENT_EVM: str = Field(default="")
    NEAR_INTENTS_RECIPIENT_SOL: str = Field(default="")
    NEAR_INTENTS_RECIPIENT_BTC: str = Field(default="")
    NEAR_INTENTS_RECIPIENT_TRON: str = Field(default="")
    NEAR_INTENTS_RECIPIENT_STELLAR: str = Field(default="")
    NEAR_INTENTS_RECIPIENT_APTOS: str = Field(default="")
    NEAR_INTENTS_RECIPIENT_SUI: str = Field(default="")
    NEAR_INTENTS_RECIPIENT_MIDEN: str = Field(default="")
    NEAR_INTENTS_RECIPIENT_HYPERCORE: str = Field(default="")

    # Local Edge Inference (Ollama on Jetson or Dev Machine).
    # Optional and opt-in: a board without a local model server leaves this
    # empty and infers in the cloud. Nothing in the stack requires it.
    OLLAMA_URL: str = Field(default="", description="Local inference endpoint. Empty = cloud only.")
    OLLAMA_MODEL: str = Field(default="", description="Local model name. Empty = cloud only.")

    # Hybrid Routing Mode: hybrid | near_cloud | local_only
    LLM_MODE: Literal["hybrid", "near_cloud", "local_only"] = Field(default="hybrid")
    
    # NearDesk Security & Server
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    DESK_AUTH_SECRET: str = Field(default="neardesk_local_secret")
    # The throwaway board behind the desk's /judges path. On it DESK_AUTH_SECRET is the SANDBOX secret (never the
    # real desk one), it takes sandbox sessions and nothing else, and it holds no funds and no owner.
    SANDBOX_BOARD: bool = Field(default=False)
    DATA_DIR: Path = Path(__file__).resolve().parent.parent / "data"

settings = Settings()
settings.DATA_DIR.mkdir(parents=True, exist_ok=True)

# What each network uses unless secrets.env says otherwise. One switch (NEAR_NETWORK) moves the whole board.
NETWORK_DEFAULTS = {
    "testnet": {
        "rpc": "https://rpc.testnet.fastnear.com",
        "mpc": "v1.signer-prod.testnet",
        "registry": "registry-v2.neardesk-op-7708.testnet",
    },
    "mainnet": {
        "rpc": "https://rpc.mainnet.fastnear.com",
        "mpc": "v1.signer",
        "registry": "8f34aef046575250c7bcbb607e8f53588c615e80d916b8b915c6a060221c03a8",
    },
}
if not settings.NEAR_RPC_URL:
    settings.NEAR_RPC_URL = NETWORK_DEFAULTS[settings.NEAR_NETWORK]["rpc"]
if not settings.NEAR_MPC_CONTRACT_ID:
    settings.NEAR_MPC_CONTRACT_ID = NETWORK_DEFAULTS[settings.NEAR_NETWORK]["mpc"]
