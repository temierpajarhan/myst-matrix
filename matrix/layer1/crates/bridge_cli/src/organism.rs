//! Closed loop: Layer 0 metrics -> chiral memory -> disinhibition gate ->
//! RLNC/Umbral handoff -> epoch rotation -> DGM archive.
//!
//! One tick is one pass through the whole organism:
//! 1. [`FeedEncoder`] turns JSON metrics into a 4-bit feed vector `F`.
//! 2. `K * Pi(W) * Pi^2(F)` stores the three axes; a large distance between the
//!    expected and the observed feed means the substrate drifted.
//! 3. [`DisinhibitionGate`] opens only when all three checks pass: qFHRR
//!    anomaly, Casimir Gap (digest + revocation) and Biscuit verification.
//! 4. On an open valve the state bundle goes out through `umbral-pre` and
//!    `rlnc-simdx` with 30 % packet loss, `gen` is revoked, `Pi` rotates and
//!    the DGM archive keeps the new branch.
//!
//! A healthy node stays silent: `Proof of Silence`.

use anyhow::{anyhow, Context, Result};
use cfc_granule::runner::GranuleSession;
use cfc_granule::{observe, AsalNovelty, Decision, DgmArchive, FlavorOscillator, MiniFlowLenia};
use qfhr_probe::ShadowMemory;
use epoch_crypto::{blind_grant, reversible_distill, state_pcd_digest, RevocationRegistry, SlotAuthority};
use qfhr_probe::{BeamOutcome, ChiralCommutator, DemandF, QFhrr4, SupplyW};
use serde_json::{json, Value};
use swarm_gossip::{Emit, Envelope, SilencePolicy};

/// Layer 0 metric names, in feed order.
pub const FEED_KEYS: [&str; 6] = [
    "myst_quality",
    "myst_nat",
    "ocean_alive",
    "rpc_rtt_ms",
    "loss_pct",
    "ttl_left_s",
];

/// Integer metrics only: a digest never sees a raw float.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct FeedMetrics {
    pub values: [u32; 6],
    /// Explicit Polygon RPC health from the `rpc_ok` key. `None` keeps the
    /// legacy mapping where `ocean_alive` doubles as the CfC `rpc_ok` input.
    pub rpc_ok: Option<u32>,
}

impl FeedMetrics {
    pub fn healthy() -> Self {
        Self {
            values: [1, 1, 1, 120, 1, 86_400],
            rpc_ok: None,
        }
    }

    pub fn degraded() -> Self {
        Self {
            values: [0, 1, 0, 1_500, 40, 60],
            rpc_ok: None,
        }
    }

    pub fn from_json(text: &str) -> Result<Self> {
        let value: Value = serde_json::from_str(text).context("feed metrics json")?;
        let mut values = Self::healthy().values;
        let mut rpc_ok = None;
        if let Some(object) = value.as_object() {
            for (index, key) in FEED_KEYS.iter().enumerate() {
                if let Some(raw) = object.get(*key) {
                    values[index] = json_u32(raw).unwrap_or(values[index]);
                }
            }
            if let Some(raw) = object.get("rpc_ok") {
                rpc_ok = json_u32(raw);
            }
        }
        Ok(Self { values, rpc_ok })
    }

    pub fn quality(&self) -> u32 {
        self.values[0]
    }

    /// CfC `rpc_ok` input: explicit `rpc_ok` wins, else legacy `ocean_alive`.
    pub fn rpc_ok(&self) -> u32 {
        self.rpc_ok.unwrap_or(self.values[2])
    }

    pub fn project(&self) -> [u32; 6] {
        self.values
    }
}

/// Real reward telemetry from TequilAPI :4050.
#[derive(Debug, Clone, Copy, Default)]
pub struct RewardState {
    pub earned_myst_per_hour: f32,
    pub active_sessions: u32,
    pub connect_fail_rate: f32,
    pub quota_pressure: f32,
    pub quota_known: bool,
    pub has_data: bool,
}

impl RewardState {
    pub fn from_value(value: &Value) -> Self {
        let has_data = ["earned_myst_per_hour", "active_sessions", "connect_fail_rate"]
            .iter()
            .any(|key| value.get(*key).is_some());
        Self {
            earned_myst_per_hour: value
                .get("earned_myst_per_hour")
                .and_then(Value::as_f64)
                .unwrap_or(0.0) as f32,
            active_sessions: value
                .get("active_sessions")
                .and_then(json_u32)
                .unwrap_or(0),
            connect_fail_rate: value
                .get("connect_fail_rate")
                .and_then(Value::as_f64)
                .unwrap_or(0.0) as f32,
            quota_pressure: json_f32(value, "quota_pressure", 0.0),
            quota_known: value.get("quota_pressure").is_some(),
            has_data,
        }
    }
}

fn json_bool(value: &Value, key: &str, default: bool) -> bool {
    match value.get(key) {
        Some(Value::Bool(flag)) => *flag,
        Some(Value::Number(number)) => number.as_f64().map(|n| n != 0.0).unwrap_or(default),
        Some(Value::String(text)) => matches!(text.to_ascii_lowercase().as_str(), "1" | "true" | "yes"),
        _ => default,
    }
}

fn json_f32(value: &Value, key: &str, default: f32) -> f32 {
    value
        .get(key)
        .and_then(|raw| raw.as_f64().or_else(|| raw.as_str().and_then(|s| s.parse::<f64>().ok())))
        .map(|n| n as f32)
        .unwrap_or(default)
}

/// Granular `ShadowMemory` key: (ASN + region + transport protocol).
#[derive(Debug, Clone, Default)]
pub struct PathKey {
    pub asn: String,
    pub region: String,
    pub protocol: String,
}

