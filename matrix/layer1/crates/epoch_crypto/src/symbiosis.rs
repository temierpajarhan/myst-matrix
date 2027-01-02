//! Multi-texture subjectivity: `SymbioticBinding`, `PolyGenealogy`,
//! `SubjectPassport` and `ErgonomicProfile`.
//!
//! One subject holds up to four textured embodiments at the same time under one
//! graded `CoeffectBudget`. A penalty in `ShadowMemory` or a p99 spike moves
//! metabolic weight from the hurt texture to the other textures of the same
//! subject. Lineage is a Merkle-DAG: `syntrophy_merge(a, b)` crosses two
//! parents into a child whose digest is
//! `BLAKE3(pcd_a || pcd_b || merged_strategy_hash)`.

use std::collections::{BTreeMap, BTreeSet};

use ed25519_dalek::{Signature, Signer, SigningKey, Verifier, VerifyingKey};
use serde_json::{json, Value};

use crate::{CoeffectBudget, RevocationRegistry};

/// The four textures of one subject.
pub const TEXTURES: [&str; 4] = ["traffic", "labor", "memory", "nerve"];

pub fn texture_index(name: &str) -> Option<usize> {
    let lower = name.trim().to_ascii_lowercase();
    let lower = lower.trim_end_matches("-texture");
    for (index, texture) in TEXTURES.iter().enumerate() {
        if *texture == lower {
            return Some(index);
        }
    }
    None
}

/// Multi-textured binding of one subject: four metabolic weights plus one
/// shared graded coeffect budget.
#[derive(Debug, Clone, PartialEq)]
pub struct SymbioticBinding {
    pub subject_id: String,
    /// [traffic, labor, memory, nerve], always normalized to sum 1.0.
    pub weights: [f32; 4],
    pub budget: CoeffectBudget,
    pub used_handoffs: u64,
    pub used_ticks: u64,
    pub used_bytes: u64,
}

impl SymbioticBinding {
    pub fn new(subject_id: impl Into<String>) -> Self {
        Self {
            subject_id: subject_id.into(),
            weights: [0.40, 0.20, 0.20, 0.20],
            budget: CoeffectBudget::default(),
            used_handoffs: 0,
            used_ticks: 0,
            used_bytes: 0,
        }
    }

    pub fn with_weights(subject_id: impl Into<String>, weights: [f32; 4]) -> Self {
        let mut binding = Self::new(subject_id);
        binding.weights = normalize(weights);
        binding
    }

    pub fn texture_weight(&self, texture: &str) -> f32 {
        texture_index(texture).map(|i| self.weights[i]).unwrap_or(0.0)
    }

    pub fn weight(&self, texture: &str) -> f32 {
        self.texture_weight(texture)
    }

    /// Move weight away from one hurt texture to the other textures of the
    /// same subject. `penalty` is in `0.0..=1.0`; total weight stays 1.0.
    pub fn rebalance_on_penalty(&mut self, penalized: &str, penalty: f32) -> [f32; 4] {
        let Some(index) = texture_index(penalized) else {
            return self.weights;
        };
        let penalty = if penalty.is_finite() {
            penalty.clamp(0.0, 1.0)
        } else {
            0.0
        };
        let current = self.weights;
        let delta = (current[index] * penalty).max(0.0);
        let mut next = current;
        next[index] = (current[index] - delta).max(0.0);
        let others: f32 = (0..4).filter(|i| *i != index).map(|i| current[i]).sum();
        if others > 1e-6 {
            for i in 0..4 {
                if i != index {
                    next[i] = current[i] + delta * (current[i] / others);
                }
            }
        } else {
            for i in 0..4 {
                if i != index {
                    next[i] = 1.0 / 3.0;
                }
            }
        }
        self.weights = normalize(next);
        self.weights
    }

    pub fn rebalance_on_shadow_burn(&mut self, texture: &str, penalty: f32) -> [f32; 4] {
        self.rebalance_on_penalty(texture, penalty)
    }

    pub fn rebalance_on_p99(&mut self, texture: &str, p99_rtt_ms: f32) -> [f32; 4] {
        let penalty = if p99_rtt_ms.is_finite() {
            (p99_rtt_ms / 500.0).clamp(0.0, 1.0)
        } else {
            0.0
        };
        self.rebalance_on_penalty(texture, penalty)
    }

