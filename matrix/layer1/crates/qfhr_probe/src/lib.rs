//! qFHRR: 4-bit integer phase holography with an epoch-chiral permutation.
//!
//! A vector is `DIM` nibbles (`0..16`) instead of complex floats, so 256 phases
//! pack into 128 bytes on the wire. Binding is `(a + b) % 16`, unbinding is
//! `(c - a) % 16`, bundling is the circular mean of the phases.
//!
//! `Pi` is a bijective permutation (odd stride, coprime with the dimension).
//! It makes the binding non-commutative: `a * Pi(b) != b * Pi(a)`. The stride
//! and the shift come from the epoch `pcd_digest`, so every `gen -> gen+1`
//! turn rotates the whole phase space and old packets stop matching.
//!
//! `ChiralCommutator` packs three axes (K: epoch key, W: CfC/DGM weights,
//! F: Layer 0 feed) into one 128-byte message and extracts any axis back.

/// Default phase-vector length.
pub const DEFAULT_DIM: usize = 256;
/// Number of phase values.
pub const PHASES: u8 = 16;
/// Bytes of a packed 256-phase vector.
pub const PACKED_BYTES: usize = DEFAULT_DIM / 2;

const PHASE_MASK: u8 = PHASES - 1;

/// `cos(2*pi*k/16)`, the real part of phase `k`.
pub fn phase_cos(k: u8) -> f32 {
    use std::f32::consts::TAU;
    (TAU * (k & PHASE_MASK) as f32 / PHASES as f32).cos()
}

/// `sin(2*pi*k/16)`, the imaginary part of phase `k`.
pub fn phase_sin(k: u8) -> f32 {
    use std::f32::consts::TAU;
    (TAU * (k & PHASE_MASK) as f32 / PHASES as f32).sin()
}

fn fnv1a64(bytes: &[u8]) -> u64 {
    let mut hash = 0xcbf2_9ce4_8422_2325u64;
    for byte in bytes {
        hash ^= *byte as u64;
        hash = hash.wrapping_mul(0x0000_0100_0000_01b3);
    }
    hash
}

fn split_mix64(state: &mut u64) -> u64 {
    *state = state.wrapping_add(0x9e37_79b9_7f4a_7c15);
    let mut z = *state;
    z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
    z ^ (z >> 31)
}

fn gcd(mut a: usize, mut b: usize) -> usize {
    while b != 0 {
        let t = a % b;
        a = b;
        b = t;
    }
    a
}

/// Smallest odd stride `>= candidate` that is coprime with `dim`.
fn coprime_stride(candidate: usize, dim: usize) -> usize {
    let mut step = candidate % dim;
    if step == 0 {
        step = 1;
    }
    if step % 2 == 0 {
        step += 1;
        if step >= dim {
            step -= 2;
        }
    }
    let mut guard = 0;
    while gcd(step, dim) != 1 {
        step = (step + 2) % dim;
        if step == 0 {
            step = 1;
        }
        guard += 1;
        if guard > 4 * dim {
            return 1;
        }
    }
    step
}

/// Pack nibbles two per byte: low nibble first.
pub fn pack(phases: &[u8]) -> Vec<u8> {
    assert!(
        phases.len() % 2 == 0,
        "packing needs an even number of phases"
    );
    phases
        .chunks_exact(2)
        .map(|pair| (pair[0] & PHASE_MASK) | ((pair[1] & PHASE_MASK) << 4))
        .collect()
}

/// Inverse of [`pack`], cut to `dim` phases.
pub fn unpack(bytes: &[u8], dim: usize) -> Vec<u8> {
    let mut out = Vec::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push(byte & PHASE_MASK);
        out.push((byte >> 4) & PHASE_MASK);
    }
    out.truncate(dim);
    out
}

/// 4-bit phase vector with a chiral permutation `Pi`.
#[derive(Debug, Clone)]
pub struct QFhrr4 {
    pub dim: usize,
    perm: Vec<usize>,
    inv_perm: Vec<usize>,
}

impl QFhrr4 {
    /// Fixed permutation `Pi(i) = (7*i + 3) % dim`, made coprime if needed.
    pub fn new(dim: usize) -> Self {
        assert!(dim > 1, "a phase vector needs at least two cells");
        let step = coprime_stride(7, dim);
        Self::from_step_shift(dim, step, 3 % dim)
    }

    /// Epoch permutation: `step = odd(u32(digest[0..4]))`, `shift = u32(digest[4..8]) % dim`.
    ///
    /// `gen -> gen+1` changes the digest, so the whole phase space rotates.
    pub fn from_epoch(dim: usize, pcd_digest: &[u8]) -> Self {
        assert!(dim > 1, "a phase vector needs at least two cells");
        let word = |from: usize| -> u32 {
            let mut acc = 0u32;
            for index in from..from + 4 {
                let byte = pcd_digest.get(index).copied().unwrap_or(0);
                acc = (acc << 8) | byte as u32;
            }
            acc
        };
        let step = coprime_stride(word(0) as usize | 1, dim);
        let shift = word(4) as usize % dim;
        Self::from_step_shift(dim, step, shift)
    }

