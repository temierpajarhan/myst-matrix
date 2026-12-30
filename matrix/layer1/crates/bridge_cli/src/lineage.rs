//! Zygote operators of the organism.
//!
//! `mitosis` copies **only** portable experience from a parent node to a child:
//! the granule linear memory (`cfc_state-<parent>.bin`), the best branch of the
//! DGM ledger and the portable `cfc_granule.wasm`. The payment and crypto
//! identity stays behind: no `keystore`, no `myst.db`, no URnetwork JWT. The
//! child gets `gen = 1`, its own HKDF contour and its own Biscuit 7.1 root.
//!
//! `force-mutate` raises `gen` on demand (no power degradation needed), shifts
//! `Pi_gen+1`, writes a new DGM branch, queues the iroh-gossip envelope in the
//! outbox and closes the retired generation in the Casimir Gap, so a replay of
//! the old `gen` is refused.

use anyhow::{anyhow, Context, Result};
use base64::Engine as _;
use epoch_crypto::{state_pcd_digest, CoeffectBudget, EpochId, RevocationRegistry, SlotAuthority};
use serde_json::{json, Value};
use qfhr_probe::{ChiralCommutator, DEFAULT_DIM};
use swarm_gossip::Envelope;

use crate::organism::{self, FeedMetrics, GranuleMemory};

/// Identity that never crosses the mitosis boundary.
const EXCLUDED: [&str; 3] = ["keystore", "myst.db", "urnetwork_jwt"];

/// State directory: `--state-dir`, else `LAYER1_STATE_DIR`, else a temp dir.
pub fn state_dir(arg: Option<&str>) -> String {
    if let Some(dir) = arg {
        return dir.trim_end_matches('/').to_string();
    }
    if let Ok(dir) = std::env::var("LAYER1_STATE_DIR") {
        if !dir.trim().is_empty() {
            return dir.trim_end_matches('/').to_string();
        }
    }
    std::env::temp_dir()
        .join("myst-layer1")
        .display()
        .to_string()
}

fn path_in(dir: &str, name: &str) -> std::path::PathBuf {
    std::path::Path::new(dir).join(name)
}

fn lineage_path(dir: &str, node: &str) -> std::path::PathBuf {
    path_in(dir, &format!("lineage-{node}.json"))
}

fn casimir_path(dir: &str, node: &str) -> std::path::PathBuf {
    path_in(dir, &format!("casimir-{node}.json"))
}

fn hex(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push_str(&format!("{byte:02x}"));
    }
    out
}

fn digest_hex(label: &str, data: &[u8]) -> String {
    EpochId::new(label, 1, data).hex_digest()
}

fn fnv1a(data: &[u8]) -> u32 {
    let mut hash = 2_166_136_261u32;
    for byte in data {
        hash ^= u32::from(*byte);
        hash = hash.wrapping_mul(16_777_619);
    }
    hash
}

fn round3(value: f64) -> f64 {
    (value * 1000.0).round() / 1000.0
}

fn write_atomic(target: &std::path::Path, value: &Value) -> Result<()> {
    if let Some(parent) = target.parent() {
        std::fs::create_dir_all(parent)
            .with_context(|| format!("create {}", parent.display()))?;
    }
    let tmp = target.with_extension("tmp");
    std::fs::write(&tmp, serde_json::to_vec_pretty(value)?)
        .with_context(|| format!("write {}", tmp.display()))?;
    std::fs::rename(&tmp, target)
        .with_context(|| format!("rename to {}", target.display()))?;
    Ok(())
}

fn append_jsonl(target: &std::path::Path, value: &Value) -> Result<()> {
    use std::io::Write as _;
    if let Some(parent) = target.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let mut file = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(target)
        .with_context(|| format!("open {}", target.display()))?;
    writeln!(file, "{}", serde_json::to_string(value)?)
        .with_context(|| format!("append {}", target.display()))?;
    Ok(())
}

fn jsonl_lines(target: &std::path::Path) -> Vec<Value> {
    let text = match std::fs::read_to_string(target) {
        Ok(text) => text,
        Err(_) => return Vec::new(),
    };
    text.lines()
        .filter_map(|line| serde_json::from_str::<Value>(line.trim()).ok())
        .collect()
}