    /// Alias kept for callers that say "spill".
    pub fn spill(&mut self, from: &str, penalty: f32) -> [f32; 4] {
        self.rebalance_on_penalty(from, penalty)
    }

    pub fn total_weight(&self) -> f32 {
        self.weights.iter().sum()
    }

    pub fn dominant_texture(&self) -> &'static str {
        let mut best = 0usize;
        for i in 1..4 {
            if self.weights[i] > self.weights[best] {
                best = i;
            }
        }
        TEXTURES[best]
    }

    pub fn active_textures(&self) -> Vec<&'static str> {
        (0..4)
            .filter(|i| self.weights[*i] > 0.0)
            .map(|i| TEXTURES[i])
            .collect()
    }

    pub fn can_spend(&self, handoffs: u64, ticks: u64, bytes: u64) -> bool {
        self.used_handoffs + handoffs <= self.budget.max_handoffs
            && self.used_ticks + ticks <= self.budget.max_ticks
            && self.used_bytes + bytes <= self.budget.max_bytes
    }

    pub fn spend(&mut self, handoffs: u64, ticks: u64, bytes: u64) -> bool {
        if !self.can_spend(handoffs, ticks, bytes) {
            return false;
        }
        self.used_handoffs += handoffs;
        self.used_ticks += ticks;
        self.used_bytes += bytes;
        true
    }

    pub fn to_json(&self) -> Value {
        json!({
            "subject_id": self.subject_id,
            "weights": self.weights,
            "textures": {
                "traffic": self.weights[0],
                "labor": self.weights[1],
                "memory": self.weights[2],
                "nerve": self.weights[3],
            },
            "budget": {
                "max_handoffs": self.budget.max_handoffs,
                "max_ticks": self.budget.max_ticks,
                "max_bytes": self.budget.max_bytes,
            },
            "used": {
                "handoffs": self.used_handoffs,
                "ticks": self.used_ticks,
                "bytes": self.used_bytes,
            },
        })
    }
}

fn normalize(mut weights: [f32; 4]) -> [f32; 4] {
    for value in weights.iter_mut() {
        if !value.is_finite() || *value < 0.0 {
            *value = 0.0;
        }
    }
    let total: f32 = weights.iter().sum();
    if total <= 1e-6 {
        return [0.25; 4];
    }
    for value in weights.iter_mut() {
        *value /= total;
    }
    weights
}

/// `BLAKE3(pcd_a || pcd_b || merged_strategy_hash)` for syntrophy crossover.
pub fn syntrophy_digest(
    parent_a: &[u8; 32],
    parent_b: &[u8; 32],
    merged_strategy_hash: &[u8; 32],
) -> [u8; 32] {
    let mut hasher = blake3::Hasher::new();
    hasher.update(parent_a);
    hasher.update(parent_b);
    hasher.update(merged_strategy_hash);
    *hasher.finalize().as_bytes()
}