    /// `Pi(i) = (step*i + shift) % dim`.
    pub fn from_step_shift(dim: usize, step: usize, shift: usize) -> Self {
        let perm: Vec<usize> = (0..dim).map(|i| (i * step + shift) % dim).collect();
        let mut inv_perm = vec![0usize; dim];
        for (i, p) in perm.iter().enumerate() {
            inv_perm[*p] = i;
        }
        debug_assert!(
            perm.iter().copied().collect::<std::collections::BTreeSet<_>>().len() == dim,
            "permutation must be bijective"
        );
        Self {
            dim,
            perm,
            inv_perm,
        }
    }

    pub fn perm(&self) -> &[usize] {
        &self.perm
    }

    /// Deterministic 4-bit phases from a seed. Not a cipher: the stream only has
    /// to be stable across nodes so two sides agree on the same vector.
    pub fn from_seed(&self, seed: &str) -> Vec<u8> {
        self.from_seed_bytes(seed.as_bytes())
    }

    pub fn from_seed_bytes(&self, seed: &[u8]) -> Vec<u8> {
        let mut state = fnv1a64(seed) | 1;
        let mut out = Vec::with_capacity(self.dim);
        while out.len() < self.dim {
            let word = split_mix64(&mut state);
            for slot in 0..16 {
                out.push(((word >> (slot * 4)) as u8) & PHASE_MASK);
                if out.len() == self.dim {
                    break;
                }
            }
        }
        out
    }

    pub fn bind(&self, a: &[u8], b: &[u8]) -> Vec<u8> {
        a.iter()
            .zip(b.iter())
            .map(|(x, y)| (x.wrapping_add(*y)) & PHASE_MASK)
            .collect()
    }

    pub fn unbind(&self, c: &[u8], a: &[u8]) -> Vec<u8> {
        c.iter()
            .zip(a.iter())
            .map(|(x, y)| (x.wrapping_sub(*y)) & PHASE_MASK)
            .collect()
    }

    pub fn chiral_permute(&self, vector: &[u8]) -> Vec<u8> {
        self.perm.iter().map(|p| vector[*p]).collect()
    }

    pub fn chiral_unpermute(&self, vector: &[u8]) -> Vec<u8> {
        self.inv_perm.iter().map(|p| vector[*p]).collect()
    }

    pub fn perm_pow(&self, vector: &[u8], power: usize) -> Vec<u8> {
        let mut current = vector.to_vec();
        for _ in 0..power {
            current = self.chiral_permute(&current);
        }
        current
    }

    pub fn unperm_pow(&self, vector: &[u8], power: usize) -> Vec<u8> {
        let mut current = vector.to_vec();
        for _ in 0..power {
            current = self.chiral_unpermute(&current);
        }
        current
    }

    /// Antipodal (inverse-phase) beam: `p -> (-p) mod 16`.
    pub fn antipode(&self, vector: &[u8]) -> Vec<u8> {
        vector
            .iter()
            .map(|p| (PHASES - (p & PHASE_MASK)) & PHASE_MASK)
            .collect()
    }

    /// Circular mean of the phases (superposition).
    pub fn bundle(&self, vectors: &[&[u8]]) -> Vec<u8> {
        if vectors.is_empty() {
            return vec![0; self.dim];
        }
        let mut out = Vec::with_capacity(self.dim);
        for index in 0..self.dim {
            let mut re = 0.0f64;
            let mut im = 0.0f64;
            for vector in vectors {
                let phase = vector[index];
                re += phase_cos(phase) as f64;
                im += phase_sin(phase) as f64;
            }
            let turns = im.atan2(re) / (std::f64::consts::TAU) * PHASES as f64;
            let rounded = turns.round().rem_euclid(PHASES as f64) as u8;
            out.push(rounded & PHASE_MASK);
        }
        out
    }

/// Normalized phase agreement in `[-1, 1]`.
    pub fn similarity(&self, a: &[u8], b: &[u8]) -> f32 {
        if self.dim == 0 {
            return 0.0;
        }
        let sum: f32 = a
            .iter()
            .zip(b.iter())
            .map(|(x, y)| phase_cos(x.wrapping_sub(*y) & PHASE_MASK))
            .sum();
        sum / self.dim as f32
    }

    /// `1 - similarity`: the ASAL novelty of a trajectory.
    pub fn novelty(&self, baseline: &[u8], current: &[u8]) -> f32 {
        1.0 - self.similarity(baseline, current)
    }
}

/// ShadowMemory: a 128-byte anti-spectrum (256 four-bit phases) that stores
/// only failed configurations.  High resonance with it penalizes a trajectory.
#[derive(Debug, Clone)]
pub struct ShadowMemory {
    qf: QFhrr4,
    /// Packed 4-bit phases (256 phases -> 128 bytes).
    shadow: Vec<u8>,
    /// Number of failed bundles folded in.
    bundles: usize,
}