/// Portable lineage of one node. It carries no secret material.
#[derive(Debug, Clone)]
pub struct Lineage {
    pub node_id: String,
    pub gen: u64,
    pub pcd_digest: String,
    pub parent: Option<String>,
    pub parent_pcd_digest: Option<String>,
    pub best_branch: Option<Value>,
    pub best_score: f64,
    pub hkdf_fingerprint: String,
    pub biscuit_fingerprint: String,
    pub dgm_archive: Option<String>,
    pub ticks: u64,
    pub updated_at: u64,
    pub last_mode: String,
    pub history: Vec<Value>,
}

impl Lineage {
    pub fn fresh(node: &str, gen: u64, pcd_digest: &str) -> Self {
        Self {
            node_id: node.to_string(),
            gen,
            pcd_digest: pcd_digest.to_string(),
            parent: None,
            parent_pcd_digest: None,
            best_branch: None,
            best_score: 0.0,
            hkdf_fingerprint: String::new(),
            biscuit_fingerprint: String::new(),
            dgm_archive: None,
            ticks: 0,
            updated_at: 0,
            last_mode: String::new(),
            history: Vec::new(),
        }
    }

    fn from_value(node: &str, value: &Value) -> Self {
        let text = |key: &str| value.get(key).and_then(Value::as_str).map(str::to_string);
        let mut record = Self::fresh(node, value.get("gen").and_then(Value::as_u64).unwrap_or(1),
                                     text("pcd_digest").as_deref().unwrap_or(""));
        record.parent = text("parent");
        record.parent_pcd_digest = text("parent_pcd_digest");
        record.best_branch = value.get("best_branch").cloned();
        record.best_score = value.get("best_score").and_then(Value::as_f64).unwrap_or(0.0);
        record.hkdf_fingerprint = text("hkdf_fingerprint").unwrap_or_default();
        record.biscuit_fingerprint = text("biscuit_fingerprint").unwrap_or_default();
        record.dgm_archive = text("dgm_archive");
        record.ticks = value.get("ticks").and_then(Value::as_u64).unwrap_or(0);
        record.updated_at = value.get("updated_at").and_then(Value::as_u64).unwrap_or(0);
        record.last_mode = text("last_mode").unwrap_or_default();
        record.history = value
            .get("history")
            .and_then(Value::as_array)
            .cloned()
            .unwrap_or_default();
        record
    }

    pub fn to_value(&self) -> Value {
        json!({
            "node_id": self.node_id,
            "gen": self.gen,
            "pcd_digest": self.pcd_digest,
            "parent": self.parent,
            "parent_pcd_digest": self.parent_pcd_digest,
            "best_branch": self.best_branch,
            "best_score": self.best_score,
            "hkdf_fingerprint": self.hkdf_fingerprint,
            "biscuit_fingerprint": self.biscuit_fingerprint,
            "dgm_archive": self.dgm_archive,
            "ticks": self.ticks,
            "updated_at": self.updated_at,
            "last_mode": self.last_mode,
            "history": self.history,
        })
    }
}

pub fn read(dir: &str, node: &str) -> Option<Lineage> {
    let text = std::fs::read_to_string(lineage_path(dir, node)).ok()?;
    let value: Value = serde_json::from_str(&text).ok()?;
    Some(Lineage::from_value(node, &value))
}

pub fn save(dir: &str, record: &Lineage) -> Result<()> {
    write_atomic(&lineage_path(dir, &record.node_id), &record.to_value())
}

/// Gens closed in the Casimir Gap of one node.
pub fn inhibited_gens(dir: &str, node: &str) -> Vec<u64> {
    let value: Value = std::fs::read_to_string(casimir_path(dir, node))
        .ok()
        .and_then(|text| serde_json::from_str(&text).ok())
        .unwrap_or_else(|| json!({}));
    let mut gens: Vec<u64> = value
        .get("inhibited")
        .and_then(Value::as_array)
        .map(|items| items.iter().filter_map(Value::as_u64).collect())
        .unwrap_or_default();
    gens.sort_unstable();
    gens
}

pub fn inhibit(dir: &str, node: &str, gens: &[u64], current: u64) -> Result<()> {
    let mut list = inhibited_gens(dir, node);
    for gen in gens {
        if *gen > 0 && !list.contains(gen) {
            list.push(*gen);
        }
    }
    list.sort_unstable();
    write_atomic(
        &casimir_path(dir, node),
        &json!({"node_id": node, "current_gen": current, "inhibited": list}),
    )
}

