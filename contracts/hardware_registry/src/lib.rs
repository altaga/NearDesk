//! NearDesk hardware registry.
//!
//! A registry of the hardware an operator has paired with their NEAR account,
//! anchored on chain. Nobody central keeps it: the contract stores what the
//! station declares, the operator consents to, and anyone can read it back
//! and check the signatures.
//!
//! # What a registration proves
//!
//! A registration is only accepted when **both** parties sign the very same
//! canonical declaration bytes:
//!
//! - the **station** signs them with its own Ed25519 key (plain signature
//!   over the bytes) and the transaction must come from that same account,
//!   so the chain itself proves the station asked for this;
//! - the **operator** signs them with a NEP-413 signature (the standard NEAR
//!   wallet signature), so nobody can attach hardware to an account that did
//!   not consent.
//!
//! The contract verifies both signatures with the `ed25519_verify` host
//! function. It does not check that the public keys belong to the accounts:
//! that is checked by whoever reads the registry, against the chain's access
//! key list.
//!
//! # The declaration
//!
//! A canonical JSON document (sorted keys, no whitespace) that both sides
//! sign byte for byte:
//!
//! ```json
//! {
//!   "board_id": "jetson-orin-01",
//!   "endpoint": "http://192.168.55.1:8000",
//!   "hardware_type": "jetson_orin_nano",
//!   "issued_at": 1794500000,
//!   "kind": "neardesk.hardware.declaration.v1",
//!   "network": "testnet",
//!   "operator_nonce": "<hex of 32 bytes>",
//!   "operator_recipient": "<contract account id>",
//!   "owner": "<operator account id>",
//!   "station": "<station account id>"
//! }
//! ```

use std::collections::HashMap;

use borsh::{BorshDeserialize, BorshSerialize};
use schemars::JsonSchema;
use near_sdk::serde::{Deserialize, Serialize};
use near_sdk::{env, near_bindgen, AccountId, PanicOnDefault};

/// NEP-413 domain separation tag: 2^31 + 413.
const NEP413_TAG: u32 = 2147484061;

/// The declaration kind this contract understands.
const DECLARATION_KIND: &str = "neardesk.hardware.declaration.v1";

/// One piece of hardware paired with one operator.
#[derive(BorshDeserialize, BorshSerialize, Serialize, Deserialize, JsonSchema, Clone, Debug)]
pub struct Registration {
    pub board_id: String,
    pub owner: String,
    pub station: String,
    pub hardware_type: String,
    pub endpoint: String,
    pub network: String,
    /// The exact canonical JSON both parties signed.
    pub declaration: String,
    /// Hex encoded Ed25519 signature of the station over `declaration`.
    pub station_signature: String,
    pub station_pubkey: String,
    /// Hex encoded NEP-413 signature of the operator over `declaration`.
    pub operator_signature: String,
    pub operator_pubkey: String,
    /// Hex encoded 32 byte nonce used in the operator's NEP-413 payload.
    pub operator_nonce: String,
    /// The NEP-413 recipient (the audience) the operator signed for.
    pub operator_recipient: String,
    /// Block height where the registration landed.
    pub registered_at: u64,
    pub active: bool,
}

#[near_bindgen(contract_state)]
#[derive(BorshDeserialize, BorshSerialize, PanicOnDefault)]
pub struct HardwareRegistry {
    /// owner account -> its registrations
    registrations: HashMap<AccountId, Vec<Registration>>,
    /// board id -> the account that owns it (a board has one owner)
    board_owner: HashMap<String, AccountId>,
    /// board id -> the station that declared it
    board_station: HashMap<String, AccountId>,
}

#[near_bindgen]
impl HardwareRegistry {
    #[init]
    pub fn new() -> Self {
        HardwareRegistry {
            registrations: HashMap::new(),
            board_owner: HashMap::new(),
            board_station: HashMap::new(),
        }
    }

