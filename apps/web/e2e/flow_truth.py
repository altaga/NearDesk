"""
Everything the desk says about the chain is true: derived addresses come from the MPC contract, audit
entries carry a real transaction, key reports are read from the chain, and agent earnings are verified
payments. Uses real testnet (a 0.06 NEAR transfer from the relayer account to the board). Emulator, direct.
"""
import base64
import re
import subprocess
import sys
import urllib.error
import urllib.request

from harness import *

R = Results()
OWNER = "a69d770c221f3f4b9ed0dc913a201940a355deeceb112a55b340a5cf30ee1ed6"
tok = mint(OWNER, owner=True)
A = lambda m, p, b=None, t=120: api(BOARD, m, p, tok, b, timeout=t)
RPC = "https://rpc.testnet.fastnear.com"


def rpc(method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    return json.load(urllib.request.urlopen(urllib.request.Request(RPC, body, {"content-type": "application/json"}), timeout=30))


def view(contract, method, args):
    r = rpc("query", {"request_type": "call_function", "finality": "final", "account_id": contract, "method_name": method, "args_base64": base64.b64encode(json.dumps(args).encode()).decode()})
    return bytes(r["result"]["result"]).decode().strip('"')


# ------------------------------------------------------------------ chain signatures: addresses the network can really sign for
wallet = A("GET", "/v1/near/wallet")[1]
board = wallet["account_id"]
addr = {}
for chain in ("ethereum", "bitcoin", "solana", "base"):
    s, b = A("POST", "/v1/near/derive", {"chain": chain, "derivation_path": "1"})
    addr[chain] = b
R.check("mpc", "every address says it was derived by the MPC contract for this board's account", all(b.get("source") == "mpc_contract_view" and b.get("near_account") == board for b in addr.values()))
R.check("mpc", "the Ethereum address is a checksummed 0x address", bool(re.fullmatch(r"0x[0-9a-fA-F]{40}", addr["ethereum"]["derived_address"])) and addr["ethereum"]["derived_address"] != addr["ethereum"]["derived_address"].lower())
R.check("mpc", "the Bitcoin address is a testnet segwit address", addr["bitcoin"]["derived_address"].startswith("tb1q"))
# the key behind each address is exactly what the contract itself answers for that account and path
pk = view("v1.signer-prod.testnet", "derived_public_key", {"path": "ethereum-1", "predecessor": board, "domain_id": 0})
R.check("mpc", "the public key behind the Ethereum address is the contract's own answer", addr["ethereum"]["derived_public_key"] == pk)
sol = view("v1.signer-prod.testnet", "derived_public_key", {"path": "solana-1", "predecessor": board, "domain_id": 1})
R.check("mpc", "…and the Solana address is the Ed25519 key the contract derives", addr["solana"]["derived_public_key"] == sol and addr["solana"]["derived_address"] == sol.split(":", 1)[1])
other = A("POST", "/v1/near/derive", {"chain": "ethereum", "derivation_path": "1", "account_id": "someone-else.testnet"})[1]
R.check("mpc", "another account gets a different address (it is not a hash of the chain name)", other["derived_address"] != addr["ethereum"]["derived_address"])
did = A("GET", "/v1/near/agent/did")[1]
listed = {m["blockchainAccountId"] for m in did["verificationMethod"] if m["id"].split("#")[1].startswith("mpc-")}
R.check("mpc", "the DID document lists the same real addresses", {addr["ethereum"]["derived_address"], addr["solana"]["derived_address"], addr["bitcoin"]["derived_address"]} <= listed)

# ------------------------------------------------------------------ audit trail: a real anchored transaction
s, t = A("POST", "/v1/board/terminal", {"command": "echo truth-audit"})
A("POST", f"/v1/approvals/{t['approval_id']}/resolve", {"approved": True})
entry = None
for _ in range(15):
    time.sleep(3)
    entry = next((e for e in A("GET", "/v1/near/audit")[1] if e["id"] == t["approval_id"]), None)
    if entry and entry["status"] != "pending":
        break
R.check("audit", "the approval is anchored with a real transaction hash", bool(entry) and entry["status"] == "anchored" and entry["verified_on_chain"] and bool(entry["tx_hash"]), f"{entry and entry['status']}")
if entry and entry["tx_hash"]:
    tx = rpc("tx", [entry["tx_hash"], "neardesk-op-7708.testnet"])["result"]
    fc = tx["transaction"]["actions"][0]["FunctionCall"]
    on_chain = json.loads(base64.b64decode(fc["args"]))["neardesk_audit_sha256"]
    R.check("audit", "the chain holds the same hash that the entry shows", on_chain == entry["payload_hash"] and "SuccessValue" in tx["status"])
R.check("audit", "there are no invented 'genesis' or sample entries", not any(e["id"].startswith("genesis") for e in A("GET", "/v1/near/audit")[1]))

# ------------------------------------------------------------------ access keys: what the chain says
f = A("GET", "/v1/near/fencing")[1]
roles = {a["role"].split(" ")[0]: a for a in f["accounts"]}
R.check("keys", "the key report is read from the chain for the board and the relayer", {"board", "relayer"} <= set(roles) and roles["relayer"]["exists"] is True and roles["relayer"]["reachable"])
R.check("keys", "the relayer's FullAccess key is reported as such (not hidden behind a made-up 'scoped key')", roles["relayer"]["full_access_keys"] >= 1 and "ed25519:6EUtPV794ed67d9fe6e17f1e5f36b01b441eafee9" not in json.dumps(f))

# ------------------------------------------------------------------ economy: only verified payments count
m0 = A("GET", "/v1/near/agent/economy")[1]
R.check("economy", "earnings are not pre-filled", all(not t["client_agent"].startswith(("solana-arb", "yield-optimizer", "audit-swarm")) for t in m0["recent_tasks"]))
pay = subprocess.run(["docker", "cp", str(Path(__file__).with_name("pay_helper.py")), "neardesk-jetson-nano:/tmp/pay.py"], capture_output=True)
out = subprocess.run(["docker", "exec", "neardesk-jetson-nano", "sh", "-c", "cd /opt/neardesk/api && PYTHONPATH=/opt/neardesk/api python /tmp/pay.py"], capture_output=True, text=True)
paid = json.loads(out.stdout.strip().splitlines()[-1])
R.check("economy", "a real 0.06 NEAR testnet payment to the board was sent", paid.get("ok") is True, paid.get("tx", "") or out.stderr[-120:])


def post_task(body):
    req = urllib.request.Request(BOARD + "/v1/near/agent/task", json.dumps(body).encode(), {"content-type": "application/json"})
    try:
        r = urllib.request.urlopen(req, timeout=90)
        return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


tx, who = paid["tx"], paid["sender"]
R.check("economy", "a made-up transaction hash buys nothing", post_task({"client_agent": who, "service_type": "mpc_address_derivation", "payment_tx_hash": "1" * 44, "params": {}})[0] == 402)
R.check("economy", "someone else cannot claim another agent's payment", post_task({"client_agent": "mallory.testnet", "service_type": "mpc_address_derivation", "payment_tx_hash": tx, "params": {}})[0] == 402)
R.check("economy", "an underpayment does not buy a 0.10 NEAR service", post_task({"client_agent": who, "service_type": "file_verification", "payment_tx_hash": tx, "params": {"path": "README.md"}})[0] == 402)
s, r = post_task({"client_agent": who, "service_type": "mpc_address_derivation", "payment_tx_hash": tx, "params": {"chain": "ethereum", "path": "9"}})
R.check("economy", "the real payment buys the real work (a derived address)", s == 200 and r["output_result"].get("source") == "mpc_contract_view", f"{s}")
R.check("economy", "the same payment cannot be reused", post_task({"client_agent": who, "service_type": "mpc_address_derivation", "payment_tx_hash": tx, "params": {}})[0] == 402)
m1 = A("GET", "/v1/near/agent/economy")[1]
R.check("economy", "earnings grew by exactly the verified payment", abs(m1["total_earned_near"] - m0["total_earned_near"] - 0.06) < 1e-6, f"{m0['total_earned_near']} -> {m1['total_earned_near']}")

sys.exit(0 if R.summary() else 1)
