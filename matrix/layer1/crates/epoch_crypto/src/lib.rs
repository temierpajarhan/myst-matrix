//! Epoch identities, key isolation and capability checks for the Layer 1 bus.
//!
//! Three jobs:
//! * `EpochId` — a `(node_id, gen, pcd_digest)` triple on blake3 with HKDF key
//!   isolation per epoch. A key from `gen` never opens data from `gen+1`.
//! * `SlotAuthority` — offline `biscuit-auth` tokens bound to a slot
//!   (`grant(node, gen)`), with TTL and attenuation blocks. Revocation of
//!   `gen+1` lives in a compact bitstring registry (`RevocationRegistry`).
//! * `blind_grant` — `umbral-pre` threshold proxy re-encryption: capsule for
//!   Alice re-encrypted by proxies for Bob, without the proxy reading data.

pub mod reversible_distill;
pub mod symbiosis;
pub use symbiosis::*;

use std::collections::BTreeSet;

use biscuit_auth::builder::AuthorizerBuilder;
use biscuit_auth::{Algorithm, Biscuit, BlockBuilder, PrivateKey, PublicKey};
use hkdf::Hkdf;
use sha2::Sha256;
use umbral_pre::{
    decrypt_original, decrypt_reencrypted, encrypt, generate_kfrags, reencrypt, SecretKey, Signer,
};

pub const EPOCH_KEY_LEN: usize = 32;

/// A slot on the bus: one node, one generation, one proof-of-content digest.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EpochId {
    pub node_id: String,
    pub gen: u64,
    pub pcd_digest: [u8; 32],
}

impl EpochId {
    /// Digest of a `state-bundle` payload (blake3, 32 bytes).
    pub fn pcd_digest(payload: &[u8]) -> [u8; 32] {
        *blake3::hash(payload).as_bytes()
    }

    pub fn new(node_id: impl Into<String>, gen: u64, payload: &[u8]) -> Self {
        Self {
            node_id: node_id.into(),
            gen,
            pcd_digest: Self::pcd_digest(payload),
        }
    }

    /// Slot digest: covers node, generation and payload digest.
    pub fn digest(&self) -> [u8; 32] {
        let mut hasher = blake3::Hasher::new();
        hasher.update(b"layer1/epoch/v1");
        hasher.update(self.node_id.as_bytes());
        hasher.update(&self.gen.to_be_bytes());
        hasher.update(&self.pcd_digest);
        *hasher.finalize().as_bytes()
    }

    pub fn hex_digest(&self) -> String {
        hex::encode(self.digest())
    }

    /// Per-epoch key. Salt is the payload digest, so a replayed `gen` with other
    /// content derives a different key. The master key never leaves the caller.
    pub fn derive_key(&self, master: &[u8]) -> [u8; EPOCH_KEY_LEN] {
        self.derive_key_labeled(master, b"bus")
    }

    pub fn derive_key_labeled(&self, master: &[u8], label: &[u8]) -> [u8; EPOCH_KEY_LEN] {
        let hk = Hkdf::<Sha256>::new(Some(&self.pcd_digest), master);
        let mut info = Vec::new();
        info.extend_from_slice(b"layer1-epoch-v1|");
        info.extend_from_slice(label);
        info.push(b'|');
        info.extend_from_slice(self.node_id.as_bytes());
        info.push(b'|');
        info.extend_from_slice(&self.gen.to_be_bytes());
        let mut out = [0u8; EPOCH_KEY_LEN];
        hk.expand(&info, &mut out)
            .expect("32 bytes is a valid HKDF-SHA256 output length");
        out
    }
}

/// Deterministic `pcd_digest` over integer projections only.
///
/// Inputs are the generation (`u64`), the distilled logic-CA mask (`u32`) and
/// the 4-bit phases (`u8`, masked to `0..16`). Raw floats never enter the hash,
/// so two nodes agree bit for bit even when a field step differs in the last
/// float bit.
pub fn state_pcd_digest(gen: u64, logic_ca: u32, phases: &[u8]) -> [u8; 32] {
    let mut hasher = blake3::Hasher::new();
    hasher.update(b"layer1/pcd/v1|state");
    hasher.update(&gen.to_be_bytes());
    hasher.update(&logic_ca.to_be_bytes());
    hasher.update(&(phases.len() as u32).to_be_bytes());
    for phase in phases {
        hasher.update(&[phase & 0x0F]);
    }
    *hasher.finalize().as_bytes()
}