fn parse_supply_demand(text: &str) -> (SupplyW, DemandF, RewardState, PathKey) {
    let value: Value = serde_json::from_str(text).unwrap_or_else(|_| json!({}));
    let demand_default = DemandF::default();
    let bad_subnets = value
        .get("bad_subnets")
        .and_then(Value::as_array)
        .map(|items| items.iter().filter_map(|v| v.as_str().map(str::to_string)).collect())
        .unwrap_or_default();
    let nat_mode = value
        .get("nat_mode")
        .and_then(Value::as_str)
        .unwrap_or("full_cone")
        .to_ascii_lowercase();
    let jitter = json_f32(&value, "rtt_jitter_ms", 0.0);
    let loss = json_f32(&value, "udp_loss_pct", 0.0);
    let supply = SupplyW {
        nat_mode,
        sysctl_ok: json_bool(&value, "sysctl_ok", true),
        split_socket: json_bool(&value, "split_socket", false),
        unique_ip: json_bool(&value, "unique_ip", true),
        has_net_admin: json_bool(&value, "has_net_admin", true),
        cpu_cores: json_f32(&value, "cpu_cores", 2.0),
        ram_mb: json_f32(&value, "ram_mb", 2048.0),
        safe_exit: json_bool(&value, "safe_exit", false) || json_bool(&value, "myst_safe_exit", false),
        high_jitter: json_bool(&value, "high_jitter", false) || jitter > 50.0 || loss >= 5.0,
        bad_subnets,
        has_kvm: json_bool(&value, "has_kvm", false),
    };
    let demand = DemandF {
        p2p_wireguard: json_f32(&value, "demand_wireguard", demand_default.p2p_wireguard),
        partner_dvpn: json_f32(&value, "demand_dvpn", demand_default.partner_dvpn),
        b2b_scraping: json_f32(&value, "demand_scraping", demand_default.b2b_scraping),
        b2b_data_transfer: json_f32(&value, "demand_data_transfer", demand_default.b2b_data_transfer),
        ocean_compute: json_f32(&value, "demand_ocean", demand_default.ocean_compute),
        iroh_relay: json_f32(&value, "demand_iroh_relay", demand_default.iroh_relay),
    };
    let path = PathKey {
        asn: value
            .get("asn")
            .and_then(Value::as_str)
            .unwrap_or("AS0")
            .to_string(),
        region: value
            .get("region")
            .and_then(Value::as_str)
            .unwrap_or("unknown")
            .to_string(),
        protocol: value
            .get("protocol")
            .and_then(Value::as_str)
            .unwrap_or("udp")
            .to_string(),
    };
    (supply, demand, RewardState::from_value(&value), path)
}

fn json_u32(value: &Value) -> Option<u32> {
    if let Some(number) = value.as_u64() {
        return Some(number.min(u32::MAX as u64) as u32);
    }
    if let Some(number) = value.as_f64() {
        if number.is_finite() {
            return Some(number.max(0.0).min(u32::MAX as f64) as u32);
        }
    }
    if let Some(flag) = value.as_bool() {
        return Some(u32::from(flag));
    }
    if let Some(text) = value.as_str() {
        if let Ok(number) = text.parse::<f64>() {
            if number.is_finite() {
                return Some(number.max(0.0).min(u32::MAX as f64) as u32);
            }
        }
        return match text.trim().to_ascii_lowercase().as_str() {
            "ok" | "up" | "alive" | "true" | "running" => Some(1),
            "down" | "dead" | "false" => Some(0),
            _ => None,
        };
    }
    None
}

/// 4-bit feed vector `F`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FeedVector {
    pub phases: Vec<u8>,
    pub metrics: FeedMetrics,
}

/// Layer 0 sensors -> `F` phases.
#[derive(Debug, Clone)]
pub struct FeedEncoder {
    qf: QFhrr4,
    /// Soft stochastic timing reservoir input: real RTT jitter (ms spread).
    pub rtt_jitter_ms: f32,
}

impl Default for FeedEncoder {
    fn default() -> Self {
        Self::new()
    }
}

impl FeedEncoder {
    pub fn new() -> Self {
        Self {
            qf: QFhrr4::new(256),
            rtt_jitter_ms: 0.0,
        }
    }

    pub fn with_rtt_jitter(jitter_ms: f32) -> Self {
        Self {
            qf: QFhrr4::new(256),
            rtt_jitter_ms: if jitter_ms.is_finite() { jitter_ms.max(0.0) } else { 0.0 },
        }
    }

    pub fn encode(&self, metrics: &FeedMetrics) -> FeedVector {
        let v = metrics.project();
        // RTT jitter feeds the soft stochastic reservoir of the oscillator.
        let jitter = self.rtt_jitter_ms;
        let seed = format!(
            "feed:q{}:nat{}:ocean{}:rtt{}:loss{}:ttl{}:jitter{}",
            v[0], v[1], v[2], v[3], v[4], v[5], jitter as i64
        );
        FeedVector {
            phases: self.qf.from_seed(&seed),
            metrics: *metrics,
        }
    }
}

/// A neighbour's claim about its epoch.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Claim {
    pub gen: u64,
    pub digest: [u8; 32],
}

impl Claim {
    /// Optional `gen` / `pcd_digest` (hex) keys in the metrics JSON.
    pub fn from_json(text: &str) -> Option<Self> {
        let value: Value = serde_json::from_str(text).ok()?;
        let object = value.as_object()?;
        let gen = object.get("gen").and_then(json_u32).map(u64::from)?;
        let digest = object
            .get("pcd_digest")
            .and_then(Value::as_str)
            .and_then(hex32)?;
        Some(Self { gen, digest })
    }
}

pub(crate) fn hex32(text: &str) -> Option<[u8; 32]> {
    let text = text.trim();
    if text.len() != 64 {
        return None;
    }
    let mut out = [0u8; 32];
    for (index, slot) in out.iter_mut().enumerate() {
        *slot = u8::from_str_radix(text.get(index * 2..index * 2 + 2)?, 16).ok()?;
    }
    Some(out)
}

/// Report of the three-valve gate.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct GateReport {
    /// (a) qFHRR anomaly or a CfC handoff decision.
    pub anomaly: bool,
    /// (b) Casimir Gap: same generation, same digest, not revoked.
    pub casimir: bool,
    /// (c) Biscuit token valid for this slot and still inside its TTL.
    pub auth: bool,
}

impl GateReport {
    pub fn opened(&self) -> bool {
        self.anomaly && self.casimir && self.auth
    }
}

/// One node of the closed loop.
pub struct Organism {
    pub node_id: String,
    pub gen: u64,
    pub authority: SlotAuthority,
    pub registry: RevocationRegistry,
    pub archive: DgmArchive,
    pub lenia: MiniFlowLenia,
    pub asal: AsalNovelty,
    pub flavor_oscillator: FlavorOscillator,
    pub shadow_memory: ShadowMemory,
    pub encoder: FeedEncoder,
    pub policy: SilencePolicy,
    /// Digest the node committed to at the end of the last tick.
    pub committed: [u8; 32],
    /// Feed vector the node expects on this tick (the last one it saw).
    pub predicted: Vec<u8>,
    /// Demand <-> Supply resonator state (W_supply, F_demand, :4050 reward).
    pub supply: SupplyW,
    pub demand: DemandF,
    pub reward: RewardState,
    pub path: PathKey,
    pub chosen: Option<qfhr_probe::ResonanceDecision>,
}