/// Free-function `syntrophy_merge(parent_a, parent_b)` as in the spec.
pub fn syntrophy_merge(
    parent_a: &[u8; 32],
    parent_b: &[u8; 32],
    merged_strategy_hash: &[u8; 32],
) -> [u8; 32] {
    syntrophy_digest(parent_a, parent_b, merged_strategy_hash)
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct GenealogyNode {
    pub pcd_digest: [u8; 32],
    /// One parent for mitosis, two parents for a syntrophy crossover.
    pub parents: Vec<[u8; 32]>,
    pub strategy_hash: [u8; 32],
    pub gen: u64,
    /// Every absorbed ancestor, transitive closure.
    pub ancestors: BTreeSet<[u8; 32]>,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct PolyGenealogy {
    nodes: BTreeMap<[u8; 32], GenealogyNode>,
}

impl PolyGenealogy {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn register_root(&mut self, pcd_digest: [u8; 32], strategy_hash: [u8; 32], gen: u64) -> [u8; 32] {
        let mut ancestors = BTreeSet::new();
        ancestors.insert(pcd_digest);
        self.nodes.insert(
            pcd_digest,
            GenealogyNode {
                pcd_digest,
                parents: Vec::new(),
                strategy_hash,
                gen,
                ancestors,
            },
        );
        pcd_digest
    }

    pub fn add_root(&mut self, pcd_digest: [u8; 32], gen: u64) -> [u8; 32] {
        self.register_root(pcd_digest, [0u8; 32], gen)
    }

    pub fn register_child(
        &mut self,
        parent_a: [u8; 32],
        parent_b: Option<[u8; 32]>,
        merged_strategy_hash: [u8; 32],
        gen: u64,
    ) -> [u8; 32] {
        let digest = match parent_b {
            Some(pre_b) => syntrophy_digest(&parent_a, &pre_b, &merged_strategy_hash),
            None => syntrophy_digest(&parent_a, &[0u8; 32], &merged_strategy_hash),
        };
        let mut ancestors = BTreeSet::new();
        ancestors.insert(digest);
        ancestors.insert(parent_a);
        if let Some(node) = self.nodes.get(&parent_a) {
            ancestors.extend(node.ancestors.iter().copied());
        }
        if let Some(pre_b) = parent_b {
            ancestors.insert(pre_b);
            if let Some(node) = self.nodes.get(&pre_b) {
                ancestors.extend(node.ancestors.iter().copied());
            }
        }
        let mut parents = vec![parent_a];
        if let Some(pre_b) = parent_b {
            parents.push(pre_b);
        }
        self.nodes.insert(
            digest,
            GenealogyNode {
                pcd_digest: digest,
                parents,
                strategy_hash: merged_strategy_hash,
                gen,
                ancestors,
            },
        );
        digest
    }

    /// Syntrophy merge of two different textures/parents in the DAG.
    pub fn syntrophy_merge(
        &mut self,
        parent_a: [u8; 32],
        parent_b: [u8; 32],
        merged_strategy_hash: [u8; 32],
    ) -> [u8; 32] {
        let gen = self
            .nodes
            .get(&parent_a)
            .map(|n| n.gen)
            .unwrap_or(0)
            .max(self.nodes.get(&parent_b).map(|n| n.gen).unwrap_or(0))
            + 1;
        self.register_child(parent_a, Some(parent_b), merged_strategy_hash, gen)
    }

    pub fn node(&self, digest: &[u8; 32]) -> Option<&GenealogyNode> {
        self.nodes.get(digest)
    }

    pub fn ancestors(&self, digest: &[u8; 32]) -> BTreeSet<[u8; 32]> {
        self.nodes
            .get(digest)
            .map(|node| node.ancestors.clone())
            .unwrap_or_default()
    }

    pub fn is_ancestor(&self, ancestor: &[u8; 32], descendant: &[u8; 32]) -> bool {
        ancestor != descendant && self.ancestors(descendant).contains(ancestor)
    }

    /// Casimir Gap for a DAG epoch: true when the candidate is not an absorbed
    /// ancestor and not revoked in the registry.
    pub fn casimir_gap_ok(&self, candidate: &[u8; 32], revoked: &RevocationRegistry) -> bool {
        if revoked.is_digest_revoked(candidate) {
            return false;
        }
        // Reject any node that is already absorbed as an ancestor by an
        // existing DAG node (a crossover absorbs both parents).
        for node in self.nodes.values() {
            if &node.pcd_digest != candidate && node.ancestors.contains(candidate) {
                return false;
            }
        }
        true
    }

    /// Absorb the full ancestor set of a crossover into the revocation registry,
    /// so no absorbed parent can ever run again.
    pub fn absorb_ancestors(
        &self,
        child: &[u8; 32],
        revoked: &mut RevocationRegistry,
    ) -> Vec<[u8; 32]> {
        let mut absorbed = Vec::new();
        if let Some(node) = self.nodes.get(child) {
            for ancestor in &node.ancestors {
                if ancestor != child && revoked.absorb_digest(*ancestor) {
                    absorbed.push(*ancestor);
                }
            }
        }
        absorbed
    }

    pub fn len(&self) -> usize {
        self.nodes.len()
    }

    pub fn is_empty(&self) -> bool {
        self.nodes.is_empty()
    }
}

/// Pair of public keys of one subject: Iroh Ed25519 + Nostr secp256k1 x-only
/// plus the Biscuit root fingerprint.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SubjectPubkey {
    pub iroh_ed25519: [u8; 32],
    pub nostr_secp256k1: String,
    pub biscuit_root: String,
}

impl SubjectPubkey {
    pub fn new(
        iroh_ed25519: [u8; 32],
        nostr_secp256k1: impl Into<String>,
        biscuit_root: impl Into<String>,
    ) -> Self {
        Self {
            iroh_ed25519,
            nostr_secp256k1: nostr_secp256k1.into(),
            biscuit_root: biscuit_root.into(),
        }
    }
}

/// Proactive action of a live subject in the network.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LiveSubjectAct {
    pub kind: String,
    pub at: u64,
    pub subject_id: String,
    pub payload_hash: [u8; 32],
    pub signature: Vec<u8>,
}

