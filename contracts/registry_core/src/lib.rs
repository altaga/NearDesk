//! The rules of the NearDesk hardware registry (v2), with no dependency on the NEAR runtime.
//!
//! The on-chain contract (`../hardware_registry`) is a thin layer over this crate: it supplies the
//! chain's clock, sender and signature primitives through the [`Host`] trait and stores a
//! [`Registry`]. Everything that decides whether a registration is valid lives here, so it can be
//! tested exhaustively with real Ed25519 signatures on any machine.
//!
//! # Identity
//!
//! A board *is* its key. Each board generates an Ed25519 key on its own disk; the hex of that key is
//! its NEAR implicit account id and `did:near:<that id>` is its DID. Registrations are indexed by
//! that account, not by the human readable serial (`board_id`), which is only a label: two boards
//! that claim the same serial are two different boards, and nobody can overwrite another board's
//! registration by reusing its name.
//!
//! # What a registration proves
//!
//! A registration is stored only when **both** parties signed the very same canonical declaration:
//!
//! - the **board**, with its own key (`station_pubkey` must be the declared `board_pubkey`, and
//!   `board_account` / `board_did` must derive from it);
//! - the **owner**, with their wallet (NEP-413, bound to this contract as the recipient).
//!
//! The transaction is sent by a *relayer* (the `station` account, which pays the gas): the chain
//! proves which account sent it, and the declaration must name it. The relayer is not the board's
//! identity.
//!
//! # What can and cannot be checked about the owner
//!
//! For an **implicit** owner (a 64 hex character account id, which *is* its key) the key that
//! signed must be that key. A contract cannot read an account's access keys, so for a **named**
//! owner (`alice.near`) that last step is left to the reader: whoever reads the registry must
//! confirm that the signing key is a FullAccess key of the owner on chain (see
//! `near_agent/did_verify.py` and `verifyChainEntry` in the web app). Never trust the list alone.
//!
//! # Freshness and re-registration
//!
//! A declaration carries `issued_at` (unix seconds). It must be recent, and newer than the previous
//! registration of the same board, so an old signed declaration can never be replayed to take a
//! board back. Registering a board that already has an owner (it was reset and changed hands)
//! replaces the previous registration, and requires the board's own signature: only the board itself
//! can hand itself over.
//!
//! # The declaration
//!
//! A canonical JSON document (sorted keys, no whitespace) that both sides sign byte for byte:
//!
//! ```json
//! {
//!   "board_account": "<hex of the board key>",
//!   "board_did": "did:near:<board_account>",
//!   "board_id": "JetsonNano83E40057",
//!   "board_pubkey": "ed25519:<base58>",
//!   "endpoint": "cloud",
//!   "hardware_type": "NVIDIA Jetson Nano Developer Kit (4GB)",
//!   "issued_at": 1794500000,
//!   "kind": "neardesk.hardware.declaration.v2",
//!   "network": "testnet",
//!   "operator_nonce": "<hex of 32 bytes>",
//!   "operator_recipient": "<the contract's account id>",
//!   "owner": "<owner account id>",
//!   "station": "<account that sends the transaction>"
//! }
//! ```

use std::collections::HashMap;

use borsh::{BorshDeserialize, BorshSerialize};
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};

/// NEP-413 domain separation tag: 2^31 + 413.
pub const NEP413_TAG: u32 = 2147484061;

/// The declaration kind this registry understands.
pub const DECLARATION_KIND: &str = "neardesk.hardware.declaration.v2";

/// Bounds that keep storage (and so the cost of a registration) predictable.
pub const MAX_DECLARATION_BYTES: usize = 4096;
pub const MAX_BOARDS_PER_OWNER: usize = 64;

/// A declaration may be at most this old, and at most this far ahead of the chain clock.
pub const MAX_AGE_SECONDS: u64 = 24 * 60 * 60;
pub const MAX_FUTURE_SECONDS: u64 = 10 * 60;