impl Organism {
    pub fn new(node_id: &str) -> Self {
        let lenia = MiniFlowLenia::new();
        let encoder = FeedEncoder::new();
        let phases = encoder.encode(&FeedMetrics::healthy()).phases;
        let committed = state_pcd_digest(1, lenia.distill_to_logic_ca(), &phases);
        let predicted = phases.clone();
        Self {
            node_id: node_id.to_string(),
            gen: 1,
            authority: SlotAuthority::new(),
            registry: RevocationRegistry::new(),
            archive: DgmArchive::new(),
            lenia,
            asal: AsalNovelty::new(node_id),
            encoder,
            policy: SilencePolicy::new(),
            committed,
            predicted,
            flavor_oscillator: FlavorOscillator::new(),
            shadow_memory: ShadowMemory::new(256),
            supply: SupplyW::default(),
            demand: DemandF::default(),
            reward: RewardState::default(),
            path: PathKey::default(),
            chosen: None,
        }
    }

    /// One closed-loop tick. `claim` is what a neighbour asserts; `None` means
    /// "the local sensors", so the node vouches for its own epoch.
    pub fn tick(
        &mut self,
        metrics: &FeedMetrics,
        claim: Option<Claim>,
        now: u64,
    ) -> Result<Value> {
        let feed = self.encoder.encode(metrics);
        let claim = claim.unwrap_or(Claim {
            gen: self.gen,
            digest: self.committed,
        });

        // 1. Chiral memory and the drift of the feed.
        let epoch_digest = state_pcd_digest(self.gen, self.lenia.distill_to_logic_ca(), &feed.phases);
        let commutator = ChiralCommutator::from_epoch(&epoch_digest);
        let qf = commutator.qfhrr();
        let k = qf.from_seed(&format!("epoch:{}:{}", self.gen, self.node_id));
        let w = qf.from_seed(&format!("weights:cfc:dgm:{:?}", self.archive.best().id));
        // Demand_F <-> Supply_W resonance: commute(K, W_supply, F_demand).
        let chosen = self.supply.resonate(&self.demand, &commutator, &k, &self.shadow_memory);
        let observed = feed.phases.clone();
        let message = commutator.message_128(&k, &w, &observed);
        // A healthy node sees the feed it predicts. A drift shows as an almost
        // orthogonal phase vector.
        let feed_mismatch = commutator.feed_mismatch(&self.predicted, &observed, 0.9);

        // 2. CfC decision from the same integer metrics.
        let v = metrics.project();
        let input = [
            v[3] as f32,
            v[4] as f32,
            metrics.rpc_ok() as f32,
            v[1] as f32,
            v[0] as f32,
        ];
        let decision = cfc_granule::decide(input);
        let prediction_error = if feed_mismatch { 1.0 } else { 0.1 };

        // 3. Substrate: flow-Lenia -> LogicCA -> ASAL novelty -> DGM archive.
        let observation = observe(
            &mut self.archive,
            &mut self.lenia,
            &self.asal,
            0.3,
            prediction_error,
        );

        // FlavorOscillator: select active flavor by rtt_jitter / has_net_admin.
        let has_net_admin = metrics.quality() > 0 && metrics.values[1] > 0;
        let rtt_jitter = metrics.values[3] as f32;
        let active_flavor = self.flavor_oscillator.rotate(1.0, rtt_jitter, has_net_admin, true);
        let overflow_provider = self.flavor_oscillator.compute_overflow(
            self.supply.unique_ip,
            self.supply.has_net_admin,
            (self.supply.cpu_cores - 1.0).max(0.0),
            (self.supply.ram_mb - 1024.0).max(0.0),
        );
        // ShadowMemory: check if current config is blocked (failed before).
        let qf = QFhrr4::new(256);
        let current_config = qf.from_seed(&format!("config:gen{}:quality{}", self.gen, metrics.quality()));
        let shadow_blocked = self.shadow_memory.blocks(&current_config, 0.5);
        let shadow_penalty = self.shadow_memory.resonance(&current_config).max(chosen.shadow_penalty);

        // Capability beam nu(+1): real W_supply characteristics.
        let nu = self.supply.phases(&qf);

        // Real :4050 reward metrics update DgmArchive and ShadowMemory.
        // Reward failures are folded into ShadowMemory before the interference
        // so the anti-spectrum can annihilate the same supply beam right away.
        let reward = self.reward;
        let reward_ok = reward.has_data
            && reward.connect_fail_rate < 0.5
            && (reward.earned_myst_per_hour > 0.0 || reward.active_sessions > 0);
        let reward_score = if reward.has_data {
            if reward_ok { 1.0 } else { 0.25 }
        } else {
            0.75
        };
        let bifurcation = (0.45 + reward.connect_fail_rate.clamp(0.0, 1.0) * 0.35)
            .clamp(0.3, 0.8);
        self.archive.bwd_feedback_update(
            if chosen.relay { 1.0 } else { 0.0 },
            reward.earned_myst_per_hour.max(0.0).min(10.0) / 10.0,
            bifurcation,
            shadow_penalty * (1.0 - reward_score * 0.5),
        );
        let mut reward_shadow_failed = false;
        if reward.has_data && !reward_ok {
            self.shadow_memory.bundle_fail(&current_config);
            self.shadow_memory.bundle_fail(&nu);
            self.shadow_memory.bundle_fail_path(
                &self.path.asn, &self.path.region, &self.path.protocol);
            reward_shadow_failed = true;
        }

        // Inverse beam nubar(-1): real spectrum of F_demand + ShadowMemory +
        // Biscuit, distilled with polarity -1 via reversible_distill.
        let demand_vec = self.demand.phases(&qf);
        let shadow_vec = self.shadow_memory.vector();
        let biscuit_vec = qf.from_seed(&format!(
            "biscuit:slot:{}:gen{}", self.node_id, self.gen));
        let nubar_raw = qf.bundle(&[&demand_vec, &shadow_vec, &biscuit_vec]);
        let distilled_neg = reversible_distill::poly_distill_polar(
            &nubar_raw,
            self.node_id.as_bytes(),
            reversible_distill::POLARITY_NEG,
        );
        let nubar = qf.from_seed_bytes(&distilled_neg);
        let mut beam: BeamOutcome = qfhr_probe::interfere(
            &nu,
            &nubar,
            &self.shadow_memory,
            self.reward.quota_pressure,
            self.reward.quota_known,
        );
        if beam.constructive {
            let (composite, flavor) =
                qfhr_probe::pick_composite(&self.supply, self.supply.has_kvm, &self.demand);
            beam.composite = composite;
            beam.flavor = flavor;
        }
        let granular_blocked = self.shadow_memory.blocks_path(
            &self.path.asn, &self.path.region, &self.path.protocol, 0.5);
        let failover_services = qfhr_probe::transport_failover(&self.path.protocol, &[]);
        self.chosen = Some(chosen.clone());

        // 4. Triple valve.
        let anomaly = feed_mismatch || decision == Decision::Handoff || metrics.quality() == 0;
        let casimir = claim.gen == self.gen
            && claim.digest == self.committed
            && !self.registry.is_revoked(claim.gen);
        let token = self
            .authority
            .issue(&self.node_id, self.gen, 600, now)
            .map_err(|denied| anyhow!(denied))?;
        let auth = self
            .authority
            .verify(&token, &self.node_id, claim.gen, now + 1, &self.registry)
            .is_ok();
        let gate = GateReport {
            anomaly,
            casimir,
            auth,
        };
        let emit = if beam.silent() {
            Emit::StaySilent
        } else {
            self.policy.decide(feed_mismatch, gate.opened(), false)
        };

        let mut out = json!({
            "ok": true,
            "node_id": self.node_id,
            "gen": self.gen,
            "quality": v[0],
            "decision": decision.as_str(),
            "feed_mismatch": feed_mismatch,
            "novelty": round3(observation.novelty),
            "logic_ca": format!("{:08x}", observation.logic_ca),
            "gate": {
                "anomaly": gate.anomaly,
                "casimir": gate.casimir,
                "auth": gate.auth,
                "opened": gate.opened(),
            },
            "emit": emit != Emit::StaySilent,
            "chiral_bytes": message.len(),
            "envelope_bytes": wire_len(&message, &token),
            "committed": hex(&self.committed),
            "active_flavor": active_flavor,
            "provider_flavor": overflow_provider,
            "shadow_penalty": round3(shadow_penalty),
            "quota_pressure": reward.quota_pressure,
            "interference": {
                "nu_polarity": 1,
                "nubar_polarity": -1,
                "overlap": beam.overlap,
                "quota_headroom": beam.quota_headroom,
                "constructive": beam.constructive,
                "suppressed_by_shadow": beam.suppressed_by_shadow,
                "quota_insufficient": beam.quota_insufficient,
                "mode": beam.mode.clone(),
                "composite": beam.composite.clone(),
                "flavor": beam.flavor.clone(),
            },
            "shadow_granular": {
                "asn": self.path.asn,
                "region": self.path.region,
                "protocol": self.path.protocol,
                "blocked": granular_blocked,
                "transport_failover": failover_services,
            },
            "myst_services": chosen.myst_services,
            "resonance": {
                "commute_128_b64": base64_encode(&chosen.commute_128),
                "resonance": chosen.resonance,
                "supply_demand": chosen.supply_demand,
                "demand_recovered": chosen.demand_recovered,
                "shadow_penalty": chosen.shadow_penalty,
                "ocean": chosen.ocean,
                "split_socket": chosen.split_socket,
                "relay": chosen.relay,
                "flavor": chosen.flavor,
            },
            "reward": {
                "earned_myst_per_hour": reward.earned_myst_per_hour,
                "active_sessions": reward.active_sessions,
                "connect_fail_rate": reward.connect_fail_rate,
                "has_data": reward.has_data,
                "score": reward_score,
                "shadow_failed": reward_shadow_failed,
                "sessions": reward.active_sessions,
            },
            "dgm": {
                "branches": self.archive.len(),
                "active": self.archive.active().id,
                "best_score": self.archive.best().score,
                "accepted": observation.accepted,
                "reward_score": reward_score,
                "shadow_penalty": round3(shadow_penalty),
            },
        });

        if !gate.opened() || beam.silent() {
            // ShadowMemory: record failed config for future blocking.
            if anomaly {
                self.shadow_memory.bundle_fail(&current_config);
                self.shadow_memory.bundle_fail_path(
                    &self.path.asn, &self.path.region, &self.path.protocol);
            }
            self.predicted = observed;
            let mode = if beam.silent() {
                "PROOF_OF_SILENCE"
            } else if anomaly {
                "INHIBITED"
            } else {
                "SILENCE"
            };
            out["mode"] = json!(mode);
            out["active_flavor"] = json!(active_flavor);
            out["shadow_penalty"] = json!(round3(shadow_penalty));
            out["shadow_blocked"] = json!(shadow_blocked);
            return Ok(out);
        }

        // 5. Handoff: Umbral capsule, RLNC with 30 % loss, epoch rotation.
        let payload = format!(
            "state-bundle|node={}|gen={}|ca={:08x}",
            self.node_id, self.gen, observation.logic_ca
        )
        .into_bytes();
        let grant = blind_grant(&payload, 2, 3).map_err(|denied| anyhow!(denied))?;
        let umbral_ok = grant.plaintext == payload && grant.proxy_blind;

        let shards = 4;
        // RLNC over GF(2^8) can draw a rank-deficient packet set for one seed
        // (especially after the 30 % drop). Retry with another seed so a
        // healthy node is not marked failed by a random coding draw.
        let mut chosen = None;
        let mut last_error = String::from("RLNC generation failed");
        for attempt in 0..8u64 {
            let (packets, k, symbol_len) = match stream_transport::encode_generation(
                &payload,
                shards,
                shards * 2,
                self.gen + 7 + attempt * 17,
            ) {
                Ok(value) => value,
                Err(err) => {
                    last_error = err.to_string();
                    continue;
                }
            };
            let sent = packets.len();
            let kept = stream_transport::drop_packets(packets, 30, k);
            let kept_len = kept.len();
            match stream_transport::decode_generation(kept, k, symbol_len, payload.len()) {
                Ok(decoded) if decoded == payload => {
                    chosen = Some((sent, kept_len));
                    break;
                }
                Ok(_) => last_error = "RLNC decoded payload mismatch".to_string(),
                Err(err) => last_error = err.to_string(),
            }
        }
        let (sent, kept_len) = chosen.ok_or_else(|| anyhow!(last_error))?;
        let rlnc_ok = true;

        let envelope = Envelope::new(
            self.node_id.clone(),
            self.gen,
            self.committed,
            prediction_error,
            token.clone(),
            message,
        );
        let wire = envelope.encode();

        // Retire the epoch: Casimir Gap closes behind us.
        self.registry.revoke(self.gen);
        let retired = self.gen;
        self.gen += 1;
        self.committed = state_pcd_digest(self.gen, observation.logic_ca, &feed.phases);
        self.predicted = observed;
        let rotated = ChiralCommutator::from_epoch(&self.committed);
        let old_chiral = qf.from_seed(&format!("epoch:{}:{}", retired, self.node_id));
        let new_chiral = rotated
            .qfhrr()
            .from_seed(&format!("epoch:{}:{}", self.gen, self.node_id));
        let rotation_gap = rotated.qfhrr().similarity(&old_chiral, &new_chiral);

        out["mode"] = json!("HANDOFF");
        out["gen"] = json!(self.gen);
        out["committed"] = json!(hex(&self.committed));
        out["retired_gen"] = json!(retired);
        out["new_gen"] = json!(self.gen);
        out["dgm"] = json!({
            "branches": self.archive.len(),
            "active": self.archive.active().id,
            "best_score": round3(self.archive.best().score),
            "accepted": observation.accepted,
        });
        out["umbral"] = json!({
            "ok": umbral_ok,
            "threshold": grant.threshold,
            "shares": grant.shares,
            "proxy_blind": grant.proxy_blind,
        });
        out["rlnc"] = json!({
            "ok": rlnc_ok,
            "packets_sent": sent,
            "packets_kept": kept_len,
            "loss_pct": 30,
            "bytes": payload.len(),
        });
        out["gossip"] = json!({
            "wire_bytes": wire.len(),
            "topic_rotations": 1,
            "old_clone_similarity": round3(rotation_gap),
            "revoked": retired,
        });
        out["envelope_b64"] = json!(base64_encode(&wire));
        out["chiral_bytes"] = json!(message.len());
        out["envelope_bytes"] = json!(wire.len());
        Ok(out)
    }
}

