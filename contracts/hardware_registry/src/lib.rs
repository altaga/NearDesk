//! NearDesk hardware registry (v2): the on-chain contract.
//!
//! This file is only the layer between the NEAR runtime and the rules. Everything that decides
//! whether a registration is valid (the board's own key as its identity, the board and owner
//! signatures, replay and freshness, what can and cannot be checked about the owner) lives in the
//! `registry-core` crate, documented there and tested exhaustively with real Ed25519 signatures:
//! `contracts/registry_core`.
//!
//! The contract supplies the chain's clock, sender and signature primitives, stores the registry,
//! and logs NEP-297 style events so indexers can follow it.

use borsh::{BorshDeserialize, BorshSerialize};
use near_sdk::{env, near_bindgen, PanicOnDefault};
use registry_core::{Host, RegisterParams, Registration, Registry};

/// The chain, as the rules see it.
struct ChainHost;

impl Host for ChainHost {
    fn now_seconds(&self) -> u64 {
        env::block_timestamp() / 1_000_000_000
    }
    fn contract_id(&self) -> String {
        env::current_account_id().to_string()
    }
    fn relayer(&self) -> String {
        env::predecessor_account_id().to_string()
    }
    fn ed25519_verify(&self, signature: &[u8; 64], message: &[u8], key: &[u8; 32]) -> bool {
        env::ed25519_verify(signature, message, key)
    }
    fn sha256(&self, data: &[u8]) -> Vec<u8> {
        env::sha256(data)
    }
}

#[near_bindgen(contract_state)]
#[derive(BorshDeserialize, BorshSerialize, PanicOnDefault)]
pub struct HardwareRegistry {
    registry: Registry,
}

#[near_bindgen]
impl HardwareRegistry {
    #[init]
    pub fn new() -> Self {
        HardwareRegistry { registry: Registry::new() }
    }

    /// Register a board for an owner.
    ///
    /// The caller is the relayer (it pays the gas): the transaction proves which account sent it,
    /// and the declaration must name that account. The board's own signature and the owner's
    /// NEP-413 signature must both cover the declaration.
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
        let params = RegisterParams {
            declaration,
            station_signature,
            station_pubkey,
            operator_signature,
            operator_pubkey,
            operator_nonce,
            operator_recipient,
        };
        match self.registry.register(&ChainHost, params, env::block_height()) {
            Ok((board_account, board_id, owner)) => log_event("register", &board_account, &board_id, &owner),
            Err(reason) => env::panic_str(&reason),
        }
    }

    /// Retire a board. Its owner can, and so can the relayer that registered it.
    pub fn deactivate(&mut self, board_account: String) {
        let caller = env::predecessor_account_id().to_string();
        match self.registry.deactivate_by(&caller, &board_account) {
            Ok((board_id, owner)) => log_event("deactivate", &board_account, &board_id, &owner),
            Err(reason) => env::panic_str(&reason),
        }
    }

    /// Every registration of one owner.
    pub fn registrations_for(&self, owner: String) -> Vec<Registration> {
        self.registry.registrations_for(&owner)
    }

    /// Every registration, whoever the owner is.
    pub fn all_registrations(&self) -> Vec<Registration> {
        self.registry.all_registrations()
    }

    /// The registration of one board, by its account (the hex of its key).
    pub fn registration_of(&self, board_account: String) -> Option<Registration> {
        self.registry.registration_of(&board_account)
    }

    /// Which account owns a board.
    pub fn owner_of(&self, board_account: String) -> Option<String> {
        self.registry.owner_of(&board_account)
    }

    /// Which relayer sent a board's latest registration.
    pub fn station_of(&self, board_account: String) -> Option<String> {
        self.registry.station_of(&board_account)
    }

    /// How many registrations exist.
    pub fn registration_count(&self) -> u64 {
        self.registry.registration_count()
    }
}

/// NEP-297 style event, so indexers can follow the registry without reading every state.
fn log_event(kind: &str, board_account: &str, board_id: &str, owner: &str) {
    env::log_str(&format!(
        "EVENT_JSON:{}",
        serde_json::json!({
            "standard": "neardesk_registry",
            "version": "2.0.0",
            "event": kind,
            "data": { "board_account": board_account, "board_id": board_id, "owner": owner }
        })
    ));
}