impl ShadowMemory {
    pub fn new(dim: usize) -> Self {
        Self {
            qf: QFhrr4::new(dim),
            shadow: vec![0u8; dim / 2],
            bundles: 0,
        }
    }

    /// Fold a failed configuration vector into the anti-spectrum.
    pub fn bundle_fail(&mut self, failed: &[u8]) {
        let unpacked = unpack(&self.shadow, self.qf.dim);
        let bundled = self.qf.bundle(&[&unpacked, failed]);
        self.shadow = pack(&bundled);
        self.bundles = self.bundles.saturating_add(1);
    }

    /// Cosine resonance of a candidate with the shadow (0..=1).  High means
    /// the candidate looks like a previously failed trajectory.
    pub fn resonance(&self, candidate: &[u8]) -> f32 {
        let unpacked = unpack(&self.shadow, self.qf.dim);
        self.qf.similarity(&unpacked, candidate).max(0.0)
    }

    /// True when the candidate is too close to a failed trajectory.
    pub fn blocks(&self, candidate: &[u8], threshold: f32) -> bool {
        self.resonance(candidate) >= threshold
    }

    pub fn packed(&self) -> &[u8] {
        &self.shadow
    }

    pub fn bundles(&self) -> usize {
        self.bundles
    }

    /// Granular `(ASN + region + transport)` path vector: a node on the same
    /// ASN does not fail blindly; it changes the transport first.
    pub fn path_vector(&self, asn: &str, region: &str, protocol: &str) -> Vec<u8> {
        self.qf.from_seed(&format!(
            "failed-path:asn={}:region={}:protocol={}",
            asn.trim().to_ascii_lowercase(),
            region.trim().to_ascii_lowercase(),
            protocol.trim().to_ascii_lowercase()
        ))
    }

    pub fn bundle_fail_path(&mut self, asn: &str, region: &str, protocol: &str) {
        let failed = self.path_vector(asn, region, protocol);
        self.bundle_fail(&failed);
    }

    pub fn resonance_path(&self, asn: &str, region: &str, protocol: &str) -> f32 {
        let candidate = self.path_vector(asn, region, protocol);
        self.resonance(&candidate)
    }

    pub fn blocks_path(&self, asn: &str, region: &str, protocol: &str, threshold: f32) -> bool {
        self.resonance_path(asn, region, protocol) >= threshold
    }

    /// Unpacked anti-spectrum (4-bit phases) for beam interference.
    pub fn vector(&self) -> Vec<u8> {
        unpack(&self.shadow, self.qf.dim)
    }
}

/// Minimal quota headroom `(1 - QuotaPressure)` that still lets a
/// constructive resonance happen. `quota_pressure = 0.0` is a fresh quota
/// (full headroom), `1.0` is an exhausted quota.
pub const QUOTA_MIN_HEADROOM: f32 = 0.05;
/// `QuotaPressure` above which the quota counts as exhausted (`> 0.95`).
pub const QUOTA_SILENCE_PRESSURE: f32 = 1.0 - QUOTA_MIN_HEADROOM;
/// ShadowMemory resonance above which the capability beam is annihilated.
pub const SHADOW_BLOCK_RESONANCE: f32 = 0.3;

/// Outcome of the counter-propagating interference `nu(+1) <> nubar(-1)`.
#[derive(Debug, Clone, PartialEq)]
pub struct BeamOutcome {
    /// Spectral overlap of `nu` with the antipode of `nubar` (0..=1).
    pub overlap: f32,
    /// `1 - quota_pressure` clamped to 0..=1 (1 = fresh quota).
    pub quota_headroom: f32,
    /// True when the beams add constructively and pick a composite profile.
    pub constructive: bool,
    /// `nu` resonates with a failed path in ShadowMemory.
    pub suppressed_by_shadow: bool,
    /// QuotaPressure is known and the headroom is below
    /// [`QUOTA_MIN_HEADROOM`] (`quota_pressure > 0.95`).
    pub quota_insufficient: bool,
    /// `PROOF_OF_SILENCE` on destructive interference, `RESONANT` otherwise.
    pub mode: String,
    /// Composite protocol chosen by the constructive resonance.
    pub composite: String,
    /// Flavor that goes with the composite protocol.
    pub flavor: String,
}

impl BeamOutcome {
    pub fn silent(&self) -> bool {
        self.mode == "PROOF_OF_SILENCE"
    }
}