fn wire_len(message: &[u8; 128], token: &[u8]) -> usize {
    // MAGIC 4 + id_len 1 + gen 8 + digest 32 + error 4 + tok_len 2 + token + chiral.
    4 + 1 + 8 + 32 + 4 + 2 + token.len() + message.len()
}

fn round3(value: f32) -> f32 {
    (value * 1000.0).round() / 1000.0
}

fn hex(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push_str(&format!("{byte:02x}"));
    }
    out
}

fn base64_encode(bytes: &[u8]) -> String {
    use base64::Engine as _;
    base64::engine::general_purpose::STANDARD.encode(bytes)
}

/// Continuous state of the compiled granule: the `.cwasm` code plus its saved
/// linear memory. One file carries the CfC / flow-Lenia oscillator across a
/// slot migration, the same way the keystore survives in the state bundle.
pub struct GranuleMemory<'a> {
    pub cwasm: &'a str,
    pub state_file: &'a str,
    pub ticks: usize,
    /// Portable `cfc_granule.wasm`, used to rebuild a `.cwasm` of another CPU.
    pub wasm: Option<&'a str>,
}

/// Directory that holds the lineage records of one `--state-file`.
pub(crate) fn state_dir_of(state_file: &str) -> String {
    std::path::Path::new(state_file)
        .parent()
        .map(|dir| dir.display().to_string())
        .unwrap_or_else(|| ".".to_string())
}