    /// Register a piece of hardware for an operator.
    ///
    /// The caller is the station: the transaction itself proves which account
    /// declared the hardware, and the station's signature over the canonical
    /// declaration proves which key it used.
    pub fn register(
        &mut self,
        declaration: String,
        station_signature: String,
        station_pubkey: String,
        operator_signature: String,
        operator_pubkey: String,
        operator_nonce: String,
        operator_recipient: String,
    ) {
        let station = env::predecessor_account_id();

        let parsed: serde_json::Value =
            serde_json::from_str(&declaration).expect("declaration must be valid JSON");
        assert_eq!(
            parsed["kind"].as_str().unwrap_or(""),
            DECLARATION_KIND,
            "unknown declaration kind"
        );

        // The station is whoever sent the transaction. The declaration may
        // name it, but it never decides it: the chain does.
        let declared_station = parsed.get("station").and_then(|v| v.as_str()).unwrap_or("");
        if !declared_station.is_empty() {
            assert_eq!(
                declared_station,
                station.as_str(),
                "the transaction must come from the station that declares the hardware"
            );
        }

        let owner: AccountId = parsed["owner"]
            .as_str()
            .expect("declaration has no owner")
            .parse()
            .expect("owner is not a valid account id");
        let board_id = parsed["board_id"]
            .as_str()
            .expect("declaration has no board_id")
            .to_string();
        let hardware_type = parsed["hardware_type"].as_str().unwrap_or("unknown").to_string();
        let endpoint = parsed["endpoint"].as_str().unwrap_or("").to_string();
        let network = parsed["network"].as_str().unwrap_or("testnet").to_string();

        // The station signed the declaration bytes with its own key.
        let station_key = public_key_bytes(&station_pubkey);
        let station_sig = signature_bytes(&station_signature);
        assert!(
            env::ed25519_verify(&station_sig, declaration.as_bytes(), &station_key),
            "the station signature does not match the declaration"
        );

        // The operator consented with a NEP-413 signature over the same bytes.
        let operator_key = public_key_bytes(&operator_pubkey);
        let nonce = bytes_from_hex(&operator_nonce);
        assert_eq!(nonce.len(), 32, "the NEP-413 nonce must be 32 bytes");
        let digest = env::sha256(&nep413_payload(&declaration, &nonce, &operator_recipient));
        let operator_sig = signature_bytes(&operator_signature);
        assert!(
            env::ed25519_verify(&operator_sig, &digest, &operator_key),
            "the operator signature does not match the declaration"
        );

        // One board, one owner: a new declaration replaces the previous one.
        if let Some(previous_owner) = self.board_owner.get(&board_id) {
            if let Some(list) = self.registrations.get_mut(previous_owner) {
                list.retain(|entry| entry.board_id != board_id);
            }
        }

        let registration = Registration {
            board_id: board_id.clone(),
            owner: owner.to_string(),
            station: station.to_string(),
            hardware_type,
            endpoint,
            network,
            declaration,
            station_signature,
            station_pubkey,
            operator_signature,
            operator_pubkey,
            operator_nonce,
            operator_recipient,
            registered_at: env::block_height(),
            active: true,
        };

        let list = self.registrations.entry(owner.clone()).or_default();
        list.retain(|entry| entry.board_id != board_id);
        list.push(registration);
        self.board_owner.insert(board_id.clone(), owner);
        self.board_station.insert(board_id, station);
    }

    /// The operator retires a device (the station can do it too).
    pub fn deactivate(&mut self, board_id: String) {
        let caller = env::predecessor_account_id();
        let owner = self
            .board_owner
            .get(&board_id)
            .cloned()
            .expect("unknown board id");
        let list = self
            .registrations
            .get_mut(&owner)
            .expect("owner has no registrations");
        for entry in list.iter_mut() {
            if entry.board_id == board_id {
                assert!(
                    caller == owner || caller == entry.station,
                    "only the owner or the station can deactivate a board"
                );
                entry.active = false;
            }
        }
    }

    /// Every registration of one operator.
    pub fn registrations_for(&self, owner: String) -> Vec<Registration> {
        let owner: AccountId = match owner.parse() {
            Ok(account) => account,
            Err(_) => return Vec::new(),
        };
        self.registrations.get(&owner).cloned().unwrap_or_default()
    }

    /// Every registration, whoever the owner is.
    pub fn all_registrations(&self) -> Vec<Registration> {
        let mut out: Vec<Registration> = Vec::new();
        for list in self.registrations.values() {
            out.extend(list.iter().cloned());
        }
        out
    }

    /// Which account declared a board.
    pub fn station_of(&self, board_id: String) -> Option<String> {
        self.board_station.get(&board_id).map(|account| account.to_string())
    }

    /// Which account owns a board.
    pub fn owner_of(&self, board_id: String) -> Option<String> {
        self.board_owner.get(&board_id).map(|account| account.to_string())
    }

    /// How many registrations exist.
    pub fn registration_count(&self) -> u64 {
        self.registrations.values().map(|list| list.len() as u64).sum()
    }
}

/// The NEP-413 payload: domain tag + Borsh(Payload).
fn nep413_payload(message: &str, nonce: &[u8], recipient: &str) -> Vec<u8> {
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
fn bytes_from_hex(value: &str) -> Vec<u8> {
    let cleaned: String = value.trim().chars().filter(|c| !c.is_whitespace()).collect();
    assert!(cleaned.len() % 2 == 0, "hex string has an odd length");
    let mut out: Vec<u8> = Vec::with_capacity(cleaned.len() / 2);
    let bytes = cleaned.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        let chunk = std::str::from_utf8(&bytes[i..i + 2]).expect("hex string is valid utf8");
        out.push(u8::from_str_radix(chunk, 16).expect("hex string is valid hex"));
        i += 2;
    }
    out
}

/// Hex encoded Ed25519 signature -> raw bytes.
fn signature_bytes(value: &str) -> [u8; 64] {
    let bytes = bytes_from_hex(value);
    assert_eq!(bytes.len(), 64, "an Ed25519 signature is 64 bytes");
    bytes.try_into().expect("64 bytes")
}

/// `ed25519:<base58>` (or plain base58) -> the 32 raw key bytes.
fn public_key_bytes(value: &str) -> [u8; 32] {
    let cleaned = value.trim();
    let cleaned = cleaned.strip_prefix("ed25519:").unwrap_or(cleaned);
    let decoded = near_sdk::bs58::decode(cleaned)
        .into_vec()
        .expect("the public key is not valid base58");
    assert_eq!(decoded.len(), 32, "an Ed25519 public key is 32 bytes");
    decoded.try_into().expect("32 bytes")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn borsh_string_is_length_prefixed() {
        assert_eq!(borsh_string("hi"), vec![2, 0, 0, 0, b'h', b'i']);
        assert_eq!(borsh_string(""), vec![0, 0, 0, 0]);
    }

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
        assert_eq!(bytes_from_hex("00ff10"), vec![0, 255, 16]);
        assert_eq!(bytes_from_hex("00 FF 10"), vec![0, 255, 16]);
    }
}