/// Proof of Silence: a node must show the same slot digest it committed.
pub fn proof_of_silence(committed: &EpochId, presented: &EpochId) -> bool {
    committed.node_id == presented.node_id
        && committed.gen == presented.gen
        && committed.pcd_digest == presented.pcd_digest
}

/// Compact anti-clone registry. One bit per slot number; 8 KiB covers 65 536
/// slots, which is far more than a node can burn in a month.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct RevocationRegistry {
    slots: BTreeSet<u64>,
    /// DAG-era epochs absorbed by a syntrophy crossover.
    digests: BTreeSet<[u8; 32]>,
}

impl RevocationRegistry {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn revoke(&mut self, slot: u64) -> bool {
        self.slots.insert(slot)
    }

    pub fn is_revoked(&self, slot: u64) -> bool {
        self.slots.contains(&slot)
    }

    /// DAG-epoch revocation: absorb one pcd_digest.
    pub fn absorb_digest(&mut self, digest: [u8; 32]) -> bool {
        self.digests.insert(digest)
    }

    pub fn revoke_digest(&mut self, digest: [u8; 32]) -> bool {
        self.digests.insert(digest)
    }

    pub fn is_digest_revoked(&self, digest: &[u8; 32]) -> bool {
        self.digests.contains(digest)
    }

    pub fn is_absorbed(&self, digest: &[u8; 32]) -> bool {
        self.digests.contains(digest)
    }

    pub fn absorb_ancestors(&mut self, ancestors: impl IntoIterator<Item = [u8; 32]>) -> usize {
        let mut count = 0usize;
        for digest in ancestors {
            if self.digests.insert(digest) {
                count += 1;
            }
        }
        count
    }

    pub fn len(&self) -> usize {
        self.slots.len()
    }

    pub fn is_empty(&self) -> bool {
        self.slots.is_empty()
    }

    /// Dense bitstring, the wire/on-chain form. Little-endian bit order.
    pub fn to_bitstring(&self) -> Vec<u8> {
        let Some(max) = self.slots.iter().next_back().copied() else {
            return Vec::new();
        };
        let mut bits = vec![0u8; (max as usize / 8) + 1];
        for slot in &self.slots {
            bits[*slot as usize / 8] |= 1 << (*slot % 8);
        }
        bits
    }

    pub fn from_bitstring(bits: &[u8]) -> Self {
        let mut registry = Self::new();
        for (byte_index, byte) in bits.iter().enumerate() {
            for bit in 0..8 {
                if byte & (1 << bit) != 0 {
                    registry.revoke((byte_index * 8 + bit) as u64);
                }
            }
        }
        registry
    }
}

/// Resource budget for a graded coeffect (handoffs, ticks, bytes).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct CoeffectBudget {
    pub max_handoffs: u64,
    pub max_ticks: u64,
    pub max_bytes: u64,
}

impl Default for CoeffectBudget {
    fn default() -> Self {
        Self {
            max_handoffs: 1_000,
            max_ticks: 100_000,
            max_bytes: 100_000_000,
        }
    }
}

/// Issues and verifies slot-scoped biscuit tokens. The root key stays here;
/// verifiers only need the public key.
#[derive(Clone)]
pub struct SlotAuthority {
    root: PrivateKey,
    public: PublicKey,
}

#[derive(Debug)]
pub struct Denied(pub String);

impl std::fmt::Display for Denied {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "denied: {}", self.0)
    }
}

impl std::error::Error for Denied {}

fn denied<E: std::fmt::Display>(err: E) -> Denied {
    Denied(err.to_string())
}

impl Default for SlotAuthority {
    fn default() -> Self {
        Self::new()
    }
}

impl SlotAuthority {
    pub fn new() -> Self {
        let root = PrivateKey::new();
        let public = root.public();
        Self { root, public }
    }

    pub fn public_key(&self) -> PublicKey {
        self.public
    }

    /// Shared root key: two processes (issuer and verifier) rebuild the same
    /// authority from one hex seed. No network call is needed.
    pub fn from_root_hex(text: &str) -> Result<Self, Denied> {
        let root = PrivateKey::from_bytes_hex(text.trim(), Algorithm::Ed25519).map_err(denied)?;
        let public = root.public();
        Ok(Self { root, public })
    }

    /// Hex seed of the root key, for the peer process.
    pub fn root_hex(&self) -> String {
        self.root.to_bytes_hex()
    }