/// Pick a real composite protocol and flavor from `W_supply` + `F_demand`.
///
/// Full-Cone with NET_ADMIN and a unique IP -> `Direct-FullCone` + `MystTraffic`;
/// Symmetric / Split-Socket with NET_ADMIN -> `SplitSocket-MTU1280` +
/// `MystTraffic`; a host without a unique IP or NET_ADMIN and with spare
/// CPU/RAM -> `Compute-Mesh` + `GolemProvider` (wasmtime) / `OceanPhase2` (KVM).
pub fn pick_composite(supply: &SupplyW, has_kvm: bool, demand: &DemandF) -> (String, String) {
    let nat = supply.nat_mode.trim().to_ascii_lowercase();
    if supply.unique_ip && supply.has_net_admin && nat == "full_cone" && !supply.split_socket {
        ("Direct-FullCone".to_string(), "MystTraffic".to_string())
    } else if supply.has_net_admin && (nat == "symmetric" || supply.split_socket) {
        ("SplitSocket-MTU1280".to_string(), "MystTraffic".to_string())
    } else if !(supply.unique_ip && supply.has_net_admin)
        && supply.cpu_cores >= 1.0
        && supply.ram_mb >= 2048.0
    {
        (
            "Compute-Mesh".to_string(),
            if has_kvm { "OceanPhase2".to_string() } else { "GolemProvider".to_string() },
        )
    } else if demand.ocean_compute >= 0.5 && supply.cpu_cores >= 2.0 && supply.ram_mb >= 2048.0 {
        ("Compute-Mesh".to_string(), "OceanPhase2".to_string())
    } else {
        ("Relay-Mesh".to_string(), "IrohRelay".to_string())
    }
}

/// Counter-propagating interference of the capability beam `nu` (Supply,
/// polarity `+1`) and the inverse beam `nubar` (Demand + ShadowMemory +
/// Biscuit, polarity `-1`).
///
/// Destructive interference (shadow match or not enough quota headroom) falls
/// back to `PROOF_OF_SILENCE`; constructive interference chooses a composite
/// protocol + flavor.
pub fn interfere(
    nu: &[u8],
    nubar: &[u8],
    shadow: &ShadowMemory,
    quota_pressure: f32,
    quota_known: bool,
) -> BeamOutcome {
    let qf = &shadow.qf;
    let anti = qf.antipode(nubar);
    let overlap = ((qf.similarity(nu, &anti) + 1.0) * 0.5).clamp(0.0, 1.0);
    let suppressed_by_shadow = shadow.blocks(nu, SHADOW_BLOCK_RESONANCE)
        || shadow.resonance(nu) >= SHADOW_BLOCK_RESONANCE;
    // QuotaPressure 0.0 = fresh quota (full headroom), 1.0 = exhausted.
    let pressure = if quota_pressure.is_finite() {
        quota_pressure.clamp(0.0, 1.0)
    } else {
        0.0
    };
    let quota_headroom = (1.0 - pressure).clamp(0.0, 1.0);
    let quota_insufficient = quota_known && quota_headroom < QUOTA_MIN_HEADROOM;
    let constructive = !suppressed_by_shadow && !quota_insufficient && overlap >= 0.35;
    let (composite, flavor) = if constructive {
        ("Relay-Mesh", "IrohRelay")
    } else if quota_insufficient {
        ("Safe-TCP-scraping", "GolemProvider")
    } else {
        ("Safe-TCP-scraping", "IrohRelay")
    };
    BeamOutcome {
        overlap: round3(overlap),
        quota_headroom: round3(quota_headroom),
        constructive,
        suppressed_by_shadow,
        quota_insufficient,
        mode: if constructive {
            "RESONANT".to_string()
        } else {
            "PROOF_OF_SILENCE".to_string()
        },
        composite: composite.to_string(),
        flavor: flavor.to_string(),
    }
}

/// When a `(ASN + region + protocol)` path is blocked, try another transport
/// before leaving the substrate: UDP WireGuard -> TCP scraping.
pub fn transport_failover(protocol: &str, supported: &[&str]) -> String {
    let proto = protocol.trim().to_ascii_lowercase();
    let wants_udp_free = matches!(proto.as_str(), "udp" | "wireguard" | "dvpn" | "quic");
    if wants_udp_free {
        let tcp: Vec<&str> = ["quic_scraping", "vless", "openvpn", "scraping", "data_transfer", "monitoring"]
            .into_iter()
            .filter(|name| supported.is_empty() || supported.contains(name))
            .collect();
        if !tcp.is_empty() {
            return tcp.join(",");
        }
    }
    supported.join(",")
}

/// Three-axis memory: `X0 * Pi(X1) * Pi^2(X2)`.
///
/// `K` is the epoch key (Iroh id / Biscuit), `W` the CfC and DGM weights, `F`
/// the Layer 0 feed. The order matters, so an auditor can tell `(K, W, F)` from
/// `(F, W, K)` and `(W, F, K)`.
#[derive(Debug, Clone)]
pub struct ChiralCommutator {
    qf: QFhrr4,
}

impl ChiralCommutator {
    /// Commutator bound to an epoch digest (the `pcd_digest` of the slot).
    pub fn from_epoch(pcd_digest: &[u8]) -> Self {
        Self {
            qf: QFhrr4::from_epoch(DEFAULT_DIM, pcd_digest),
        }
    }