/// Load the granule, restore its saved linear memory when there is one, run the
/// requested number of `layer1_granule_tick` calls, then write the memory back.
pub(crate) fn continue_granule(
    memory: &GranuleMemory<'_>,
    metrics: &FeedMetrics,
    gen: u64,
) -> Result<Value> {
    let code = std::fs::read(memory.cwasm)
        .with_context(|| format!("read cwasm {}", memory.cwasm))?;
    let engine = cfc_granule::runner::engine()?;
    // A `.cwasm` is bound to one CPU and one wasmtime build. When it does not
    // load (an amd64 bundle on an arm64 host), rebuild it in RAM from the
    // portable wasm: nothing is written to disk and the tick still runs.
    let (module, rebuilt_from) = match cfc_granule::runner::load_cwasm(&engine, &code) {
        Ok(module) => (module, None),
        Err(load_error) => {
            let wasm_path = memory
                .wasm
                .map(str::to_string)
                .or_else(|| {
                    std::path::Path::new(memory.cwasm)
                        .parent()
                        .map(|dir| dir.join("cfc_granule.wasm"))
                        .filter(|path| path.is_file())
                        .map(|path| path.display().to_string())
                })
                .or_else(|| {
                    std::env::var("CFC_GRANULE_WASM")
                        .ok()
                        .filter(|path| std::path::Path::new(path).is_file())
                })
                .ok_or_else(|| {
                    anyhow!(
                        "{load_error}; no cfc_granule.wasm next to {} to rebuild the module",
                        memory.cwasm
                    )
                })?;
            let wasm = std::fs::read(&wasm_path)
                .with_context(|| format!("read wasm {wasm_path}"))?;
            let rebuilt = cfc_granule::runner::compile_to_cwasm(&engine, &wasm)
                .with_context(|| format!("rebuild cwasm from {wasm_path}"))?;
            let module = cfc_granule::runner::load_cwasm(&engine, &rebuilt)?;
            (module, Some(wasm_path))
        }
    };
    let mut session = GranuleSession::instantiate(&engine, &module)?;

    let mut restored = false;
    if std::path::Path::new(memory.state_file).is_file() {
        let snapshot = std::fs::read(memory.state_file)
            .with_context(|| format!("read state {}", memory.state_file))?;
        session.restore_state(&snapshot)?;
        restored = true;
    }

    // Feed the same ABI the runner test uses: five f32 inputs + the epoch word.
    let v = metrics.project();
    let mut inputs = Vec::with_capacity(cfc_granule::INPUT_FLOATS * 4);
    for value in [
        v[3] as f32,
        v[4] as f32,
        u32::from(metrics.rpc_ok() > 0) as f32,
        u32::from(v[1] > 0) as f32,
        v[0] as f32,
    ] {
        inputs.extend_from_slice(&value.to_le_bytes());
    }
    session.write_bytes(cfc_granule::INPUT_OFFSET, &inputs)?;
    session.write_bytes(cfc_granule::EPOCH_OFFSET, &(gen as u32).to_le_bytes())?;

    let ticks = memory.ticks.max(1);
    let mut decision = 0i32;
    for _ in 0..ticks {
        decision = session.tick(1.0)?;
    }

    let state = session.save_state()?;
    let message = session.read_bytes(cfc_granule::MESSAGE_OFFSET, cfc_granule::MESSAGE_BYTES)?;
    let stored = session.read_bytes(cfc_granule::DECISION_OFFSET, 4)?;
    let mut raw = [0u8; 4];
    raw.copy_from_slice(&stored[..4]);
    let stored_decision = i32::from_le_bytes(raw);

    // Atomic replace: a crash never leaves half a memory image on disk.
    let tmp = format!("{}.tmp", memory.state_file);
    if let Some(parent) = std::path::Path::new(memory.state_file).parent() {
        std::fs::create_dir_all(parent)
            .with_context(|| format!("create {}", parent.display()))?;
    }
    std::fs::write(&tmp, &state).with_context(|| format!("write {tmp}"))?;
    std::fs::rename(&tmp, memory.state_file)
        .with_context(|| format!("rename state to {}", memory.state_file))?;

    Ok(json!({
        "cwasm": memory.cwasm,
        "state_file": memory.state_file,
        "memory_bytes": state.len(),
        "restored": restored,
        "ticks": ticks,
        "decision": decision,
        "decision_memory": stored_decision,
        "message_b64": base64_encode(&message),
        "message_bytes": message.len(),
        "cwasm_rebuilt": rebuilt_from.is_some(),
        "cwasm_source": rebuilt_from,
    }))
}