    /// Issue a token for `(node_id, gen)` that expires at `now + ttl_secs`.
    pub fn issue(
        &self,
        node_id: &str,
        gen: u64,
        ttl_secs: u64,
        now: u64,
    ) -> Result<Vec<u8>, Denied> {
        let node_id = node_id.replace('"', "");
        let expires = now.saturating_add(ttl_secs);
        let grant = format!("grant(\"{node_id}\", {gen})");
        let slot_gen = format!("slot_gen({gen})");
        let exp = format!("expires({expires})");
        let budget = CoeffectBudget::default();
        let mh = format!("max_handoffs({})", budget.max_handoffs);
        let mt = format!("max_ticks({})", budget.max_ticks);
        let mb = format!("max_bytes({})", budget.max_bytes);
        let epoch = format!("epoch_counter({gen})");
        let token = Biscuit::builder()
            .fact(grant.as_str())
            .map_err(denied)?
            .fact(slot_gen.as_str())
            .map_err(denied)?
            .fact(exp.as_str())
            .map_err(denied)?
            .fact("capability(\"tick\")")
            .map_err(denied)?
            .fact(mh.as_str())
            .map_err(denied)?
            .fact(mt.as_str())
            .map_err(denied)?
            .fact(mb.as_str())
            .map_err(denied)?
            .fact(epoch.as_str())
            .map_err(denied)?
            .build(&self.root)
            .map_err(denied)?;
        token.to_vec().map_err(denied)
    }

    /// Issue a token with an explicit graded coeffect budget.
    pub fn issue_graded(
        &self,
        node_id: &str,
        gen: u64,
        ttl_secs: u64,
        now: u64,
        budget: CoeffectBudget,
    ) -> Result<Vec<u8>, Denied> {
        let node_id = node_id.replace('"', "");
        let expires = now.saturating_add(ttl_secs);
        let grant = format!("grant(\"{node_id}\", {gen})");
        let slot_gen = format!("slot_gen({gen})");
        let exp = format!("expires({expires})");
        let mh = format!("max_handoffs({})", budget.max_handoffs);
        let mt = format!("max_ticks({})", budget.max_ticks);
        let mb = format!("max_bytes({})", budget.max_bytes);
        let epoch = format!("epoch_counter({gen})");
        let token = Biscuit::builder()
            .fact(grant.as_str())
            .map_err(denied)?
            .fact(slot_gen.as_str())
            .map_err(denied)?
            .fact(exp.as_str())
            .map_err(denied)?
            .fact("capability(\"tick\")")
            .map_err(denied)?
            .fact(mh.as_str())
            .map_err(denied)?
            .fact(mt.as_str())
            .map_err(denied)?
            .fact(mb.as_str())
            .map_err(denied)?
            .fact(epoch.as_str())
            .map_err(denied)?
            .build(&self.root)
            .map_err(denied)?;
        token.to_vec().map_err(denied)
    }

    /// Verify with graded coeffect budgets. `used_*` are the resources already
    /// consumed in this epoch; exceeding any budget rejects the token.
    pub fn verify_graded(
        &self,
        token_bytes: &[u8],
        node_id: &str,
        gen: u64,
        now: u64,
        revoked: &RevocationRegistry,
        used_handoffs: u64,
        used_ticks: u64,
        used_bytes: u64,
    ) -> Result<(), Denied> {
        if revoked.is_revoked(gen) {
            return Err(Denied(format!("slot {gen} is revoked")));
        }
        let token = Biscuit::from(token_bytes, self.public).map_err(denied)?;
        let node_id = node_id.replace('"', "");
        let code = format!(
            "request_node(\"{node_id}\");\nrequest_gen({gen});\nnow({now});\n\
             used_handoffs({used_handoffs});\nused_ticks({used_ticks});\nused_bytes({used_bytes});\n\
             allow if grant($n, $g), request_node($n), request_gen($g);\n\
             check if expires($e), now($t), $t <= $e;\n\
             check if slot_gen($g), request_gen($g);\n\
             check if max_handoffs($m), used_handoffs($u), $u <= $m;\n\
             check if max_ticks($m), used_ticks($u), $u <= $m;\n\
             check if max_bytes($m), used_bytes($u), $u <= $m;"
        );
        let mut authorizer = AuthorizerBuilder::new()
            .code(&code)
            .map_err(denied)?
            .build(&token)
            .map_err(denied)?;
        authorizer.authorize().map(|_| ()).map_err(denied)
    }