    pub fn with_dim(dim: usize, pcd_digest: &[u8]) -> Self {
        Self {
            qf: QFhrr4::from_epoch(dim, pcd_digest),
        }
    }

    pub fn qfhrr(&self) -> &QFhrr4 {
        &self.qf
    }

    /// `X0 * Pi(X1) * Pi^2(X2)`.
    pub fn commute(&self, x0: &[u8], x1: &[u8], x2: &[u8]) -> Vec<u8> {
        let p1 = self.qf.perm_pow(x1, 1);
        let p2 = self.qf.perm_pow(x2, 2);
        self.qf.bind(&self.qf.bind(x0, &p1), &p2)
    }

    /// Recover the third axis from `(state, X0, X1)` without opening the rest.
    pub fn extract_axis2(&self, state: &[u8], x0: &[u8], x1: &[u8]) -> Vec<u8> {
        let p1 = self.qf.perm_pow(x1, 1);
        let rest = self.qf.unbind(&self.qf.unbind(state, x0), &p1);
        self.qf.unperm_pow(&rest, 2)
    }

    /// The 128-byte gossip payload for the three axes.
    pub fn message_128(&self, k: &[u8], w: &[u8], f: &[u8]) -> [u8; PACKED_BYTES] {
        let mut message = [0u8; PACKED_BYTES];
        let packed = pack(&self.commute(k, w, f));
        message.copy_from_slice(&packed[..PACKED_BYTES]);
        message
    }

    /// True when the observed feed is orthogonal to the predicted one: the
    /// bifurcation valve must open (no central orchestrator needed).
    pub fn feed_mismatch(&self, predicted: &[u8], observed: &[u8], threshold: f32) -> bool {
        self.qf.similarity(predicted, observed) < threshold
    }
}

/// Full five-channel reward profile of myst:1.43.8.
pub const MYST_FULL_SERVICES: &str = "scraping,data_transfer,dvpn,wireguard,monitoring";
/// Safe profile: no open exit traffic (high jitter, UDP loss or MYST_SAFE_EXIT).
pub const MYST_SAFE_SERVICES: &str = "scraping,data_transfer,monitoring";

/// `W_supply`: what this host can really provide.
#[derive(Debug, Clone)]
pub struct SupplyW {
    pub nat_mode: String,
    pub sysctl_ok: bool,
    pub split_socket: bool,
    pub unique_ip: bool,
    pub has_net_admin: bool,
    pub cpu_cores: f32,
    pub ram_mb: f32,
    pub safe_exit: bool,
    pub high_jitter: bool,
    pub bad_subnets: Vec<String>,
    /// `/dev/kvm` availability for the Golem/Ocean compute runtime.
    pub has_kvm: bool,
}

impl Default for SupplyW {
    fn default() -> Self {
        Self {
            nat_mode: "full_cone".to_string(),
            sysctl_ok: true,
            split_socket: false,
            unique_ip: true,
            has_net_admin: true,
            cpu_cores: 2.0,
            ram_mb: 2048.0,
            safe_exit: false,
            high_jitter: false,
            bad_subnets: Vec::new(),
            has_kvm: false,
        }
    }
}

impl SupplyW {
    pub fn ready(&self) -> bool {
        self.sysctl_ok && self.unique_ip && self.has_net_admin
    }

    pub fn ocean_capable(&self) -> bool {
        self.unique_ip && self.cpu_cores >= 2.0 && self.ram_mb >= 2048.0
    }

    pub fn phases(&self, qf: &QFhrr4) -> Vec<u8> {
        let bad = if self.bad_subnets.is_empty() {
            "none".to_string()
        } else {
            self.bad_subnets.join("+")
        };
        qf.from_seed(&format!(
            "supply:nat={}:sysctl={}:split={}:unique={}:netadmin={}:cpu={:.1}:ram={:.0}:safe={}:jitter={}:bad={}:kvm={}",
            self.nat_mode, self.sysctl_ok, self.split_socket, self.unique_ip,
            self.has_net_admin, self.cpu_cores, self.ram_mb, self.safe_exit,
            self.high_jitter, bad, self.has_kvm
        ))
    }

    pub fn bad_subnet_resonance(&self, qf: &QFhrr4, shadow: &ShadowMemory) -> f32 {
        if self.bad_subnets.is_empty() {
            return 0.0;
        }
        self.bad_subnets
            .iter()
            .map(|subnet| shadow.resonance(&qf.from_seed(&format!("bad-subnet:{subnet}"))))
            .fold(0.0f32, f32::max)
    }