/// One board paired with one owner.
#[derive(BorshDeserialize, BorshSerialize, Serialize, Deserialize, JsonSchema, Clone, Debug)]
pub struct Registration {
    /// The board's NEAR implicit account id: the hex of its own key. This is the board's identity.
    pub board_account: String,
    /// The board's key, as `ed25519:<base58>`.
    pub board_pubkey: String,
    /// The human readable serial. A label only: it identifies nothing.
    pub board_id: String,
    pub owner: String,
    /// The relayer that sent the transaction and paid for it.
    pub station: String,
    pub hardware_type: String,
    pub endpoint: String,
    pub network: String,
    /// When the declaration was issued (unix seconds), as the board stated it.
    pub issued_at: u64,
    /// The exact canonical JSON both parties signed.
    pub declaration: String,
    /// Hex encoded Ed25519 signature of the BOARD over `declaration`.
    pub station_signature: String,
    /// The board's key again (must equal `board_pubkey`).
    pub station_pubkey: String,
    /// Hex encoded NEP-413 signature of the owner's wallet over `declaration`.
    pub operator_signature: String,
    pub operator_pubkey: String,
    /// Hex encoded 32 byte nonce used in the owner's NEP-413 payload.
    pub operator_nonce: String,
    /// The NEP-413 recipient: the contract.
    pub operator_recipient: String,
    /// Block height where the registration landed.
    pub registered_at: u64,
    pub active: bool,
}

/// The arguments of `register`, as received.
#[derive(Clone)]
pub struct RegisterParams {
    pub declaration: String,
    pub station_signature: String,
    pub station_pubkey: String,
    pub operator_signature: String,
    pub operator_pubkey: String,
    pub operator_nonce: String,
    pub operator_recipient: String,
}

/// What the checks established about a registration.
pub struct Checked {
    pub owner: String,
    pub board_id: String,
    pub board_pubkey: String,
    pub board_account: String,
    pub hardware_type: String,
    pub endpoint: String,
    pub network: String,
    pub issued_at: u64,
}

/// The few things the checks need from the chain. The contract reads the NEAR runtime; tests use a fake.
pub trait Host {
    fn now_seconds(&self) -> u64;
    fn contract_id(&self) -> String;
    fn relayer(&self) -> String;
    fn ed25519_verify(&self, signature: &[u8; 64], message: &[u8], key: &[u8; 32]) -> bool;
    fn sha256(&self, data: &[u8]) -> Vec<u8>;
}

/// The registry's state.
#[derive(BorshDeserialize, BorshSerialize, Default)]
pub struct Registry {
    /// owner account -> its registrations
    registrations: HashMap<String, Vec<Registration>>,
    /// board account (hex of its key) -> the account that owns it
    board_owner: HashMap<String, String>,
    /// board account -> the relayer that sent its latest registration
    board_station: HashMap<String, String>,
    /// board account -> `issued_at` of its latest registration (replay guard)
    board_issued_at: HashMap<String, u64>,
}

impl Registry {
    pub fn new() -> Self {
        Self::default()
    }

    /// Check a registration against the host and store it. Returns (board account, serial, owner).
    pub fn register(
        &mut self,
        host: &dyn Host,
        params: RegisterParams,
        block_height: u64,
    ) -> Result<(String, String, String), String> {
        let relayer = host.relayer();
        let checked = check_registration(host, &params, &|account: &str| {
            self.board_issued_at.get(account).copied()
        })?;
        let summary = (checked.board_account.clone(), checked.board_id.clone(), checked.owner.clone());
        self.apply(checked, params, relayer, block_height)?;
        Ok(summary)
    }

    /// Store a checked registration: a board that changes hands leaves its previous owner's list.
    fn apply(
        &mut self,
        c: Checked,
        p: RegisterParams,
        relayer: String,
        block_height: u64,
    ) -> Result<(), String> {
        if let Some(previous_owner) = self.board_owner.get(&c.board_account).cloned() {
            if let Some(list) = self.registrations.get_mut(&previous_owner) {
                list.retain(|entry| entry.board_account != c.board_account);
            }
        }
        let list = self.registrations.entry(c.owner.clone()).or_default();
        list.retain(|entry| entry.board_account != c.board_account);
        if list.len() >= MAX_BOARDS_PER_OWNER {
            return Err("this owner has too many boards".to_string());
        }
        list.push(Registration {
            board_account: c.board_account.clone(),
            board_pubkey: c.board_pubkey,
            board_id: c.board_id,
            owner: c.owner.clone(),
            station: relayer.clone(),
            hardware_type: c.hardware_type,
            endpoint: c.endpoint,
            network: c.network,
            issued_at: c.issued_at,
            declaration: p.declaration,
            station_signature: p.station_signature,
            station_pubkey: p.station_pubkey,
            operator_signature: p.operator_signature,
            operator_pubkey: p.operator_pubkey,
            operator_nonce: p.operator_nonce,
            operator_recipient: p.operator_recipient,
            registered_at: block_height,
            active: true,
        });
        self.board_owner.insert(c.board_account.clone(), c.owner);
        self.board_station.insert(c.board_account.clone(), relayer);
        self.board_issued_at.insert(c.board_account, c.issued_at);
        Ok(())
    }