impl LiveSubjectAct {
    pub fn canonical_bytes(&self) -> Vec<u8> {
        let mut out = Vec::new();
        out.extend_from_slice(b"layer1/act/v1|");
        out.extend_from_slice(self.kind.as_bytes());
        out.push(b'|');
        out.extend_from_slice(self.subject_id.as_bytes());
        out.push(b'|');
        out.extend_from_slice(&self.at.to_be_bytes());
        out.extend_from_slice(&self.payload_hash);
        out
    }

    pub fn sign(
        kind: impl Into<String>,
        subject_id: impl Into<String>,
        at: u64,
        payload_hash: [u8; 32],
        signing_key: &SigningKey,
    ) -> Self {
        let subject_id = subject_id.into();
        let mut act = Self {
            kind: kind.into(),
            at,
            subject_id,
            payload_hash,
            signature: Vec::new(),
        };
        act.signature = signing_key.sign(&act.canonical_bytes()).to_bytes().to_vec();
        act
    }

    pub fn verify(&self, verifying_key: &VerifyingKey) -> bool {
        if self.signature.len() != 64 {
            return false;
        }
        let mut sig_bytes = [0u8; 64];
        sig_bytes.copy_from_slice(&self.signature);
        let signature = Signature::from_bytes(&sig_bytes);
        verifying_key
            .verify(&self.canonical_bytes(), &signature)
            .is_ok()
    }
}

/// Environment that decides the physical ergonomics of one embodiment.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct ErgonomicEnv {
    pub edge_isolate: bool,
    pub wasm_only: bool,
    pub has_net_admin: bool,
    pub tmpfs_exec: bool,
    pub full_container: bool,
    pub native_host: bool,
}

/// Physical form of an embodiment.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ErgonomicProfile {
    EdgeIsolate,
    NativeHost,
    ContainerFull,
    P2PMicroKernel,
}

impl Default for ErgonomicProfile {
    fn default() -> Self {
        Self::EdgeIsolate
    }
}

impl ErgonomicProfile {
    pub const NAMES: [&'static str; 4] = [
        "Edge-Isolate",
        "Native-Host",
        "Container-Full",
        "P2P-Micro-Kernel",
    ];

    pub fn as_str(&self) -> &'static str {
        match self {
            Self::EdgeIsolate => "Edge-Isolate",
            Self::NativeHost => "Native-Host",
            Self::ContainerFull => "Container-Full",
            Self::P2PMicroKernel => "P2P-Micro-Kernel",
        }
    }

    pub fn from_str(text: &str) -> Option<Self> {
        match text.trim().to_ascii_lowercase().as_str() {
            "edge-isolate" | "edge_isolate" | "edge" | "wasm" => Some(Self::EdgeIsolate),
            "native-host" | "native_host" | "native" => Some(Self::NativeHost),
            "container-full" | "container_full" | "container" => Some(Self::ContainerFull),
            "p2p-micro-kernel" | "p2p_micro_kernel" | "p2p" | "micro-kernel" => {
                Some(Self::P2PMicroKernel)
            }
            _ => None,
        }
    }

    /// One subject picks its physical form from the environment.
    pub fn select(env: &ErgonomicEnv) -> Self {
        if env.edge_isolate || env.wasm_only {
            return Self::EdgeIsolate;
        }
        if env.full_container && env.tmpfs_exec && env.has_net_admin {
            return Self::ContainerFull;
        }
        if env.native_host {
            return Self::NativeHost;
        }
        if env.tmpfs_exec || env.has_net_admin {
            return Self::ContainerFull;
        }
        Self::P2PMicroKernel
    }

    pub fn from_env(env: &ErgonomicEnv) -> Self {
        Self::select(env)
    }

    pub fn choose(
        edge_isolate: bool,
        wasm_only: bool,
        has_net_admin: bool,
        tmpfs_exec: bool,
        full_container: bool,
        native_host: bool,
    ) -> Self {
        Self::select(&ErgonomicEnv {
            edge_isolate,
            wasm_only,
            has_net_admin,
            tmpfs_exec,
            full_container,
            native_host,
        })
    }
}