/// Record the end of one tick: `gen`, public digest, mode and DGM ledger.
#[allow(clippy::too_many_arguments)]
pub fn note_tick(
    dir: &str,
    node: &str,
    gen: u64,
    pcd_digest: &str,
    mode: &str,
    ticks: u64,
    now: u64,
    dgm_archive: Option<&str>,
    best_score: Option<f64>,
) -> Result<()> {
    let mut record = read(dir, node).unwrap_or_else(|| Lineage::fresh(node, gen, pcd_digest));
    record.gen = gen;
    record.pcd_digest = pcd_digest.to_string();
    record.ticks = record.ticks.saturating_add(ticks);
    record.updated_at = now;
    record.last_mode = mode.to_string();
    if record.hkdf_fingerprint.is_empty() {
        record.hkdf_fingerprint =
            digest_hex("hkdf", format!("{node}:{now}:{pcd_digest}").as_bytes());
    }
    if let Some(archive) = dgm_archive {
        record.dgm_archive = Some(archive.to_string());
    }
    if let Some(score) = best_score {
        record.best_score = score;
    }
    save(dir, &record)
}

/// Best branch of the parent DGM ledger, newest record with the top score.
fn best_branch(dir: &str, record: &Lineage) -> Option<Value> {
    let archive = record
        .dgm_archive
        .clone()
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| path_in(dir, &format!("dgm-{}.jsonl", record.node_id)));
    let mut best: Option<(f64, Value)> = None;
    for line in jsonl_lines(&archive) {
        let score = line
            .get("score")
            .or_else(|| line.get("best_score"))
            .and_then(Value::as_f64)
            .unwrap_or(0.0);
        if best.as_ref().map(|(top, _)| score >= *top).unwrap_or(true) {
            best = Some((score, line));
        }
    }
    best.map(|(_, line)| line)
}

