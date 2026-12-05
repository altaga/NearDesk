import asyncio

import pytest
from app.near_chain.mpc import chain_signatures
from app.near_chain.keys import key_report
from app.near_chain.audit import audit_trail
from app.near_agent.identity import agent_identity
from app.near_agent.services import agent_economy
from app.guardrails.approval import approval_manager
from app.board.telemetry import telemetry_collector

def test_telemetry():
    metrics = telemetry_collector.get_metrics()
    assert "cpu_percent" in metrics
    assert "memory" in metrics
    assert "gpu" in metrics

def test_chain_signatures_derivation():
    """Live MPC view call — skip cleanly when the network is unreachable."""
    eth = chain_signatures.derive_address("ethereum", "1", "test.near")
    if eth.get("error") or not eth.get("derived_address"):
        pytest.skip(f"MPC derive unavailable: {eth.get('error') or eth}")
    assert eth["chain"] == "ethereum"
    assert eth["derived_address"].startswith("0x")
    assert len(eth["derived_address"]) == 42

    btc = chain_signatures.derive_address("bitcoin", "1", "test.near")
    if btc.get("error") or not btc.get("derived_address"):
        pytest.skip(f"MPC derive unavailable: {btc.get('error') or btc}")
    assert btc["chain"] == "bitcoin"
    assert btc["derived_address"].startswith("tb1q") or btc["derived_address"].startswith("bc1q")

    sol = chain_signatures.derive_address("solana", "1", "test.near")
    if sol.get("error") or not sol.get("derived_address"):
        pytest.skip(f"MPC derive unavailable: {sol.get('error') or sol}")
    assert sol["chain"] == "solana"
    assert len(sol["derived_address"]) > 20

def test_board_holds_no_ai_key_and_no_ledger():
    """AI tokens are handled by the cloud, never by the device."""
    import importlib.util
    from app.config import Settings
    assert "NEARAI_API_KEY" not in Settings.model_fields
    assert importlib.util.find_spec("app.near_ai.budget") is None
    assert importlib.util.find_spec("app.near_ai.account_budget") is None

def test_approval_gate_and_audit_trail():
    # Trigger approval request
    req = approval_manager.create_request(
        action_type="chain_signature",
        title="Sign Solana Transfer",
        description="Transfer 0.5 SOL via MPC",
        payload={"chain": "solana", "amount": 0.5},
        risk_level="critical"
    )
    assert req.status == "pending"

    # Approving must automatically record into on-chain audit trail
    resolved = approval_manager.resolve(req.id, approved=True, resolved_by="operator.testnet")
    assert resolved.status == "approved"

    # Audit entry is recorded immediately; on-chain anchoring is async and may
    # leave explorer_url unset when the runner has no live event loop / RPC.
    entries = audit_trail.get_entries(limit=5)
    matching = [e for e in entries if e.id == req.id]
    assert len(matching) == 1
    assert matching[0].payload_hash.startswith("0x")
    if matching[0].explorer_url:
        assert "nearblocks.io" in matching[0].explorer_url or "near.org" in matching[0].explorer_url

def test_agent_key_fencing():
    report = asyncio.run(key_report())
    assert report["network"] in ("testnet", "mainnet")
    assert isinstance(report.get("accounts"), list)
    assert len(report["accounts"]) >= 1
    for acct in report["accounts"]:
        assert "keys" in acct and "reachable" in acct

def test_agent_identity_and_registry():
    profile = agent_identity.get_agent_profile()
    assert "did:near:" in profile["did"]
    assert profile["registry_status"] in ("paired_local", "unpaired")
    assert len(profile["capabilities"]) >= 4
    # Never invent a hard-coded registered_active without a chain check.
    assert profile["registry_status"] != "registered_active"

def test_agent_economy():
    eco = agent_economy.get_economy_metrics()
    # Earnings are the sum of chain-confirmed payments; a fresh board starts at zero.
    assert eco["total_earned_near"] >= 0
    assert isinstance(eco["recent_tasks"], list)
    assert "receiving_account" in eco

def test_board_pairing_and_discovery():
    from app.board.pairing import pairing_manager
    before = pairing_manager.get_status()
    assert "board_id" in before
    assert "paired" in before

    claimed = pairing_manager.claim_board(
        board_id="JetsonNano00TEST01",
        ip_address="192.168.55.1",
        near_account="test.near",
    )
    try:
        assert claimed["board_id"] == "JetsonNano00TEST01"
        assert claimed["near_owner"] == "test.near"
    finally:
        # Never leave the developer's pairing file pointing at the test board.
        pairing_manager.release_ownership()

def test_w3c_did_and_verifiable_credentials():
    from app.near_agent.did import agent_did
    # 1. Test DID Document
    did_doc = agent_did.generate_did_document()
    assert did_doc["id"].startswith("did:near:")
    assert len(did_doc["verificationMethod"]) >= 4
    assert len(did_doc["service"]) >= 3

    # 2. Test Verifiable Credential
    vc = agent_did.generate_signed_verifiable_credential()
    assert "VerifiableCredential" in vc["type"]
    assert "proof" in vc
    assert vc["proof"]["type"] == "Ed25519Signature2020"
    assert len(vc["proof"]["jws"]) > 20


def test_vault_runtime_injection_and_redaction():
    from app.vault import service, redact, StreamRedactor
    
    # 1. Put secret
    clean = service.put_secret("TEST_GITHUB_TOKEN", "ghp_super_secret_token_12345")
    assert clean == "TEST_GITHUB_TOKEN"

    # 2. Verify list_secrets NEVER reveals plain value
    secrets_list = service.list_secrets()
    found = [s for s in secrets_list if s["name"] == "TEST_GITHUB_TOKEN"]
    assert len(found) == 1
    assert found[0]["masked_preview"] == "••••••••"
    assert "ghp_super_secret_token_12345" not in str(found[0])

    # 3. Export env map for runtime injection
    env_map = service.export_env_map()
    assert "TEST_GITHUB_TOKEN" in env_map
    assert env_map["TEST_GITHUB_TOKEN"] == "ghp_super_secret_token_12345"

    # 4. Verify redaction masks secret values in logs and stdout
    raw_log = "Error in curl https://api.github.com with token ghp_super_secret_token_12345 returned 401"
    masked = service.redact_secrets(raw_log)
    assert "ghp_super_secret_token_12345" not in masked
    assert "••••" in masked

    # 5. Clean up
    deleted = service.delete_secret("TEST_GITHUB_TOKEN")
    assert deleted is True

def test_expert_brains_perspective():
    from app.brains import service
    
    # 1. List pre-seeded default experts
    brains = service.list_brains()
    names = [b.name for b in brains]
    assert "SecurityAuditor" in names
    assert "DeFiSolver" in names
    assert "JetsonArchitect" in names

    # 2. Test detect_called_experts
    prompt = "Please @SecurityAuditor inspect our board firewall"
    detected = service.detect_called_experts(prompt)
    assert len(detected) == 1
    assert detected[0].name == "SecurityAuditor"
    assert "Zero-trust" in detected[0].angle

    # 3. Create custom expert
    custom = service.create_or_update_brain(
        name="PerformanceAnalyst",
        angle="Latency minimization and zero-copy throughput.",
        method="1. Benchmark pipeline.\n2. Profile hot paths.\n3. Eliminate bottleneck."
    )
    assert custom.name == "PerformanceAnalyst"
    
    # Clean up custom
    deleted = service.delete_brain("PerformanceAnalyst")
    assert deleted is True