/// Cryptographic passport of one live subject.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SubjectPassport {
    pub subject_id: String,
    pub subject_pubkey: SubjectPubkey,
    pub pcd_digest: [u8; 32],
    pub active_textures: Vec<String>,
    pub live_acts: Vec<LiveSubjectAct>,
    pub ergonomic_profile: ErgonomicProfile,
    pub gen: u64,
    /// Ed25519 public key that signs the passport.
    pub signing_pubkey: [u8; 32],
    pub signature: Vec<u8>,
}

impl SubjectPassport {
    pub fn new(
        subject_id: impl Into<String>,
        subject_pubkey: SubjectPubkey,
        pcd_digest: [u8; 32],
        active_textures: Vec<String>,
    ) -> Self {
        Self {
            subject_id: subject_id.into(),
            subject_pubkey,
            pcd_digest,
            active_textures,
            live_acts: Vec::new(),
            ergonomic_profile: ErgonomicProfile::default(),
            gen: 1,
            signing_pubkey: [0u8; 32],
            signature: Vec::new(),
        }
    }

    pub fn canonical_bytes(&self) -> Vec<u8> {
        let mut out = Vec::new();
        out.extend_from_slice(b"layer1/subject-passport/v1|");
        out.extend_from_slice(self.subject_id.as_bytes());
        out.push(b'|');
        out.extend_from_slice(&self.subject_pubkey.iroh_ed25519);
        out.push(b'|');
        out.extend_from_slice(self.subject_pubkey.nostr_secp256k1.as_bytes());
        out.push(b'|');
        out.extend_from_slice(self.subject_pubkey.biscuit_root.as_bytes());
        out.push(b'|');
        out.extend_from_slice(&self.pcd_digest);
        out.push(b'|');
        out.extend_from_slice(&self.gen.to_be_bytes());
        out.push(b'|');
        out.extend_from_slice(self.ergonomic_profile.as_str().as_bytes());
        for texture in &self.active_textures {
            out.push(b'|');
            out.extend_from_slice(texture.as_bytes());
        }
        for act in &self.live_acts {
            out.push(b';');
            out.extend_from_slice(&act.canonical_bytes());
        }
        out
    }

    pub fn sign(&mut self, signing_key: &SigningKey) {
        self.signing_pubkey = signing_key.verifying_key().to_bytes();
        self.signature = signing_key.sign(&self.canonical_bytes()).to_bytes().to_vec();
    }

    pub fn add_act(&mut self, act: LiveSubjectAct, signing_key: &SigningKey) {
        if act.signature.is_empty() {
            let signed = LiveSubjectAct::sign(
                act.kind,
                act.subject_id,
                act.at,
                act.payload_hash,
                signing_key,
            );
            self.live_acts.push(signed);
        } else {
            self.live_acts.push(act);
        }
        self.sign(signing_key);
    }

    pub fn with_act(mut self, act: LiveSubjectAct, signing_key: &SigningKey) -> Self {
        self.add_act(act, signing_key);
        self
    }

    pub fn verify_signature(&self) -> bool {
        if self.signature.len() != 64 {
            return false;
        }
        let Ok(verifying_key) = VerifyingKey::from_bytes(&self.signing_pubkey) else {
            return false;
        };
        let mut sig_bytes = [0u8; 64];
        sig_bytes.copy_from_slice(&self.signature);
        let signature = Signature::from_bytes(&sig_bytes);
        verifying_key
            .verify(&self.canonical_bytes(), &signature)
            .is_ok()
    }

    pub fn verify(&self) -> bool {
        if !self.verify_signature() {
            return false;
        }
        let Ok(verifying_key) = VerifyingKey::from_bytes(&self.signing_pubkey) else {
            return false;
        };
        self.live_acts.iter().all(|act| act.verify(&verifying_key))
    }

    pub fn pubkey_hex(&self) -> String {
        hex::encode(self.signing_pubkey)
    }