    /// Retire a board if `caller` is its owner or the relayer that registered it. Returns (serial, owner).
    pub fn deactivate_by(&mut self, caller: &str, board_account: &str) -> Result<(String, String), String> {
        let owner = self
            .board_owner
            .get(board_account)
            .cloned()
            .ok_or_else(|| "unknown board".to_string())?;
        let relayer = self.board_station.get(board_account).cloned();
        if caller != owner && Some(caller) != relayer.as_deref() {
            return Err("only the owner or the relayer that registered it can deactivate a board".to_string());
        }
        let list = self
            .registrations
            .get_mut(&owner)
            .ok_or_else(|| "owner has no registrations".to_string())?;
        let mut board_id = String::new();
        for entry in list.iter_mut() {
            if entry.board_account == board_account {
                entry.active = false;
                board_id = entry.board_id.clone();
            }
        }
        Ok((board_id, owner))
    }

    /// Every registration of one owner.
    pub fn registrations_for(&self, owner: &str) -> Vec<Registration> {
        self.registrations.get(owner).cloned().unwrap_or_default()
    }

    /// Every registration, whoever the owner is.
    pub fn all_registrations(&self) -> Vec<Registration> {
        let mut out: Vec<Registration> = Vec::new();
        for list in self.registrations.values() {
            out.extend(list.iter().cloned());
        }
        out
    }

    /// The registration of one board, by its account (the hex of its key).
    pub fn registration_of(&self, board_account: &str) -> Option<Registration> {
        let owner = self.board_owner.get(board_account)?;
        self.registrations
            .get(owner)?
            .iter()
            .find(|entry| entry.board_account == board_account)
            .cloned()
    }

    pub fn owner_of(&self, board_account: &str) -> Option<String> {
        self.board_owner.get(board_account).cloned()
    }

    pub fn station_of(&self, board_account: &str) -> Option<String> {
        self.board_station.get(board_account).cloned()
    }

    pub fn registration_count(&self) -> u64 {
        self.registrations.values().map(|list| list.len() as u64).sum()
    }
}

/// Every check a registration must pass. `previous_issued_at` looks up the board's last registration.
pub fn check_registration(
    host: &dyn Host,
    p: &RegisterParams,
    previous_issued_at: &dyn Fn(&str) -> Option<u64>,
) -> Result<Checked, String> {
    macro_rules! ensure {
        ($cond:expr, $msg:expr) => {
            if !($cond) {
                return Err($msg.to_string());
            }
        };
    }

    ensure!(p.declaration.len() <= MAX_DECLARATION_BYTES, "the declaration is too large");
    let parsed: serde_json::Value = serde_json::from_str(&p.declaration)
        .map_err(|_| "declaration must be valid JSON".to_string())?;
    ensure!(
        parsed["kind"].as_str().unwrap_or("") == DECLARATION_KIND,
        "unknown declaration kind"
    );

    // The relayer is whoever sent the transaction. The declaration must name it: it never decides
    // it, the chain does.
    ensure!(
        parsed["station"].as_str().unwrap_or("") == host.relayer(),
        "the declaration must name the account that sends the transaction"
    );

    let owner = parsed["owner"]
        .as_str()
        .ok_or_else(|| "declaration has no owner".to_string())?
        .to_string();
    ensure!(is_valid_account_id(&owner), "owner is not a valid account id");
    let board_id = parsed["board_id"]
        .as_str()
        .ok_or_else(|| "declaration has no board_id".to_string())?
        .to_string();
    ensure!(
        !board_id.is_empty() && board_id.len() <= 64,
        "board_id must be 1 to 64 characters"
    );

    // ---- the board's identity: its key, and everything that derives from it
    let board_pubkey = parsed["board_pubkey"]
        .as_str()
        .ok_or_else(|| "declaration has no board_pubkey".to_string())?
        .to_string();
    let board_key = try_public_key(&board_pubkey)?;
    let board_account = hex_lower(&board_key);
    ensure!(
        parsed["board_account"].as_str().unwrap_or("") == board_account,
        "board_account must be the hex of board_pubkey"
    );
    ensure!(
        parsed["board_did"].as_str().unwrap_or("") == format!("did:near:{}", board_account),
        "board_did must be did:near:<board_account>"
    );
    ensure!(
        try_public_key(&p.station_pubkey)? == board_key,
        "the declaration must be signed by the board's own key"
    );

    // ---- the owner's signature is bound to THIS contract
    ensure!(
        p.operator_recipient == host.contract_id(),
        "the owner's signature must be made for this contract"
    );
    ensure!(
        parsed["operator_recipient"].as_str().unwrap_or("") == p.operator_recipient,
        "the declaration names a different recipient"
    );

    // ---- freshness: recent, and newer than the board's previous registration
    let issued_at = parsed["issued_at"]
        .as_u64()
        .ok_or_else(|| "declaration has no issued_at".to_string())?;
    let now = host.now_seconds();
    ensure!(
        issued_at <= now + MAX_FUTURE_SECONDS,
        "the declaration is dated in the future"
    );
    ensure!(
        now.saturating_sub(issued_at) <= MAX_AGE_SECONDS,
        "the declaration is too old"
    );
    if let Some(previous) = previous_issued_at(&board_account) {
        ensure!(
            issued_at > previous,
            "this declaration is not newer than the board's last registration"
        );
    }

    // ---- the board signed the declaration bytes with its own key
    let board_sig = try_signature(&p.station_signature)?;
    ensure!(
        host.ed25519_verify(&board_sig, p.declaration.as_bytes(), &board_key),
        "the board signature does not match the declaration"
    );

    // ---- the owner consented, with a NEP-413 wallet signature over the same bytes
    let operator_key = try_public_key(&p.operator_pubkey)?;
    let nonce = try_hex(&p.operator_nonce)?;
    ensure!(nonce.len() == 32, "the NEP-413 nonce must be 32 bytes");
    let digest = host.sha256(&nep413_payload(&p.declaration, &nonce, &p.operator_recipient));
    let operator_sig = try_signature(&p.operator_signature)?;
    ensure!(
        host.ed25519_verify(&operator_sig, &digest, &operator_key),
        "the owner signature does not match the declaration"
    );

    // ---- the owner's key must be the owner's, where the chain can tell
    if is_implicit_account(&owner) {
        ensure!(
            hex_lower(&operator_key) == owner,
            "the wallet key is not the key of this implicit account"
        );
    }

    Ok(Checked {
        owner,
        board_id,
        board_pubkey,
        board_account,
        hardware_type: parsed["hardware_type"].as_str().unwrap_or("unknown").to_string(),
        endpoint: parsed["endpoint"].as_str().unwrap_or("").to_string(),
        network: parsed["network"].as_str().unwrap_or("testnet").to_string(),
        issued_at,
    })
}