/// Entry point for `layer1-bridge --op swarm-tick --input <json>`.
pub fn swarm_tick(
    input: &str,
    node_id: &str,
    now: u64,
    dgm_archive: Option<&str>,
    granule: Option<&GranuleMemory<'_>>,
) -> Result<Value> {
    let metrics = FeedMetrics::from_json(input)?;
    let claim = Claim::from_json(input);
    let lineage_dir = granule.map(|memory| state_dir_of(memory.state_file));
    let lineage = match lineage_dir.as_deref() {
        Some(dir) => crate::lineage::read(dir, node_id),
        None => None,
    };
    if let (Some(record), Some(claim)) = (lineage.as_ref(), claim.as_ref()) {
        if claim.gen < record.gen {
            return Err(anyhow!(
                "INHIBITED: gen {} is closed by the Casimir Gap (current gen {})",
                claim.gen,
                record.gen
            ));
        }
    }
    let mut organism = Organism::new(node_id);
    let (supply, demand, reward, path) = parse_supply_demand(input);
    organism.supply = supply;
    organism.demand = demand;
    organism.reward = reward;
    organism.path = path;
    if let Some(record) = &lineage {
        organism.gen = record.gen.max(1);
        if let Some(digest) = hex32(&record.pcd_digest) {
            organism.committed = digest;
        }
    }
    let mut out = organism.tick(&metrics, claim, now)?;
    out["node_id"] = json!(node_id);
    // The public identifier of this organism state (no secret material).
    out["pcd_digest"] = out["committed"].clone();
    if let Some(memory) = granule {
        let gen = out["gen"].as_u64().unwrap_or(1);
        out["granule"] = continue_granule(memory, &metrics, gen)?;
    }
    if let (Some(path), Some("HANDOFF")) = (dgm_archive, out["mode"].as_str()) {
        let record = json!({
            "ts": now,
            "node_id": node_id,
            "gen": out["gen"],
            "mode": out["mode"],
            "accepted": out["dgm"]["accepted"],
            "branches": out["dgm"]["branches"],
            "score": out["dgm"]["best_score"],
            "logic_ca": out["logic_ca"],
            "chiral_bytes": out["chiral_bytes"],
            "envelope_bytes": out["envelope_bytes"],
        });
        let line = serde_json::to_string(&record)?;
        use std::io::Write as _;
        let mut file = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(path)
            .with_context(|| format!("open dgm archive {path}"))?;
        writeln!(file, "{line}").with_context(|| format!("append dgm archive {path}"))?;
        out["dgm_archive"] = json!(path);
    }
    // The lineage record is the portable half of the organism: `gen`, the
    // public digest and the DGM ledger, never the payment identity.
    if let (Some(dir), Some(memory)) = (lineage_dir.as_deref(), granule) {
        let gen = out["gen"].as_u64().unwrap_or(1);
        let digest = out["committed"].as_str().unwrap_or("").to_string();
        let mode = out["mode"].as_str().unwrap_or("").to_string();
        let archive = dgm_archive.map(str::to_string).or_else(|| {
            Some(
                std::path::Path::new(dir)
                    .join(format!("dgm-{node_id}.jsonl"))
                    .display()
                    .to_string(),
            )
        });
        crate::lineage::note_tick(
            dir,
            node_id,
            gen,
            &digest,
            &mode,
            memory.ticks as u64,
            now,
            archive.as_deref(),
            out["dgm"]["best_score"].as_f64(),
        )?;
        if mode == "HANDOFF" {
            let retired = out["retired_gen"].as_u64().unwrap_or(gen.saturating_sub(1));
            crate::lineage::inhibit(dir, node_id, &[retired], gen)?;
        }
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn node_id() -> &'static str {
        "node-01"
    }

    #[test]
    fn feed_encoder_is_integer_and_separates_feeds() {
        let encoder = FeedEncoder::new();
        let healthy = encoder.encode(&FeedMetrics::healthy());
        let degraded = encoder.encode(&FeedMetrics::degraded());
        assert_eq!(healthy.phases.len(), 256);
        assert!(healthy.phases.iter().all(|phase| *phase < 16));
        assert_ne!(healthy.phases, degraded.phases);
        assert_eq!(healthy, encoder.encode(&FeedMetrics::healthy()));

        let json = r#"{"myst_quality":1,"myst_nat":1,"ocean_alive":true,"rpc_rtt_ms":110.7,"loss_pct":0,"ttl_left_s":86000}"#;
        let metrics = FeedMetrics::from_json(json).unwrap();
        assert_eq!(metrics.values, [1, 1, 1, 110, 0, 86_000]);
    }

    #[test]
    fn gate_needs_all_three_valves() {
        assert!(!GateReport {
            anomaly: true,
            casimir: false,
            auth: true
        }
        .opened());
        assert!(!GateReport {
            anomaly: true,
            casimir: true,
            auth: false
        }
        .opened());
        assert!(GateReport {
            anomaly: true,
            casimir: true,
            auth: true
        }
        .opened());
    }

    #[test]
    fn rpc_ok_and_ocean_alive_are_independent() {
        // Polygon RPC is healthy while the Ocean Node stream is down: the
        // explicit rpc_ok keeps CfC in SILENCE, ocean_alive stays 0.
        let rpc_up = r#"{"myst_quality":1,"myst_nat":1,"ocean_alive":0,"rpc_ok":1,"rpc_rtt_ms":120,"loss_pct":1,"ttl_left_s":3600}"#;
        let metrics = FeedMetrics::from_json(rpc_up).unwrap();
        assert_eq!(metrics.values[2], 0);
        assert_eq!(metrics.rpc_ok(), 1);
        let mut organism = Organism::new(node_id());
        organism.predicted = organism.encoder.encode(&metrics).phases;
        let out = organism.tick(&metrics, None, 1_000).unwrap();
        assert_eq!(out["decision"], json!("SILENCE"));
        assert_eq!(out["mode"], json!("SILENCE"));
        assert_eq!(out["emit"], json!(false));

        // Ocean Node is healthy while the RPC is down: SWITCH_RPC.
        let rpc_down = r#"{"myst_quality":1,"myst_nat":1,"ocean_alive":1,"rpc_ok":0,"rpc_rtt_ms":120,"loss_pct":1,"ttl_left_s":3600}"#;
        let metrics = FeedMetrics::from_json(rpc_down).unwrap();
        assert_eq!(metrics.values[2], 1);
        assert_eq!(metrics.rpc_ok(), 0);
        let mut organism = Organism::new(node_id());
        organism.predicted = organism.encoder.encode(&metrics).phases;
        let out = organism.tick(&metrics, None, 1_000).unwrap();
        assert_eq!(out["decision"], json!("SWITCH_RPC"));

        // Backwards compatibility: without rpc_ok the old ocean_alive mapping.
        let legacy = r#"{"myst_quality":1,"myst_nat":1,"ocean_alive":0,"rpc_rtt_ms":120,"loss_pct":1,"ttl_left_s":3600}"#;
        assert_eq!(FeedMetrics::from_json(legacy).unwrap().rpc_ok(), 0);
    }

    #[test]
    fn healthy_tick_stays_silent() {
        let mut organism = Organism::new(node_id());
        let out = organism.tick(&FeedMetrics::healthy(), None, 1_000).unwrap();
        assert_eq!(out["mode"], json!("SILENCE"));
        assert_eq!(out["emit"], json!(false));
        assert_eq!(out["gen"], json!(1));
        assert_eq!(out["gate"]["opened"], json!(false));
    }

    #[test]
    fn counter_interference_in_swarm_tick() {
        // Known exhausted quota (pressure 0.98 > 0.95) -> PROOF_OF_SILENCE.
        let starved = r#"{"myst_quality":1,"myst_nat":1,"ocean_alive":1,"rpc_rtt_ms":120,"loss_pct":1,"ttl_left_s":86400,"quota_pressure":0.98}"#;
        let out = swarm_tick(starved, node_id(), 1_000, None, None).unwrap();
        assert_eq!(out["mode"], json!("PROOF_OF_SILENCE"));
        assert_eq!(out["emit"], json!(false));
        assert_eq!(out["interference"]["nu_polarity"], json!(1));
        assert_eq!(out["interference"]["nubar_polarity"], json!(-1));
        assert_eq!(out["interference"]["quota_insufficient"], json!(true));
        assert_eq!(out["interference"]["mode"], json!("PROOF_OF_SILENCE"));
        // Fresh quota (pressure 0.0007) + Full-Cone + NET_ADMIN -> Direct-FullCone.
        let full = r#"{"myst_quality":1,"myst_nat":1,"ocean_alive":1,"rpc_rtt_ms":120,"loss_pct":1,"ttl_left_s":86400,"quota_pressure":0.0007,"nat_mode":"full_cone","unique_ip":true,"has_net_admin":true,"cpu_cores":4.0,"ram_mb":8192.0,"has_kvm":false}"#;
        let out_full = swarm_tick(full, "node-02", 1_000, None, None).unwrap();
        assert_eq!(out_full["interference"]["mode"], json!("RESONANT"));
        assert_eq!(out_full["interference"]["composite"], json!("Direct-FullCone"));
        assert_eq!(out_full["interference"]["flavor"], json!("MystTraffic"));
        // Symmetric + NET_ADMIN -> SplitSocket-MTU1280.
        let symmetric = r#"{"myst_quality":1,"myst_nat":1,"ocean_alive":1,"rpc_rtt_ms":120,"loss_pct":1,"ttl_left_s":86400,"quota_pressure":0.1667,"nat_mode":"symmetric","split_socket":true,"unique_ip":true,"has_net_admin":true,"cpu_cores":4.0,"ram_mb":8192.0}"#;
        let out_sym = swarm_tick(symmetric, "node-03", 1_000, None, None).unwrap();
        assert_eq!(out_sym["interference"]["composite"], json!("SplitSocket-MTU1280"));
        assert_eq!(out_sym["interference"]["flavor"], json!("MystTraffic"));
        // Hosting 2vCPU without unique IP / NET_ADMIN -> Compute-Mesh + GolemProvider.
        let hosting = r#"{"myst_quality":1,"myst_nat":1,"ocean_alive":1,"rpc_rtt_ms":120,"loss_pct":1,"ttl_left_s":86400,"quota_pressure":0.0,"nat_mode":"full_cone","cpu_cores":2.0,"ram_mb":4096.0,"unique_ip":false,"has_net_admin":false,"has_kvm":false}"#;
        let out2 = swarm_tick(hosting, "node-04", 1_000, None, None).unwrap();
        assert_eq!(out2["interference"]["mode"], json!("RESONANT"));
        assert_eq!(out2["interference"]["constructive"], json!(true));
        assert_eq!(out2["interference"]["composite"], json!("Compute-Mesh"));
        assert_eq!(out2["interference"]["flavor"], json!("GolemProvider"));
        assert_eq!(out2["provider_flavor"], json!("GolemProvider"));
        // Reward failure folds the supply beam into ShadowMemory -> PROOF_OF_SILENCE.
        let failed = r#"{"myst_quality":1,"myst_nat":1,"ocean_alive":1,"rpc_rtt_ms":120,"loss_pct":1,"ttl_left_s":86400,"quota_pressure":0.0007,"nat_mode":"full_cone","unique_ip":true,"has_net_admin":true,"cpu_cores":4.0,"ram_mb":8192.0,"earned_myst_per_hour":0.0,"active_sessions":0,"connect_fail_rate":1.0}"#;
        let out_fail = swarm_tick(failed, "node-02", 1_000, None, None).unwrap();
        assert_eq!(out_fail["interference"]["suppressed_by_shadow"], json!(true));
        assert_eq!(out_fail["mode"], json!("PROOF_OF_SILENCE"));
        assert_eq!(out_fail["emit"], json!(false));
    }

    #[tokio::test]
    async fn full_organism_e2e() {
        let _ = rustls::crypto::aws_lc_rs::default_provider().install_default();

        // 1. Proof of Silence in the healthy state.
        let mut node_a = Organism::new("nodeA");
        let quiet = node_a.tick(&FeedMetrics::healthy(), None, 1_000).unwrap();
        assert_eq!(quiet["mode"], json!("SILENCE"));
        assert_eq!(quiet["emit"], json!(false));
        let gen1_digest = node_a.committed;

        // 2. Feed degradation opens the valve.
        let opened = node_a.tick(&FeedMetrics::degraded(), None, 1_010).unwrap();
        assert_eq!(opened["mode"], json!("HANDOFF"));
        assert_eq!(opened["gate"]["anomaly"], json!(true));
        assert_eq!(opened["gate"]["casimir"], json!(true));
        assert_eq!(opened["gate"]["auth"], json!(true));
        assert_eq!(opened["gen"], json!(2), "the dump reports the rotated gen");
        assert_eq!(opened["retired_gen"], json!(1));
        assert_eq!(opened["umbral"]["ok"], json!(true));
        assert_eq!(opened["umbral"]["proxy_blind"], json!(true));
        assert_eq!(opened["rlnc"]["ok"], json!(true));
        assert_eq!(opened["rlnc"]["loss_pct"], json!(30));
        assert!(opened["gossip"]["old_clone_similarity"].as_f64().unwrap() < 0.5);
        assert!(node_a.registry.is_revoked(1), "old epoch must be revoked");

        // 3. Transfer to nodeB over iroh: envelope + RLNC fragments (30 % loss).
        let envelope_bytes = {
            use base64::Engine as _;
            base64::engine::general_purpose::STANDARD
                .decode(opened["envelope_b64"].as_str().unwrap())
                .unwrap()
        };
        let payload = b"state-bundle|node=nodeA|gen=1".to_vec();
        let (packets, k, symbol_len) =
            stream_transport::encode_generation(&payload, 4, 8, 99).unwrap();
        let kept = stream_transport::drop_packets(packets, 30, k);
        assert!(kept.len() < 8, "30 % loss must drop packets");
        assert!(kept.len() >= k, "must keep at least k coded packets");
        let mut frames = Vec::new();
        frames.extend_from_slice(&(envelope_bytes.len() as u32).to_be_bytes());
        frames.extend_from_slice(&envelope_bytes);
        frames.extend_from_slice(&(k as u16).to_be_bytes());
        frames.extend_from_slice(&(symbol_len as u32).to_be_bytes());
        frames.extend_from_slice(&(kept.len() as u32).to_be_bytes());
        for packet in kept {
            let (coefficients, body) = packet.into_vecs();
            frames.extend_from_slice(&(coefficients.len() as u16).to_be_bytes());
            frames.extend_from_slice(&coefficients);
            frames.extend_from_slice(&(body.len() as u32).to_be_bytes());
            frames.extend_from_slice(&body);
        }

        let server = tokio::time::timeout(
            std::time::Duration::from_secs(30),
            stream_transport::bind_server(),
        )
        .await
        .expect("bind timeout")
        .expect("bind server");
        let addr = stream_transport::addr_of(&server);
        let client = tokio::time::timeout(
            std::time::Duration::from_secs(30),
            stream_transport::bind_client(),
        )
        .await
        .expect("bind timeout")
        .expect("bind client");
        let accept = tokio::spawn(async move {
            stream_transport::accept_blob(&server, 256 * 1024).await
        });
        tokio::time::timeout(
            std::time::Duration::from_secs(30),
            stream_transport::send_blob(&client, addr, &frames),
        )
        .await
        .expect("send timeout")
        .expect("send");
        let received = accept.await.expect("accept task").expect("accept blob");

        let mut at = 0usize;
        let envelope_len =
            u32::from_be_bytes(received[at..at + 4].try_into().unwrap()) as usize;
        at += 4;
        let envelope = Envelope::decode(&received[at..at + envelope_len]).expect("envelope");
        at += envelope_len;
        assert_eq!(envelope.node_id, "nodeA");
        assert_eq!(envelope.gen, 1);
        assert_eq!(envelope.pcd_digest, gen1_digest);

        let remote_k = u16::from_be_bytes(received[at..at + 2].try_into().unwrap()) as usize;
        at += 2;
        let remote_symbol_len =
            u32::from_be_bytes(received[at..at + 4].try_into().unwrap()) as usize;
        at += 4;
        let count = u32::from_be_bytes(received[at..at + 4].try_into().unwrap()) as usize;
        at += 4;
        assert_eq!(remote_k, k);
        assert_eq!(remote_symbol_len, symbol_len);

        // nodeB rebuilds the coded packets and recovers the 30 %-loss bundle.
        let mut rebuilt = Vec::with_capacity(count);
        for _ in 0..count {
            let coeff_len = u16::from_be_bytes(received[at..at + 2].try_into().unwrap()) as usize;
            at += 2;
            let coefficients = received[at..at + coeff_len].to_vec();
            at += coeff_len;
            let body_len = u32::from_be_bytes(received[at..at + 4].try_into().unwrap()) as usize;
            at += 4;
            let body = received[at..at + body_len].to_vec();
            at += body_len;
            rebuilt.push(rlnc_simdx::CodedPacket::from_vecs(coefficients, body));
        }
        let recovered = stream_transport::decode_generation(
            rebuilt,
            remote_k,
            remote_symbol_len,
            payload.len(),
        )
        .expect("nodeB decodes with 30 % loss");
        assert_eq!(recovered, payload);

        // 4. A clone that replays gen=1 dies on the Casimir Gap.
        let replay = Claim {
            gen: 1,
            digest: gen1_digest,
        };
        let blocked = node_a.tick(&FeedMetrics::degraded(), Some(replay), 1_020).unwrap();
        assert_eq!(blocked["mode"], json!("INHIBITED"));
        assert_eq!(blocked["gate"]["casimir"], json!(false));
        assert_eq!(blocked["emit"], json!(false));
        assert_eq!(blocked["gen"], json!(2), "a blocked replay must not rotate");
    }
}

/// The six revenue-bearing MYST services used for service arbitrage.
pub const MYST_SERVICE_ARBITRAGE_SERVICES: [&str; 6] = [
    "quic_scraping", "scraping", "data_transfer", "dvpn", "wireguard", "monitoring",
];

/// Service arbitrage score: MYST_per_hour / jitter_impact.
pub fn service_arbitrage_score(myst_per_hour: f32, jitter_impact: f32) -> f32 {
    let denom = if jitter_impact.abs() < 1e-9 { 1.0 } else { jitter_impact };
    myst_per_hour / denom
}

/// p99 tail-latency guard: returns true when background metabolism must drop to 0.0 %.
pub fn proof_of_silence(p99_rtt_ms: f32, d_sessions_dt: i64) -> bool {
    d_sessions_dt > 0 || p99_rtt_ms >= 250.0
}