    pub fn pcd_digest_hex(&self) -> String {
        hex::encode(self.pcd_digest)
    }

    /// Rebuild a passport from its JSON form (used by verifiers).
    pub fn from_json(value: &Value) -> Option<Self> {
        let subject_id = value.get("subject_id")?.as_str()?.to_string();
        let sp = value.get("subject_pubkey")?;
        let iroh_ed25519 = hex_array32(sp.get("iroh_ed25519")?.as_str()?)?;
        let subject_pubkey = SubjectPubkey::new(
            iroh_ed25519,
            sp.get("nostr_secp256k1")?.as_str()?,
            sp.get("biscuit_root")?.as_str()?,
        );
        let pcd_digest = hex_array32(value.get("pcd_digest")?.as_str()?)?;
        let gen = value.get("gen")?.as_u64()?;
        let active_textures = value
            .get("active_textures")?
            .as_array()?
            .iter()
            .filter_map(|v| v.as_str().map(str::to_string))
            .collect();
        let ergonomic_profile =
            ErgonomicProfile::from_str(value.get("ergonomic_profile")?.as_str()?)?;
        let mut live_acts = Vec::new();
        if let Some(acts) = value.get("live_acts").and_then(|v| v.as_array()) {
            for act in acts {
                live_acts.push(LiveSubjectAct {
                    kind: act.get("kind")?.as_str()?.to_string(),
                    at: act.get("at")?.as_u64()?,
                    subject_id: act.get("subject_id")?.as_str()?.to_string(),
                    payload_hash: hex_array32(act.get("payload_hash")?.as_str()?)?,
                    signature: hex::decode(act.get("signature")?.as_str()?).ok()?,
                });
            }
        }
        let signing_pubkey = hex_array32(value.get("signing_pubkey")?.as_str()?)?;
        let signature = hex::decode(value.get("signature")?.as_str()?).ok()?;
        Some(Self {
            subject_id,
            subject_pubkey,
            pcd_digest,
            active_textures,
            live_acts,
            ergonomic_profile,
            gen,
            signing_pubkey,
            signature,
        })
    }

    pub fn to_json(&self) -> Value {
        json!({
            "schema": "subject-passport/v1",
            "subject_id": self.subject_id,
            "subject_pubkey": {
                "iroh_ed25519": hex::encode(self.subject_pubkey.iroh_ed25519),
                "nostr_secp256k1": self.subject_pubkey.nostr_secp256k1,
                "biscuit_root": self.subject_pubkey.biscuit_root,
            },
            "pcd_digest": self.pcd_digest_hex(),
            "gen": self.gen,
            "active_textures": self.active_textures,
            "ergonomic_profile": self.ergonomic_profile.as_str(),
            "live_acts": self.live_acts.iter().map(|act| json!({
                "kind": act.kind,
                "at": act.at,
                "subject_id": act.subject_id,
                "payload_hash": hex::encode(act.payload_hash),
                "signature": hex::encode(&act.signature),
            })).collect::<Vec<_>>(),
            "signing_pubkey": self.pubkey_hex(),
            "signature": hex::encode(&self.signature),
        })
    }
}