/// A 64 character lowercase hex account id is an implicit account: the id IS its Ed25519 key.
pub fn is_implicit_account(account: &str) -> bool {
    account.len() == 64
        && account
            .bytes()
            .all(|b| b.is_ascii_digit() || (b >= 0x61 && b <= 0x66))
}

/// NEAR account id syntax: 2 to 64 characters of [a-z0-9] separated by single `.`, `-` or `_`.
pub fn is_valid_account_id(account: &str) -> bool {
    if account.len() < 2 || account.len() > 64 {
        return false;
    }
    let mut previous_separator = true; // a separator may not lead
    for byte in account.bytes() {
        let separator = byte == b'.' || byte == b'-' || byte == b'_';
        let alnum = byte.is_ascii_digit() || (byte >= 0x61 && byte <= 0x7a);
        if !(separator || alnum) || (separator && previous_separator) {
            return false;
        }
        previous_separator = separator;
    }
    !previous_separator // a separator may not trail
}

/// Raw bytes -> lowercase hex.
pub fn hex_lower(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push_str(&format!("{:02x}", byte));
    }
    out
}

/// The NEP-413 payload: domain tag + Borsh(Payload).
pub fn nep413_payload(message: &str, nonce: &[u8], recipient: &str) -> Vec<u8> {
    let mut out: Vec<u8> = Vec::new();
    out.extend_from_slice(&NEP413_TAG.to_le_bytes());
    out.extend_from_slice(&borsh_string(message));
    out.extend_from_slice(nonce);
    out.extend_from_slice(&borsh_string(recipient));
    // callbackUrl: Option::None
    out.push(0);
    out
}

/// Borsh string: u32 little endian length + utf8 bytes.
fn borsh_string(value: &str) -> Vec<u8> {
    let bytes = value.as_bytes();
    let mut out: Vec<u8> = Vec::new();
    out.extend_from_slice(&(bytes.len() as u32).to_le_bytes());
    out.extend_from_slice(bytes);
    out
}