    /// Chiral resonance `commute(K, W_supply, F_demand)` -> profile.
    pub fn resonate(
        &self,
        demand: &DemandF,
        commutator: &ChiralCommutator,
        key: &[u8],
        shadow: &ShadowMemory,
    ) -> ResonanceDecision {
        let qf = commutator.qfhrr();
        let w = self.phases(qf);
        let f = demand.phases(qf);
        let state = commutator.commute(key, &w, &f);
        let recovered = commutator.extract_axis2(&state, key, &w);
        let fit = qf.similarity(&recovered, &f).max(0.0);
        let direct = (qf.similarity(&w, &f) + 1.0) * 0.5;
        let shadow_penalty = self.bad_subnet_resonance(qf, shadow);
        let resonance = (fit * 0.4 + direct * 0.4 + (1.0 - shadow_penalty) * 0.2)
            .clamp(0.0, 1.0);
        let split = self.has_net_admin
            && (self.split_socket || self.nat_mode != "full_cone");
        let full = self.ready()
            && !self.safe_exit
            && !self.high_jitter
            && (self.nat_mode == "full_cone" || split);
        let myst_services = if full {
            MYST_FULL_SERVICES
        } else {
            MYST_SAFE_SERVICES
        };
        let ocean = self.ocean_capable() && demand.ocean_compute >= 0.5;
        // Without a unique IP or NET_ADMIN WireGuard is not possible: the node
        // falls back to the Iroh relay instead of going dark.
        let relay = self.sysctl_ok
            && (!self.unique_ip
                || !self.has_net_admin
                || split
                || ocean
                || demand.iroh_relay >= 0.5);
        let flavor = if relay { "IrohRelay" } else { "WireGuard" };
        let packed = pack(&state);
        ResonanceDecision {
            myst_services: myst_services.to_string(),
            ocean,
            split_socket: split,
            relay,
            flavor: flavor.to_string(),
            resonance: round3(resonance),
            supply_demand: round3(((qf.similarity(&w, &f) + 1.0) * 0.5).clamp(0.0, 1.0)),
            demand_recovered: qf.similarity(&recovered, &f) > 0.999,
            shadow_penalty: round3(shadow_penalty),
            commute_128: packed[..PACKED_BYTES].to_vec(),
        }
    }
}

/// `F_demand`: what external networks ask from this node right now.
#[derive(Debug, Clone)]
pub struct DemandF {
    pub p2p_wireguard: f32,
    pub partner_dvpn: f32,
    pub b2b_scraping: f32,
    pub b2b_data_transfer: f32,
    pub ocean_compute: f32,
    pub iroh_relay: f32,
}

impl Default for DemandF {
    fn default() -> Self {
        Self {
            p2p_wireguard: 0.6,
            partner_dvpn: 0.7,
            b2b_scraping: 0.5,
            b2b_data_transfer: 0.5,
            ocean_compute: 0.0,
            iroh_relay: 0.3,
        }
    }
}