fn hex_array32(text: &str) -> Option<[u8; 32]> {
    let bytes = hex::decode(text).ok()?;
    if bytes.len() != 32 {
        return None;
    }
    let mut out = [0u8; 32];
    out.copy_from_slice(&bytes);
    Some(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn symbiotic_binding_spills_weight_between_four_textures() {
        let mut binding = SymbioticBinding::new("subject-a");
        let before = binding.weights;
        assert_eq!(before.iter().sum::<f32>(), 1.0);
        let after = binding.rebalance_on_penalty("traffic", 0.5);
        assert!(after[0] < before[0], "hurt texture must shrink");
        assert!((after.iter().sum::<f32>() - 1.0).abs() < 1e-5);
        assert!(after[2] > before[2] || after[3] > before[3] || after[1] > before[1]);
        // No weight is lost and identity is preserved.
        assert_eq!(binding.subject_id, "subject-a");
        assert!(binding.total_weight() > 0.99);
    }

    #[test]
    fn symbiotic_binding_shadow_memory_spills_weight_to_other_textures() {
        let mut binding = SymbioticBinding::with_weights("subject-a", [0.4, 0.2, 0.2, 0.2]);
        // ShadowMemory penalty on the `memory` texture: weight moves to traffic, labor, nerve.
        let after = binding.rebalance_on_shadow_burn("memory", 0.5);
        assert!(after[2] < 0.2, "memory must shrink on ShadowMemory");
        assert!(after[0] > 0.4 || after[1] > 0.2 || after[3] > 0.2);
        assert!((after.iter().sum::<f32>() - 1.0).abs() < 1e-5);
        assert!(binding.spend(1, 10, 1024));
        assert!(!binding.can_spend(10_000, 0, 0));
    }

    #[test]
    fn poly_genealogy_syntrophy_merge_is_blake3_of_both_parents() {
        let mut dag = PolyGenealogy::new();
        let a = [1u8; 32];
        let b = [2u8; 32];
        let strategy = [3u8; 32];
        dag.register_root(a, [0u8; 32], 1);
        dag.register_root(b, [0u8; 32], 1);
        let child = dag.syntrophy_merge(a, b, strategy);
        let expected = syntrophy_digest(&a, &b, &strategy);
        assert_eq!(child, expected);
        let mut raw = Vec::new();
        raw.extend_from_slice(&a);
        raw.extend_from_slice(&b);
        raw.extend_from_slice(&strategy);
        assert_eq!(child, *blake3::hash(&raw).as_bytes());
        assert!(dag.is_ancestor(&a, &child));
        assert!(dag.is_ancestor(&b, &child));
    }

    #[test]
    fn casimir_gap_rejects_both_absorbed_parents() {
        let mut dag = PolyGenealogy::new();
        let a = [4u8; 32];
        let b = [5u8; 32];
        let strategy = [6u8; 32];
        dag.register_root(a, [0u8; 32], 1);
        dag.register_root(b, [0u8; 32], 1);
        let child = dag.syntrophy_merge(a, b, strategy);
        let mut registry = RevocationRegistry::new();
        let absorbed = dag.absorb_ancestors(&child, &mut registry);
        assert!(absorbed.contains(&a));
        assert!(absorbed.contains(&b));
        assert!(!dag.casimir_gap_ok(&a, &registry));
        assert!(!dag.casimir_gap_ok(&b, &registry));
        assert!(dag.casimir_gap_ok(&child, &registry));
    }

    #[test]
    fn subject_passport_signature_and_live_act_verify() {
        let key = SigningKey::from_bytes(&[9u8; 32]);
        let pubkey = SubjectPubkey::new(key.verifying_key().to_bytes(), "nostr-pub", "biscuit-root");
        let mut passport = SubjectPassport::new(
            "subject-a",
            pubkey,
            [7u8; 32],
            vec!["traffic".into(), "nerve".into()],
        );
        let act = LiveSubjectAct::sign("nostr:kind30078", "subject-a", 100, [8u8; 32], &key);
        passport.add_act(act, &key);
        assert!(passport.verify());
        assert!(passport.verify_signature());
        // Tamper the DAG root: the signature must fail.
        let mut tampered = passport.clone();
        tampered.pcd_digest[0] ^= 1;
        assert!(!tampered.verify_signature());
        // JSON roundtrip keeps the signature valid.
        let roundtrip = SubjectPassport::from_json(&passport.to_json()).unwrap();
        assert!(roundtrip.verify());
        assert_eq!(roundtrip.pcd_digest, passport.pcd_digest);
    }

    #[test]
    fn ergonomic_profile_switches_with_environment() {
        let edge = ErgonomicEnv { edge_isolate: true, ..Default::default() };
        assert_eq!(ErgonomicProfile::select(&edge), ErgonomicProfile::EdgeIsolate);
        let native = ErgonomicEnv { native_host: true, ..Default::default() };
        assert_eq!(ErgonomicProfile::select(&native), ErgonomicProfile::NativeHost);
        let container = ErgonomicEnv {
            full_container: true,
            tmpfs_exec: true,
            has_net_admin: true,
            ..Default::default()
        };
        assert_eq!(ErgonomicProfile::select(&container), ErgonomicProfile::ContainerFull);
        let p2p = ErgonomicEnv::default();
        assert_eq!(ErgonomicProfile::select(&p2p), ErgonomicProfile::P2PMicroKernel);
    }
}
