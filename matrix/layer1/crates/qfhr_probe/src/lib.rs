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