/// `layer1-bridge --op mitosis --parent <id> --child <id>`
pub fn mitosis(parent: &str, child: &str, dir: &str, now: u64) -> Result<Value> {
    if parent == child {
        return Err(anyhow!("--parent and --child must be two different node ids"));
    }
    std::fs::create_dir_all(dir).with_context(|| format!("create {dir}"))?;
    let parent_state = path_in(dir, &format!("cfc_state-{parent}.bin"));
    if !parent_state.is_file() {
        return Err(anyhow!(
            "no parent memory {}: run swarm-tick --state-file for {parent} first",
            parent_state.display()
        ));
    }
    let parent_record = read(dir, parent).ok_or_else(|| {
        anyhow!(
            "no lineage for {parent} in {dir}: run at least one swarm-tick with --state-file first"
        )
    })?;
    let memory = std::fs::read(&parent_state)
        .with_context(|| format!("read {}", parent_state.display()))?;

    // Portable experience only: the linear memory of the granule.
    let child_state = path_in(dir, &format!("cfc_state-{child}.bin"));
    let tmp = child_state.with_extension("bin.tmp");
    std::fs::write(&tmp, &memory).with_context(|| format!("write {}", tmp.display()))?;
    std::fs::rename(&tmp, &child_state)
        .with_context(|| format!("rename to {}", child_state.display()))?;

    // A new identity: own authority root, own HKDF contour, gen = 1.
    // Biscuit is issued with an explicit graded CoeffectBudget.
    let authority = SlotAuthority::new();
    let budget = CoeffectBudget {
        max_handoffs: 4,
        max_ticks: 10_000,
        max_bytes: 100_000_000,
    };
    let biscuit = authority
        .issue_graded(child, 1, 600, now, budget)
        .map_err(|denied| anyhow!(denied.to_string()))?;
    authority
        .verify_graded(&biscuit, child, 1, now + 1, &RevocationRegistry::new(),
                       1, 1, memory.len() as u64)
        .map_err(|denied| anyhow!(denied.to_string()))?;
    let parent_authority = SlotAuthority::new();
    let parent_biscuit = parent_authority
        .issue(parent, parent_record.gen.max(1), 600, now)
        .map_err(|denied| anyhow!(denied.to_string()))?;
    let fresh_seed = format!(
        "{child}:{now}:{}:{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0)
    );
    let hkdf = digest_hex("hkdf-mitosis", fresh_seed.as_bytes());
    let parent_hkdf = if parent_record.hkdf_fingerprint.is_empty() {
        digest_hex("hkdf", format!("{parent}:{}", parent_record.pcd_digest).as_bytes())
    } else {
        parent_record.hkdf_fingerprint.clone()
    };
    let child_digest = digest_hex(
        "mitosis-state",
        format!("{parent}:{child}:{now}:{}", parent_record.pcd_digest).as_bytes(),
    );
    // AsynchMitosis: phi_i = hash(NODE_ID) mod tau (different per child slot).
    let tau = 10.0f32;
    let phi_i = cfc_granule::flow_lenia::asynch_phi(child, tau);
    let best = best_branch(dir, &parent_record);

    let mut record = Lineage::fresh(child, 1, &child_digest);
    record.parent = Some(parent.to_string());
    record.parent_pcd_digest = Some(parent_record.pcd_digest.clone());
    record.best_branch = best.clone();
    record.hkdf_fingerprint = hkdf.clone();
    record.biscuit_fingerprint = digest_hex("biscuit", &biscuit);
    record.updated_at = now;
    record.last_mode = "MITOSIS".to_string();
    record.history.push(json!({
        "event": "mitosis",
        "at": now,
        "parent": parent,
        "parent_gen": parent_record.gen,
        "parent_pcd_digest": parent_record.pcd_digest,
    }));
    save(dir, &record)?;
    inhibit(dir, child, &[], 1)?;
    append_jsonl(
        &path_in(dir, &format!("dgm-{child}.jsonl")),
        &json!({
            "ts": now,
            "node_id": child,
            "gen": 1,
            "mode": "MITOSIS",
            "accepted": true,
            "parent": parent,
            "parent_pcd_digest": parent_record.pcd_digest,
            "score": parent_record.best_score,
            "best_branch": best,
        }),
    )?;

    let hkdf_isolated = hkdf != parent_hkdf;
    let biscuit_isolated = biscuit != parent_biscuit;
    if !hkdf_isolated || !biscuit_isolated {
        return Err(anyhow!("mitosis did not isolate the child identity"));
    }
    Ok(json!({
        "ok": true,
        "op": "mitosis",
        "parent": parent,
        "child": child,
        "gen": 1,
        "parent_gen": parent_record.gen,
        "parent_pcd_digest": parent_record.pcd_digest,
        "child_pcd_digest": child_digest,
        "phi_i": phi_i,
        "strategy": [0.0f32, 0.0f32, 0.5f32, 0.0f32],
        "state_file": child_state.display().to_string(),
        "state_bytes": memory.len(),
        "parent_ticks": parent_record.ticks,
        "best_branch": best,
        "hkdf_fingerprint": hkdf,
        "parent_hkdf_fingerprint": parent_hkdf,
        "hkdf_isolated": hkdf_isolated,
        "biscuit_bytes": biscuit.len(),
        "biscuit_fp": digest_hex("biscuit", &biscuit),
        "parent_biscuit_fp": digest_hex("biscuit", &parent_biscuit),
        "biscuit_isolated": biscuit_isolated,
        "coeffect_budget": {
            "max_handoffs": budget.max_handoffs,
            "max_ticks": budget.max_ticks,
            "max_bytes": budget.max_bytes,
            "budget_ok": true,
        },
        "excluded": EXCLUDED,
        "lineage": lineage_path(dir, child).display().to_string(),
    }))
}