    /// Offline attenuation: the holder narrows the token further. Cannot widen.
    pub fn attenuate(
        &self,
        token_bytes: &[u8],
        required_capability: &str,
    ) -> Result<Vec<u8>, Denied> {
        let capability = required_capability.replace('"', "");
        let token = Biscuit::from(token_bytes, self.public).map_err(denied)?;
        let check_text = format!("check if capability(\"{capability}\")");
        let block = BlockBuilder::new()
            .check(check_text.as_str())
            .map_err(denied)?;
        let narrowed = token.append(block).map_err(denied)?;
        narrowed.to_vec().map_err(denied)
    }

    /// Verify: signature, slot binding, TTL and the revocation registry.
    pub fn verify(
        &self,
        token_bytes: &[u8],
        node_id: &str,
        gen: u64,
        now: u64,
        revoked: &RevocationRegistry,
    ) -> Result<(), Denied> {
        if revoked.is_revoked(gen) {
            return Err(Denied(format!("slot {gen} is revoked")));
        }
                let token = Biscuit::from(token_bytes, self.public).map_err(denied)?;
        let node_id = node_id.replace('"', "");
        let code = format!(
            "request_node(\"{node_id}\");\nrequest_gen({gen});\nnow({now});\n\
             allow if grant($n, $g), request_node($n), request_gen($g);\n\
             check if expires($e), now($t), $t <= $e;\n\
             check if slot_gen($g), request_gen($g);"
        );
        let mut authorizer = AuthorizerBuilder::new()
            .code(&code)
            .map_err(denied)?
            .build(&token)
            .map_err(denied)?;
        authorizer.authorize().map(|_| ()).map_err(denied)
    }
}

/// Result of the threshold re-encryption demo. Contains only public handles and
/// the decrypted plaintext for the receiving party.
#[derive(Debug, Clone)]
pub struct BlindGrant {
    pub plaintext: Vec<u8>,
    pub shares: usize,
    pub threshold: usize,
    /// True when a proxy holding only the capsule, cfragment and no keys cannot
    /// read the payload.
    pub proxy_blind: bool,
}