/// Hex encoded bytes -> raw bytes.
pub fn try_hex(value: &str) -> Result<Vec<u8>, String> {
    let cleaned: String = value.trim().chars().filter(|c| !c.is_whitespace()).collect();
    if cleaned.len() % 2 != 0 {
        return Err("hex string has an odd length".to_string());
    }
    let bytes = cleaned.as_bytes();
    let mut out: Vec<u8> = Vec::with_capacity(bytes.len() / 2);
    let mut i = 0;
    while i < bytes.len() {
        let chunk = std::str::from_utf8(&bytes[i..i + 2])
            .map_err(|_| "hex string is not valid utf8".to_string())?;
        out.push(u8::from_str_radix(chunk, 16).map_err(|_| "hex string is not valid hex".to_string())?);
        i += 2;
    }
    Ok(out)
}

/// Hex encoded Ed25519 signature -> raw bytes.
pub fn try_signature(value: &str) -> Result<[u8; 64], String> {
    let bytes = try_hex(value)?;
    bytes
        .try_into()
        .map_err(|_| "an Ed25519 signature is 64 bytes".to_string())
}

/// `ed25519:<base58>` (or plain base58) -> the 32 raw key bytes.
pub fn try_public_key(value: &str) -> Result<[u8; 32], String> {
    let cleaned = value.trim();
    let cleaned = cleaned.strip_prefix("ed25519:").unwrap_or(cleaned);
    let decoded = bs58::decode(cleaned)
        .into_vec()
        .map_err(|_| "the public key is not valid base58".to_string())?;
    decoded
        .try_into()
        .map_err(|_| "an Ed25519 public key is 32 bytes".to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    use ed25519_dalek::{Signature, Signer, SigningKey, Verifier, VerifyingKey};
    use sha2::{Digest, Sha256};

    const CONTRACT: &str = "registry-v2.test.testnet";
    const RELAYER: &str = "relayer.testnet";
    const NOW_S: u64 = 1_800_000_000;

    /// A chain with a fixed clock, a fixed sender and the real Ed25519 / SHA-256 math.
    struct FakeHost {
        now: u64,
    }

    impl Host for FakeHost {
        fn now_seconds(&self) -> u64 {
            self.now
        }
        fn contract_id(&self) -> String {
            CONTRACT.to_string()
        }
        fn relayer(&self) -> String {
            RELAYER.to_string()
        }
        fn ed25519_verify(&self, signature: &[u8; 64], message: &[u8], key: &[u8; 32]) -> bool {
            match VerifyingKey::from_bytes(key) {
                Ok(k) => k.verify(message, &Signature::from_bytes(signature)).is_ok(),
                Err(_) => false,
            }
        }
        fn sha256(&self, data: &[u8]) -> Vec<u8> {
            Sha256::digest(data).to_vec()
        }
    }

    fn key(seed: u8) -> SigningKey {
        SigningKey::from_bytes(&[seed; 32])
    }

    fn near_key(k: &SigningKey) -> String {
        format!("ed25519:{}", bs58::encode(k.verifying_key().to_bytes()).into_string())
    }

    fn account_of(k: &SigningKey) -> String {
        hex_lower(&k.verifying_key().to_bytes())
    }

    /// Canonical declaration text (sorted keys, no whitespace).
    fn declaration(board: &SigningKey, owner: &str, board_id: &str, issued_at: u64, tamper: &[(&str, &str)]) -> String {
        let mut m = std::collections::BTreeMap::new();
        m.insert("kind", DECLARATION_KIND.to_string());
        m.insert("board_id", board_id.to_string());
        m.insert("owner", owner.to_string());
        m.insert("board_pubkey", near_key(board));
        m.insert("board_account", account_of(board));
        m.insert("board_did", format!("did:near:{}", account_of(board)));
        m.insert("station", RELAYER.to_string());
        m.insert("hardware_type", "jetson".to_string());
        m.insert("endpoint", "cloud".to_string());
        m.insert("network", "testnet".to_string());
        m.insert("operator_nonce", "07".repeat(32));
        m.insert("operator_recipient", CONTRACT.to_string());
        for (k, v) in tamper {
            m.insert(k, v.to_string());
        }
        let mut parts: Vec<String> = m.iter().map(|(k, v)| format!("\"{}\":\"{}\"", k, v)).collect();
        parts.push(format!("\"issued_at\":{}", issued_at));
        parts.sort();
        format!("{{{}}}", parts.join(","))
    }

    fn params(decl: String, board: &SigningKey, wallet: &SigningKey, recipient: &str) -> RegisterParams {
        let nonce = vec![7u8; 32];
        let digest = Sha256::digest(nep413_payload(&decl, &nonce, recipient));
        RegisterParams {
            station_signature: hex_lower(&board.sign(decl.as_bytes()).to_bytes()),
            station_pubkey: near_key(board),
            operator_signature: hex_lower(&wallet.sign(&digest).to_bytes()),
            operator_pubkey: near_key(wallet),
            operator_nonce: hex_lower(&nonce),
            operator_recipient: recipient.to_string(),
            declaration: decl,
        }
    }

    fn check(p: &RegisterParams) -> Result<Checked, String> {
        check_registration(&FakeHost { now: NOW_S }, p, &|_| None)
    }

    fn register(reg: &mut Registry, p: RegisterParams, now: u64) -> Result<(), String> {
        reg.register(&FakeHost { now }, p, 1).map(|_| ())
    }

    fn err(r: Result<impl Sized, String>) -> String {
        match r {
            Ok(_) => "(it was accepted)".to_string(),
            Err(e) => e,
        }
    }

    // ------------------------------------------------------------------ the checks

    #[test]
    fn a_valid_registration_passes_and_is_stored_under_the_boards_key() {
        let (board, wallet) = (key(1), key(2));
        let owner = account_of(&wallet);
        let p = params(declaration(&board, &owner, "JetsonNano00000001", NOW_S, &[]), &board, &wallet, CONTRACT);
        assert_eq!(check(&p).expect("valid").board_account, account_of(&board));
        let mut reg = Registry::new();
        register(&mut reg, p, NOW_S).unwrap();
        assert_eq!(reg.registrations_for(&owner).len(), 1);
        assert_eq!(reg.owner_of(&account_of(&board)), Some(owner));
        assert_eq!(reg.station_of(&account_of(&board)), Some(RELAYER.to_string()));
        assert!(reg.registration_of(&account_of(&board)).unwrap().active);
        assert_eq!(reg.registration_count(), 1);
    }

    #[test]
    fn an_implicit_owner_must_sign_with_its_own_key() {
        let (board, victim, attacker) = (key(1), key(2), key(3));
        let owner = account_of(&victim); // the account being impersonated
        let p = params(declaration(&board, &owner, "B", NOW_S, &[]), &board, &attacker, CONTRACT); // attacker's own wallet
        assert!(err(check(&p)).contains("not the key of this implicit account"));
    }

    #[test]
    fn a_named_owner_is_accepted_and_left_to_the_reader() {
        let (board, wallet) = (key(1), key(2));
        let p = params(declaration(&board, "alice.testnet", "B", NOW_S, &[]), &board, &wallet, CONTRACT);
        assert!(check(&p).is_ok(), "a contract cannot read access keys; readers must verify");
    }

    #[test]
    fn board_account_must_derive_from_the_key() {
        let (board, wallet) = (key(1), key(2));
        let d = declaration(&board, &account_of(&wallet), "B", NOW_S, &[("board_account", &"00".repeat(32))]);
        assert!(err(check(&params(d, &board, &wallet, CONTRACT))).contains("board_account must be the hex of board_pubkey"));
    }

    #[test]
    fn board_did_must_derive_from_the_key() {
        let (board, wallet) = (key(1), key(2));
        let d = declaration(&board, &account_of(&wallet), "B", NOW_S, &[("board_did", "did:near:other")]);
        assert!(err(check(&params(d, &board, &wallet, CONTRACT))).contains("board_did must be did:near:<board_account>"));
    }

    #[test]
    fn the_declaration_must_be_signed_by_the_board_not_the_relayer() {
        let (board, wallet, relayer_key) = (key(1), key(2), key(9));
        let d = declaration(&board, &account_of(&wallet), "B", NOW_S, &[]);
        let mut p = params(d, &board, &wallet, CONTRACT);
        p.station_signature = hex_lower(&relayer_key.sign(p.declaration.as_bytes()).to_bytes());
        p.station_pubkey = near_key(&relayer_key); // the relayer signing as if it were the board
        assert!(err(check(&p)).contains("signed by the board's own key"));
    }

    #[test]
    fn a_wrong_board_signature_is_rejected() {
        let (board, wallet, other) = (key(1), key(2), key(9));
        let mut p = params(declaration(&board, &account_of(&wallet), "B", NOW_S, &[]), &board, &wallet, CONTRACT);
        p.station_signature = hex_lower(&other.sign(p.declaration.as_bytes()).to_bytes());
        assert!(err(check(&p)).contains("board signature does not match"));
    }

    #[test]
    fn a_wrong_owner_signature_is_rejected() {
        let (board, wallet, other) = (key(1), key(2), key(9));
        let mut p = params(declaration(&board, "alice.testnet", "B", NOW_S, &[]), &board, &wallet, CONTRACT);
        p.operator_signature = hex_lower(&other.sign(b"something else").to_bytes());
        assert!(err(check(&p)).contains("owner signature does not match"));
    }

    #[test]
    fn a_declaration_changed_after_signing_is_rejected() {
        let (board, wallet) = (key(1), key(2));
        let mut p = params(declaration(&board, &account_of(&wallet), "B", NOW_S, &[]), &board, &wallet, CONTRACT);
        p.declaration = p.declaration.replace("\"endpoint\":\"cloud\"", "\"endpoint\":\"evil\"");
        assert!(err(check(&p)).contains("signature does not match"));
    }

    #[test]
    fn the_declaration_must_name_the_sender() {
        let (board, wallet) = (key(1), key(2));
        let d = declaration(&board, &account_of(&wallet), "B", NOW_S, &[("station", "someone-else.testnet")]);
        assert!(err(check(&params(d, &board, &wallet, CONTRACT))).contains("must name the account that sends the transaction"));
    }

    #[test]
    fn the_owner_signature_is_bound_to_this_contract() {
        let (board, wallet) = (key(1), key(2));
        let d = declaration(&board, &account_of(&wallet), "B", NOW_S, &[("operator_recipient", "other.testnet")]);
        assert!(err(check(&params(d, &board, &wallet, "other.testnet"))).contains("must be made for this contract"));
    }

    #[test]
    fn a_stale_or_future_declaration_is_rejected() {
        let (board, wallet) = (key(1), key(2));
        let owner = account_of(&wallet);
        let old = params(declaration(&board, &owner, "B", NOW_S - MAX_AGE_SECONDS - 1, &[]), &board, &wallet, CONTRACT);
        assert!(err(check(&old)).contains("too old"));
        let future = params(declaration(&board, &owner, "B", NOW_S + MAX_FUTURE_SECONDS + 1, &[]), &board, &wallet, CONTRACT);
        assert!(err(check(&future)).contains("dated in the future"));
    }

    #[test]
    fn malformed_input_is_an_error_not_a_crash() {
        let (board, wallet) = (key(1), key(2));
        let good = params(declaration(&board, &account_of(&wallet), "B", NOW_S, &[]), &board, &wallet, CONTRACT);
        let mut p = good.clone();
        p.declaration = "not json".to_string();
        assert!(check(&p).is_err());
        let mut p = good.clone();
        p.station_signature = "zz".to_string();
        assert!(check(&p).is_err());
        let mut p = good.clone();
        p.operator_pubkey = "ed25519:!!!".to_string();
        assert!(check(&p).is_err());
        let mut p = good.clone();
        p.operator_nonce = "00".to_string();
        assert!(err(check(&p)).contains("32 bytes"));
        let mut p = good;
        p.declaration = "x".repeat(MAX_DECLARATION_BYTES + 1);
        assert!(err(check(&p)).contains("too large"));
    }

    #[test]
    fn an_invalid_owner_account_id_is_rejected() {
        let (board, wallet) = (key(1), key(2));
        for bad in ["", "A", "Alice.testnet", "a..b", ".a", "a.", "has space.near", &"a".repeat(65)] {
            let d = declaration(&board, bad, "B", NOW_S, &[]);
            assert!(check(&params(d, &board, &wallet, CONTRACT)).is_err(), "owner {:?} should be rejected", bad);
        }
    }

    // ------------------------------------------------------------------ the state

    #[test]
    fn an_old_declaration_cannot_be_replayed() {
        let (board, wallet) = (key(1), key(2));
        let owner = account_of(&wallet);
        let mut reg = Registry::new();
        let first = params(declaration(&board, &owner, "B", NOW_S, &[]), &board, &wallet, CONTRACT);
        register(&mut reg, first.clone(), NOW_S).unwrap();
        // the same signed declaration, sent again
        assert!(err(register(&mut reg, first, NOW_S)).contains("not newer"));
    }

    #[test]
    fn a_board_that_changes_hands_leaves_its_previous_owner() {
        let (board, a, b) = (key(1), key(2), key(3));
        let (owner_a, owner_b) = (account_of(&a), account_of(&b));
        let mut reg = Registry::new();
        register(&mut reg, params(declaration(&board, &owner_a, "B", NOW_S, &[]), &board, &a, CONTRACT), NOW_S).unwrap();
        register(&mut reg, params(declaration(&board, &owner_b, "B", NOW_S + 60, &[]), &board, &b, CONTRACT), NOW_S + 60).unwrap();
        assert_eq!(reg.registrations_for(&owner_a).len(), 0);
        assert_eq!(reg.registrations_for(&owner_b).len(), 1);
        assert_eq!(reg.owner_of(&account_of(&board)), Some(owner_b));
        assert_eq!(reg.registration_count(), 1);
    }

    #[test]
    fn reusing_a_serial_does_not_overwrite_another_board() {
        // The old design keyed by serial: registering "JetsonNano00000001" with your own key deleted
        // the real board's registration. Now the serial is only a label.
        let (real, intruder, w1, w2) = (key(1), key(5), key(2), key(3));
        let (o1, o2) = (account_of(&w1), account_of(&w2));
        let mut reg = Registry::new();
        register(&mut reg, params(declaration(&real, &o1, "JetsonNano00000001", NOW_S, &[]), &real, &w1, CONTRACT), NOW_S).unwrap();
        register(&mut reg, params(declaration(&intruder, &o2, "JetsonNano00000001", NOW_S, &[]), &intruder, &w2, CONTRACT), NOW_S).unwrap();
        assert_eq!(reg.registrations_for(&o1).len(), 1, "the real board is still registered");
        assert_eq!(reg.registrations_for(&o2).len(), 1);
        assert_eq!(reg.registration_count(), 2);
    }

    #[test]
    fn an_owner_has_a_bounded_number_of_boards() {
        let wallet = key(2);
        let owner = account_of(&wallet);
        let mut reg = Registry::new();
        for i in 0..MAX_BOARDS_PER_OWNER {
            let board = key(10 + i as u8);
            register(&mut reg, params(declaration(&board, &owner, "B", NOW_S, &[]), &board, &wallet, CONTRACT), NOW_S).unwrap();
        }
        let extra = key(200);
        let p = params(declaration(&extra, &owner, "B", NOW_S, &[]), &extra, &wallet, CONTRACT);
        assert!(err(register(&mut reg, p, NOW_S)).contains("too many boards"));
    }

    #[test]
    fn deactivate_by_the_owner_or_the_relayer_only() {
        let (board, wallet) = (key(1), key(2));
        let owner = account_of(&wallet);
        let account = account_of(&board);
        let mut reg = Registry::new();
        register(&mut reg, params(declaration(&board, &owner, "B", NOW_S, &[]), &board, &wallet, CONTRACT), NOW_S).unwrap();

        assert!(err(reg.deactivate_by("stranger.testnet", &account)).contains("only the owner or the relayer"));
        assert!(reg.registration_of(&account).unwrap().active, "a stranger changed nothing");

        assert_eq!(reg.deactivate_by(RELAYER, &account).unwrap().0, "B");
        assert!(!reg.registration_of(&account).unwrap().active);
        assert!(err(reg.deactivate_by(RELAYER, "ffff")).contains("unknown board"));
    }

    // ------------------------------------------------------------------ helpers

    #[test]
    fn nep413_payload_matches_the_spec() {
        let nonce = vec![0u8; 32];
        let payload = nep413_payload("hi", &nonce, "myapp.com");
        // tag (u32 LE) + message + nonce + recipient + Option::None
        assert_eq!(&payload[0..4], &[0x9D, 0x01, 0x00, 0x80]);
        assert_eq!(&payload[4..8], &[2, 0, 0, 0]);
        assert_eq!(&payload[8..10], b"hi");
        assert_eq!(&payload[10..42], &[0u8; 32]);
        assert_eq!(&payload[42..46], &[9, 0, 0, 0]);
        assert_eq!(&payload[46..55], b"myapp.com");
        assert_eq!(payload[55], 0, "callbackUrl is None");
        assert_eq!(payload.len(), 56);
    }

    #[test]
    fn hex_round_trip() {
        assert_eq!(try_hex("00ff10").unwrap(), vec![0, 255, 16]);
        assert_eq!(try_hex("00 FF 10").unwrap(), vec![0, 255, 16]);
        assert!(try_hex("abc").is_err());
        assert_eq!(hex_lower(&[0, 255, 16]), "00ff10");
    }

    #[test]
    fn account_ids() {
        assert!(is_implicit_account(&"ab".repeat(32)));
        assert!(!is_implicit_account("alice.testnet"));
        assert!(!is_implicit_account(&"AB".repeat(32)));
        assert!(is_valid_account_id("alice.testnet"));
        assert!(is_valid_account_id(&"ab".repeat(32)));
        assert!(is_valid_account_id("registry-v2.neardesk-op-7708.testnet"));
    }
}