impl DemandF {
    pub fn phases(&self, qf: &QFhrr4) -> Vec<u8> {
        qf.from_seed(&format!(
            "demand:wireguard={:.2}:dvpn={:.2}:scraping={:.2}:data_transfer={:.2}:ocean={:.2}:iroh_relay={:.2}",
            self.p2p_wireguard, self.partner_dvpn, self.b2b_scraping,
            self.b2b_data_transfer, self.ocean_compute, self.iroh_relay
        ))
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct ResonanceDecision {
    pub myst_services: String,
    pub ocean: bool,
    pub split_socket: bool,
    pub relay: bool,
    pub flavor: String,
    pub resonance: f32,
    pub supply_demand: f32,
    pub demand_recovered: bool,
    pub shadow_penalty: f32,
    pub commute_128: Vec<u8>,
}

fn round3(value: f32) -> f32 {
    (value * 1000.0).round() / 1000.0
}

#[cfg(test)]
mod tests {
    use super::*;

    fn vectors() -> (QFhrr4, Vec<u8>, Vec<u8>) {
        let qf = QFhrr4::new(DEFAULT_DIM);
        let a = qf.from_seed("node-01:route-akash");
        let b = qf.from_seed("node-02:route-akash");
        (qf, a, b)
    }

    #[test]
    fn chiral_binding_is_non_commutative_and_invertible() {
        let (qf, a, b) = vectors();
        let forward = qf.bind(&a, &qf.chiral_permute(&b));
        let backward = qf.bind(&b, &qf.chiral_permute(&a));
        assert!(qf.similarity(&forward, &backward) < 0.5);

        let recovered = qf.chiral_unpermute(&qf.unbind(&forward, &a));
        assert_eq!(recovered, b);
        assert!((qf.similarity(&recovered, &b) - 1.0).abs() < 1e-6);

        // Superposition keeps a high similarity with each part.
        let bundled = qf.bundle(&[&a, &b]);
        assert!(qf.similarity(&bundled, &a) > 0.4);
    }

    #[test]
    fn epoch_digest_rotates_the_permutation() {
        let gen1 = [0x11u8; 32];
        let gen2 = [0x22u8; 32];
        let pi1 = QFhrr4::from_epoch(DEFAULT_DIM, &gen1);
        let pi2 = QFhrr4::from_epoch(DEFAULT_DIM, &gen2);
        assert_ne!(pi1.perm(), pi2.perm());
        // Same epoch, same rotation: both sides agree without a server.
        let also1 = QFhrr4::from_epoch(DEFAULT_DIM, &gen1);
        assert_eq!(pi1.perm(), also1.perm());

        // Every epoch permutation is still bijective.
        let distinct: std::collections::BTreeSet<usize> = pi2.perm().iter().copied().collect();
        assert_eq!(distinct.len(), DEFAULT_DIM);

        // The rotation actually scrambles a vector.
        let v = pi1.from_seed("weights:cfc_b2");
        let rotated = pi2.chiral_permute(&v);
        assert!(pi2.similarity(&v, &rotated) < 0.95);
    }

    #[test]
    fn three_axis_commutator_is_ordered_and_extracts_feed_axis() {
        let cc = ChiralCommutator::from_epoch(b"epoch:gen=2:iroh-id-7f3a9c11");
        let qf = cc.qfhrr();
        let k = qf.from_seed("epoch:gen=2:iroh_id");
        let w = qf.from_seed("weights:cfc_b2:dgm_0.9");
        let f = qf.from_seed("feed:myst_ok:ocean_ok");

        let forward = cc.commute(&k, &w, &f);
        let inverse = cc.commute(&f, &w, &k);
        let reorder = cc.commute(&w, &f, &k);

        assert!(qf.similarity(&forward, &inverse) < 0.5);
        assert!(qf.similarity(&forward, &reorder) < 0.5);
        assert!(qf.similarity(&inverse, &reorder) < 0.5);

        let recovered = cc.extract_axis2(&forward, &k, &w);
        assert_eq!(recovered, f);
        assert!((qf.similarity(&recovered, &f) - 1.0).abs() < 1e-6);
    }

    #[test]
    fn packed_message_is_128_bytes_and_roundtrips() {
        let cc = ChiralCommutator::from_epoch(b"epoch:gen=3");
        let qf = cc.qfhrr();
        let k = qf.from_seed("k");
        let w = qf.from_seed("w");
        let f = qf.from_seed("f");
        let message = cc.message_128(&k, &w, &f);
        assert_eq!(message.len(), PACKED_BYTES);
        assert_eq!(unpack(&message, DEFAULT_DIM), cc.commute(&k, &w, &f));
    }

    #[test]
    fn shadow_memory_blocks_failed_profile() {
        let mut shadow = ShadowMemory::new(DEFAULT_DIM);
        let qf = QFhrr4::new(DEFAULT_DIM);
        let failed = qf.from_seed("failed-config:quality=0");
        shadow.bundle_fail(&failed);
        assert_eq!(shadow.bundles(), 1);
        // A candidate identical to the failed one should be blocked.
        let candidate = qf.from_seed("failed-config:quality=0");
        assert!(shadow.blocks(&candidate, 0.5) || shadow.resonance(&candidate) > 0.3,
                "shadow should resonate with failed profile");
        // A different candidate should have lower resonance.
        let healthy = qf.from_seed("healthy-config:quality=1");
        let r_failed = shadow.resonance(&candidate);
        let r_healthy = shadow.resonance(&healthy);
        assert!(r_failed >= r_healthy,
                "failed profile should resonate more than healthy one");
    }

    #[test]
    fn demand_supply_resonance_selects_profiles() {
        let cc = ChiralCommutator::from_epoch(b"epoch:demand-supply");
        let qf = cc.qfhrr();
        let k = qf.from_seed("epoch:1:node-02");
        let shadow = ShadowMemory::new(DEFAULT_DIM);
        let full = SupplyW::default();
        let choice = full.resonate(&DemandF::default(), &cc, &k, &shadow);
        assert_eq!(choice.myst_services, MYST_FULL_SERVICES);
        assert!(choice.demand_recovered);
        assert!(choice.resonance > 0.0);
        assert_eq!(choice.commute_128.len(), PACKED_BYTES);

        let symmetric = SupplyW { nat_mode: "symmetric".to_string(), ..SupplyW::default() };
        let split = symmetric.resonate(&DemandF::default(), &cc, &k, &shadow);
        assert!(split.split_socket);
        assert_eq!(split.myst_services, MYST_FULL_SERVICES);

        let safe = SupplyW { safe_exit: true, ..SupplyW::default() };
        let safe_choice = safe.resonate(&DemandF::default(), &cc, &k, &shadow);
        assert_eq!(safe_choice.myst_services, MYST_SAFE_SERVICES);

        let hosting = SupplyW { cpu_cores: 2.0, ram_mb: 4096.0, ..SupplyW::default() };
        let demand = DemandF { ocean_compute: 1.0, iroh_relay: 1.0, ..DemandF::default() };
        let hosting_choice = hosting.resonate(&demand, &cc, &k, &shadow);
        assert!(hosting_choice.ocean);
        assert!(hosting_choice.relay);
        assert_eq!(hosting_choice.flavor, "IrohRelay");
    }

    #[test]
    fn counter_interference_resonates_and_suppresses() {
        let mut shadow = ShadowMemory::new(DEFAULT_DIM);
        let qf = QFhrr4::new(DEFAULT_DIM);
        let supply = SupplyW::default();
        let demand = DemandF::default();
        // Real beams: nu from W_supply, nubar from F_demand + ShadowMemory + Biscuit.
        let nu = supply.phases(&qf);
        let biscuit = qf.from_seed("biscuit:slot:node-02:gen1");
        let nubar = qf.bundle(&[&demand.phases(&qf), &shadow.vector(), &biscuit]);
        // Fresh quota (pressure 0.0007) + clean shadow -> constructive resonance.
        let resonant = interfere(&nu, &nubar, &shadow, 0.0007, true);
        assert!(resonant.constructive, "healthy beams must resonate: {resonant:?}");
        assert!(!resonant.silent());
        assert!(resonant.quota_headroom > 0.99);
        let (composite, flavor) = pick_composite(&supply, supply.has_kvm, &demand);
        assert_eq!(composite, "Direct-FullCone");
        assert_eq!(flavor, "MystTraffic");
        // Medium pressure 0.1667 is still healthy (headroom 0.83).
        assert!(interfere(&nu, &nubar, &shadow, 0.1667, true).constructive);
        // Exhausted quota (pressure 0.98 > 0.95) -> PROOF_OF_SILENCE.
        let starved = interfere(&nu, &nubar, &shadow, 0.98, true);
        assert!(starved.quota_insufficient);
        assert!(starved.silent());
        assert_eq!(starved.flavor, "GolemProvider");
        // ShadowMemory match -> destructive interference -> PROOF_OF_SILENCE.
        shadow.bundle_fail(&nu);
        let blocked = interfere(&nu, &nubar, &shadow, 0.0007, true);
        assert!(blocked.suppressed_by_shadow);
        assert!(blocked.silent());
        assert!(!blocked.constructive);
    }

    #[test]
    fn pick_composite_distinguishes_real_supply_profiles() {
        let demand = DemandF::default();
        // node-02: Full-Cone + NET_ADMIN + unique IP.
        let full = SupplyW { nat_mode: "full_cone".into(), unique_ip: true,
            has_net_admin: true, cpu_cores: 4.0, ram_mb: 8192.0, ..SupplyW::default() };
        assert_eq!(pick_composite(&full, false, &demand),
                   ("Direct-FullCone".to_string(), "MystTraffic".to_string()));
        // node-03: Symmetric + NET_ADMIN -> Split-Socket.
        let symmetric = SupplyW { nat_mode: "symmetric".into(), split_socket: true,
            unique_ip: true, has_net_admin: true, cpu_cores: 4.0, ram_mb: 8192.0,
            ..SupplyW::default() };
        assert_eq!(pick_composite(&symmetric, false, &demand),
                   ("SplitSocket-MTU1280".to_string(), "MystTraffic".to_string()));
        // node-04: Hosting 2vCPU, no unique IP / NET_ADMIN -> Compute-Mesh.
        let hosting = SupplyW { nat_mode: "full_cone".into(), unique_ip: false,
            has_net_admin: false, cpu_cores: 2.0, ram_mb: 4096.0, has_kvm: false,
            ..SupplyW::default() };
        assert_eq!(pick_composite(&hosting, hosting.has_kvm, &demand),
                   ("Compute-Mesh".to_string(), "GolemProvider".to_string()));
        let hosting_kvm = SupplyW { has_kvm: true, ..hosting.clone() };
        assert_eq!(pick_composite(&hosting_kvm, hosting_kvm.has_kvm, &demand),
                   ("Compute-Mesh".to_string(), "OceanPhase2".to_string()));
    }

    #[test]
    fn granular_shadow_separates_asn_region_protocol() {
        let mut shadow = ShadowMemory::new(DEFAULT_DIM);
        shadow.bundle_fail_path("AS64500", "eu-west", "udp");
        assert!(shadow.resonance_path("as64500", "EU-WEST", "udp") > 0.0);
        let blocked = shadow.resonance_path("AS64500", "eu-west", "udp");
        let other = shadow.resonance_path("AS64500", "eu-west", "tcp");
        assert!(blocked >= other, "same path must resonate at least as much");
        assert_eq!(shadow.bundles(), 1);
        // Transport failover keeps the host on TCP scraping, not dead.
        let failover = transport_failover("udp", &["scraping", "data_transfer", "monitoring"]);
        assert_eq!(failover, "scraping,data_transfer,monitoring");
    }

    #[test]
    fn feed_mismatch_detects_an_orthogonal_feed() {
        let cc = ChiralCommutator::from_epoch(b"epoch:gen=4");
        let qf = cc.qfhrr();
        let expected = qf.from_seed("feed:myst_ok:ocean_ok");
        let same = expected.clone();
        let other = qf.from_seed("feed:myst_down:ocean_ok");
        assert!(!cc.feed_mismatch(&expected, &same, 0.6));
        assert!(cc.feed_mismatch(&expected, &other, 0.6));
    }
}