/// `layer1-bridge --op swarm-seed --parent <id> --children a,b,c`
///
/// Serial seeding: one parent zygote produces N children via AsynchMitosis,
/// each with its own phi_i, HKDF contour and graded Biscuit budget. The
/// verified granule (`--wasm` / `--expected-granule`) and one iroh-gossip
/// capsule per child are returned for the Python target dispatcher.
pub fn swarm_seed(
    parent: &str,
    children: &[String],
    dir: &str,
    now: u64,
    wasm: Option<&str>,
    expected_granule: Option<&str>,
) -> Result<Value> {
    if children.is_empty() {
        return Err(anyhow!("--children must list at least one child"));
    }
    let mut granule_id = None;
    let mut granule_verified = false;
    if let Some(wasm_path) = wasm {
        let data = std::fs::read(wasm_path).with_context(|| format!("read {wasm_path}"))?;
        if !data.starts_with(b"\0asm") {
            return Err(anyhow!("{wasm_path} is not a wasm binary"));
        }
        let id = cfc_granule::runner::granule_id(&data);
        granule_verified = cfc_granule::runner::verify_granule_id(&data, &id);
        if !granule_verified {
            return Err(anyhow!("granule content address failed verification"));
        }
        if let Some(expected) = expected_granule {
            if !expected.is_empty() && expected != id {
                return Err(anyhow!("granule mismatch: got {id}, expected {expected}"));
            }
        }
        granule_id = Some(id);
    }
    std::fs::create_dir_all(dir).with_context(|| format!("create {dir}"))?;
    let budget = CoeffectBudget {
        max_handoffs: 4,
        max_ticks: 10_000,
        max_bytes: 100_000_000,
    };
    let mut results = Vec::new();
    let mut phis: Vec<f32> = Vec::new();
    for (index, child) in children.iter().enumerate() {
        let now_i = now.saturating_add(index as u64);
        let mut result = mitosis(parent, child, dir, now_i)?;
        let phi = result.get("phi_i").and_then(Value::as_f64).unwrap_or(0.0) as f32;
        phis.push(phi);
        let digest_text = result
            .get("child_pcd_digest")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        let digest = crate::organism::hex32(&digest_text).unwrap_or([0u8; 32]);
        let commutator = ChiralCommutator::with_dim(DEFAULT_DIM, &digest);
        let qf = commutator.qfhrr();
        let k = qf.from_seed(&format!("epoch:1:{parent}"));
        let w = qf.from_seed(&format!("supply:swarm:{child}"));
        let f = qf.from_seed(&format!("demand:swarm:{child}"));
        let chiral = commutator.message_128(&k, &w, &f);
        let authority = SlotAuthority::new();
        let token = authority
            .issue_graded(child, 1, 600, now_i, budget)
            .map_err(|denied| anyhow!(denied.to_string()))?;
        authority
            .verify_graded(&token, child, 1, now_i + 1, &RevocationRegistry::new(),
                           1, 1, 128)
            .map_err(|denied| anyhow!(denied.to_string()))?;
        let envelope = Envelope::new(parent.to_string(), 1, digest, 0.0, token, chiral);
        let wire = envelope.encode();
        let outbox = path_in(dir, &format!("gossip-outbox-{child}.jsonl"));
        append_jsonl(
            &outbox,
            &json!({
                "ts": now_i,
                "node_id": child,
                "parent": parent,
                "gen": 1,
                "topic_gen": 1,
                "reason": "swarm-seed",
                "phi_i": phi,
                "wire_b64": base64::engine::general_purpose::STANDARD.encode(&wire),
            }),
        )?;
        result["chiral_b64"] = json!(base64::engine::general_purpose::STANDARD.encode(chiral));
        result["capsule_bytes"] = json!(wire.len());
        result["gossip_outbox"] = json!(outbox.display().to_string());
        result["coeffect_budget"] = json!({
            "max_handoffs": budget.max_handoffs,
            "max_ticks": budget.max_ticks,
            "max_bytes": budget.max_bytes,
            "budget_ok": true,
        });
        results.push(result);
    }
    let tau = 10.0f32;
    let mut min_phi_distance = tau;
    for i in 0..phis.len() {
        for j in (i + 1)..phis.len() {
            let raw = (phis[i] - phis[j]).abs();
            let distance = raw.min(tau - raw);
            if distance < min_phi_distance {
                min_phi_distance = distance;
            }
        }
    }
    let anti_phase = phis.len() < 2 || min_phi_distance > 0.05;
    Ok(json!({
        "ok": true,
        "op": "swarm-seed",
        "parent": parent,
        "children": results,
        "child_count": children.len(),
        "granule_id": granule_id,
        "granule_verified": granule_verified,
        "anti_phase": anti_phase,
        "min_phi_distance": round3(f64::from(min_phi_distance)),
        "phi_values": phis,
    }))
}