/// Full Umbral flow `A -> proxies -> B`. No proxy key can decrypt the payload.
pub fn blind_grant(
    plaintext: &[u8],
    threshold: usize,
    shares: usize,
) -> Result<BlindGrant, Denied> {
    if threshold == 0 || threshold > shares || shares > 8 {
        return Err(Denied("invalid (threshold, shares) pair".into()));
    }
    let alice_sk = SecretKey::random();
    let alice_pk = alice_sk.public_key();
    let signer = Signer::new(SecretKey::random());
    let bob_sk = SecretKey::random();
    let bob_pk = bob_sk.public_key();

    let (capsule, ciphertext) = encrypt(&alice_pk, plaintext).map_err(denied)?;

    // A proxy that only holds the capsule cannot open it.
    let proxy_sk = SecretKey::random();
    let proxy_blind = decrypt_original(&proxy_sk, &capsule, &ciphertext).is_err();

    let kfrags = generate_kfrags(&alice_sk, &bob_pk, &signer, threshold, shares, true, true);
    let mut cfrags = Vec::with_capacity(threshold);
    // generate_kfrags already returns verified fragments.
    for verified_kfrag in kfrags.into_iter().take(threshold) {
        cfrags.push(reencrypt(&capsule, verified_kfrag.clone()));
    }

    let opened = decrypt_reencrypted(&bob_sk, &alice_pk, &capsule, cfrags, &ciphertext)
        .map_err(denied)?;
    if opened.as_ref() != plaintext {
        return Err(Denied("umbral roundtrip mismatch".into()));
    }
    Ok(BlindGrant {
        plaintext: opened.to_vec(),
        shares,
        threshold,
        proxy_blind,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn payload() -> Vec<u8> {
        b"state-bundle: gen=7, capsule=00112233".to_vec()
    }

    #[test]
    fn epoch_keys_are_isolated_per_generation() {
        let data = payload();
        let g7 = EpochId::new("node-01", 7, &data);
        let g8 = EpochId::new("node-01", 8, &data);
        let master = b"master-key-for-tests-0123456789";
        assert_ne!(g7.derive_key(master), g8.derive_key(master));
        assert_eq!(g7.derive_key(master), g7.derive_key(master));
        assert_ne!(g7.hex_digest(), g8.hex_digest());
        assert!(proof_of_silence(&g7, &g7.clone()));
        assert!(!proof_of_silence(&g7, &g8));
    }

    #[test]
    fn pcd_digest_is_integer_only_and_gen_sensitive() {
        let phases: Vec<u8> = (0..256u32).map(|i| (i % 16) as u8).collect();
        let base = state_pcd_digest(7, 0x0000_ffff, &phases);
        assert_eq!(base, state_pcd_digest(7, 0x0000_ffff, &phases));
        // High nibbles are masked out: only 4-bit phases matter.
        let noisy: Vec<u8> = phases.iter().map(|p| p | 0xF0).collect();
        assert_eq!(base, state_pcd_digest(7, 0x0000_ffff, &noisy));
        assert_ne!(base, state_pcd_digest(8, 0x0000_ffff, &phases));
        assert_ne!(base, state_pcd_digest(7, 0x0000_fffe, &phases));
    }

    #[test]
    fn revocation_bitstring_roundtrip() {
        let mut registry = RevocationRegistry::new();
        registry.revoke(8);
        registry.revoke(40);
        assert!(registry.is_revoked(8));
        assert!(!registry.is_revoked(9));
        let bits = registry.to_bitstring();
        assert_eq!(RevocationRegistry::from_bitstring(&bits), registry);
        assert_eq!(bits.len(), 6);
    }

    #[test]
    fn biscuit_token_is_slot_bound_and_expires() {
        let authority = SlotAuthority::new();
        let now = 1_000;
        let token = authority.issue("node-01", 7, 300, now).unwrap();

        let registry = RevocationRegistry::new();
        assert!(authority.verify(&token, "node-01", 7, now + 10, &registry).is_ok());
        // Other node or other generation must be rejected.
        assert!(authority.verify(&token, "node-02", 7, now + 10, &registry).is_err());
        assert!(authority.verify(&token, "node-01", 8, now + 10, &registry).is_err());
        // TTL.
        assert!(authority.verify(&token, "node-01", 7, now + 301, &registry).is_err());
    }

    #[test]
    fn shared_root_hex_lets_a_second_process_verify_tokens() {
        let issuer = SlotAuthority::new();
        let verifier = SlotAuthority::from_root_hex(&issuer.root_hex()).unwrap();
        let token = issuer.issue("nodeA", 2, 600, 4_900).unwrap();
        let registry = RevocationRegistry::new();
        assert!(verifier.verify(&token, "nodeA", 2, 5_000, &registry).is_ok());
        // A rogue authority cannot sign for the shared root.
        let rogue = SlotAuthority::new();
        let forged = rogue.issue("nodeA", 2, 600, 4_900).unwrap();
        assert!(verifier.verify(&forged, "nodeA", 2, 5_000, &registry).is_err());
    }

    #[test]
    fn graded_coeffect_rejects_exhausted_budget() {
        let authority = SlotAuthority::new();
        let budget = CoeffectBudget {
            max_handoffs: 2,
            max_ticks: 5,
            max_bytes: 100,
        };
        let token = authority.issue_graded("node-01", 7, 600, 5, budget).unwrap();
        let registry = RevocationRegistry::new();
        // Within budget: ok.
        assert!(authority
            .verify_graded(&token, "node-01", 7, 6, &registry, 1, 2, 50)
            .is_ok());
        // Exceed handoffs.
        assert!(authority
            .verify_graded(&token, "node-01", 7, 6, &registry, 3, 2, 50)
            .is_err());
        // Exceed ticks.
        assert!(authority
            .verify_graded(&token, "node-01", 7, 6, &registry, 1, 10, 50)
            .is_err());
        // Exceed bytes.
        assert!(authority
            .verify_graded(&token, "node-01", 7, 6, &registry, 1, 2, 200)
            .is_err());
    }

    #[test]
    fn biscuit_attenuation_narrows_and_revocation_blocks_gen_plus_one() {
        let authority = SlotAuthority::new();
        let token = authority.issue("node-01", 7, 600, 5).unwrap();
        let narrowed = authority.attenuate(&token, "tick").unwrap();
        let registry = RevocationRegistry::new();
        assert!(authority.verify(&narrowed, "node-01", 7, 6, &registry).is_ok());

        let mut revoked = RevocationRegistry::new();
        revoked.revoke(8); // clone at gen+1 is dead
        assert!(authority.verify(&token, "node-01", 8, 6, &revoked).is_err());
    }

    #[test]
    fn umbral_blind_reencryption_never_reveals_payload_to_proxy() {
        let grant = blind_grant(b"cap-42 / epoch key", 2, 3).unwrap();
        assert_eq!(grant.plaintext, b"cap-42 / epoch key");
        assert!(grant.proxy_blind);
        assert_eq!((grant.threshold, grant.shares), (2, 3));
    }

    #[test]
    fn umbral_rejects_bad_threshold() {
        assert!(blind_grant(b"x", 0, 3).is_err());
        assert!(blind_grant(b"x", 4, 3).is_err());
    }
}