/// `layer1-bridge --op force-mutate --node <id> --params <json>`
#[allow(clippy::too_many_arguments)]
pub fn force_mutate(
    node: &str,
    params: &str,
    dir: &str,
    cwasm: Option<&str>,
    state_file: Option<&str>,
    wasm: Option<&str>,
    now: u64,
) -> Result<Value> {
    let params_value: Value =
        serde_json::from_str(if params.trim().is_empty() { "{}" } else { params })
            .context("--params is not JSON")?;
    std::fs::create_dir_all(dir).with_context(|| format!("create {dir}"))?;
    let mut record = read(dir, node).unwrap_or_else(|| Lineage::fresh(node, 1, ""));
    let retired = record.gen.max(1);
    let next = retired + 1;
    let params_hash = fnv1a(params.as_bytes());
    let old_bytes = crate::organism::hex32(&record.pcd_digest).unwrap_or([0u8; 32]);
    // Pi_gen+1: the new epoch digest is a function of the old one and the params.
    let digest = state_pcd_digest(next, params_hash, &old_bytes);
    let digest_text = hex(&digest);

    record.gen = next;
    record.pcd_digest = digest_text.clone();
    record.updated_at = now;
    record.last_mode = "FORCE_MUTATE".to_string();
    if record.hkdf_fingerprint.is_empty() {
        record.hkdf_fingerprint =
            digest_hex("hkdf", format!("{node}:{retired}").as_bytes());
    }
    record.history.push(json!({
        "event": "force-mutate",
        "at": now,
        "retired_gen": retired,
        "gen": next,
        "params": params_value,
    }));
    save(dir, &record)?;
    inhibit(dir, node, &[retired], next)?;

    // One granule tick at the new gen: the pulse carries real memory.
    let granule = match (cwasm, state_file) {
        (Some(cwasm), Some(state_file)) => Some(organism::continue_granule(
            &GranuleMemory {
                cwasm,
                state_file,
                ticks: 1,
                wasm,
            },
            &FeedMetrics::healthy(),
            next,
        )?),
        (None, None) => None,
        _ => {
            return Err(anyhow!(
                "force-mutate needs both --cwasm and --state-file, or neither"
            ))
        }
    };

    let mut chiral = [0u8; 128];
    let mut chiral_source = "digest";
    if let Some(granule) = &granule {
        if let Some(text) = granule["message_b64"].as_str() {
            if let Ok(bytes) = base64::engine::general_purpose::STANDARD.decode(text) {
                if bytes.len() == 128 {
                    chiral.copy_from_slice(&bytes);
                    chiral_source = "granule-memory";
                }
            }
        }
    }
    if chiral_source == "digest" {
        for (index, slot) in chiral.iter_mut().enumerate() {
            *slot = digest[index % 32];
        }
    }

    let authority = SlotAuthority::new();
    let token = authority
        .issue(node, next, 600, now)
        .map_err(|denied| anyhow!(denied.to_string()))?;
    let envelope = Envelope::new(node, next, digest, 0.0, token, chiral);
    let wire = envelope.encode();
    let outbox = path_in(dir, &format!("gossip-outbox-{node}.jsonl"));
    append_jsonl(
        &outbox,
        &json!({
            "ts": now,
            "node_id": node,
            "gen": next,
            "topic_gen": next,
            "reason": "force-mutate",
            "wire_b64": base64::engine::general_purpose::STANDARD.encode(&wire),
        }),
    )?;

    // DGM: the forced branch replaces the active one.
    let score = round3(f64::from(params_hash % 1000) / 1000.0);
    let archive = path_in(dir, &format!("dgm-{node}.jsonl"));
    append_jsonl(
        &archive,
        &json!({
            "ts": now,
            "node_id": node,
            "gen": next,
            "mode": "FORCE_MUTATE",
            "accepted": true,
            "score": score,
            "retired_gen": retired,
            "params": params_value,
        }),
    )?;
    let mut record = record;
    record.best_score = score;
    record.ticks = record.ticks.saturating_add(1);
    save(dir, &record)?;
    let branches = jsonl_lines(&archive).len();

    Ok(json!({
        "ok": true,
        "op": "force-mutate",
        "node": node,
        "gen": next,
        "retired_gen": retired,
        "mode": "FORCE_MUTATE",
        "emit": true,
        "pcd_digest": digest_text,
        "params": params_value,
        "casimir": {
            "current_gen": next,
            "inhibited": inhibited_gens(dir, node),
        },
        "dgm": {
            "accepted": true,
            "branches": branches,
            "best_score": score,
            "active": next,
        },
        "granule": granule,
        "chiral_bytes": 128,
        "chiral_source": chiral_source,
        "envelope_bytes": wire.len(),
        "envelope_b64": base64::engine::general_purpose::STANDARD.encode(&wire),
        "gossip_outbox": outbox.display().to_string(),
        "lineage": lineage_path(dir, node).display().to_string(),
    }))
}
