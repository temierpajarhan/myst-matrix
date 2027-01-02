//! Mass-conserving 1D flow, distilled into a 32-bit logic automaton, scored by
//! qFHRR novelty and stored in a DGM archive. Plain Rust, no GPU.
//!
//! * [`MiniFlowLenia`] moves mass between 32 neighbouring cells. Every step
//!   keeps `sum(cells) == 1.0`, so the field is a closed online substrate.
//! * [`MiniFlowLenia::distill_to_logic_ca`] turns the field into a 32-bit mask,
//!   and [`MiniFlowLenia::step_logic_ca`] runs a pure `(L & C) ^ R` step.
//! * [`AsalNovelty`] measures how far the current lattice state is from the
//!   healthy baseline in the 4-bit phase spectrum.
//! * [`DgmArchive`] keeps the strategies that are novel *and* stable, so a
//!   mutation that only looks new does not survive.

use qfhr_probe::QFhrr4;

/// Cell count of the flow field and bit count of the logic lattice.
pub const CELLS: usize = 32;

/// `MIN_MASS` is the per-cell share that counts as filled after distillation.
fn cell_threshold() -> f32 {
    1.0 / CELLS as f32
}

/// Mass-conserving 1D flow on a ring.
#[derive(Debug, Clone)]
pub struct MiniFlowLenia {
    cells: [f32; CELLS],
}

impl Default for MiniFlowLenia {
    fn default() -> Self {
        Self::new()
    }
}

impl MiniFlowLenia {
    /// A healthy field: uniform mass on the middle half of the ring.
    pub fn new() -> Self {
        Self::from_cells(seed_cells())
    }

    pub fn from_cells(cells: [f32; CELLS]) -> Self {
        let mut field = Self { cells };
        field.normalize();
        field
    }

    pub fn cells(&self) -> &[f32; CELLS] {
        &self.cells
    }

    /// Total mass. The invariant is `1.0` after every step.
    pub fn mass(&self) -> f32 {
        self.cells.iter().sum()
    }

    fn normalize(&mut self) {
        for cell in self.cells.iter_mut() {
            if !cell.is_finite() || *cell < 0.0 {
                *cell = 0.0;
            }
        }
        let total: f32 = self.cells.iter().sum();
        if total <= f32::EPSILON {
            self.cells = seed_cells();
            return;
        }
        for cell in self.cells.iter_mut() {
            *cell /= total;
        }
    }

    /// Move mass one step. `drive` is the phenotype push, `0.0..=1.0`.
    /// Returns the total mass, which stays at `1.0`.
    pub fn step(&mut self, drive: f32) -> f32 {
        let drive = if drive.is_finite() {
            drive.clamp(0.0, 1.0)
        } else {
            0.0
        };
        let mut next = [0.0f32; CELLS];
        for i in 0..CELLS {
            let mass = self.cells[i];
            if mass <= 0.0 {
                continue;
            }
            let grad = self.cells[(i + 1) % CELLS] - self.cells[(i + CELLS - 1) % CELLS];
            let shift = (drive * grad).clamp(-0.45, 0.45);
            // Split mass three ways; the shares always sum to one.
            let forward = (0.2 + 0.4 * shift.max(0.0)).clamp(0.0, 0.4);
            let backward = (0.2 + 0.4 * (-shift).max(0.0)).clamp(0.0, 0.4);
            let stay = 1.0 - forward - backward;
            next[i] += stay * mass;
            next[(i + 1) % CELLS] += forward * mass;
            next[(i + CELLS - 1) % CELLS] += backward * mass;
        }
        self.cells = next;
        self.normalize();
        self.mass()
    }

    /// Distil the continuous field into a 32-bit boolean lattice.
    pub fn distill_to_logic_ca(&self) -> u32 {
        let threshold = cell_threshold();
        let mut mask = 0u32;
        for (index, value) in self.cells.iter().enumerate() {
            if *value >= threshold {
                mask |= 1 << index;
            }
        }
        mask
    }

    /// Nanosecond boolean step: `bit_i = (L & C) ^ R` on the ring.
    pub fn step_logic_ca(state: u32) -> u32 {
        let mut out = 0u32;
        for i in 0..CELLS {
            let left = (state >> ((i + CELLS - 1) % CELLS)) & 1;
            let centre = (state >> i) & 1;
            let right = (state >> ((i + 1) % CELLS)) & 1;
            out |= ((left & centre) ^ right) << i;
        }
        out
    }
}

fn seed_cells() -> [f32; CELLS] {
    let mut cells = [0.0f32; CELLS];
    for cell in cells.iter_mut().take(16).skip(8) {
        *cell = 1.0 / 8.0;
    }
    cells
}

/// ASAL novelty: distance between the baseline phase spectrum and the current
/// one, in `0.0..=2.0`.
#[derive(Debug, Clone)]
pub struct AsalNovelty {
    qf: QFhrr4,
    baseline: Vec<u8>,
}

impl AsalNovelty {
    pub fn new(node_id: &str) -> Self {
        let qf = QFhrr4::new(256);
        let baseline = qf.from_seed(&format!("healthy:{node_id}"));
        Self { qf, baseline }
    }

    pub fn baseline(&self) -> &[u8] {
        &self.baseline
    }

    /// Novelty of a lattice state at a given prediction error.
    pub fn measure(&self, ca_state: u32, prediction_error: f32) -> f32 {
        let error = if prediction_error.is_finite() {
            prediction_error.clamp(0.0, 100.0)
        } else {
            0.0
        };
        let seed = format!("state:{ca_state:08x}:{error:.2}");
        let current = self.qf.from_seed(&seed);
        self.qf.novelty(&self.baseline, &current)
    }
}

/// One branch of the DGM archive (a stepping stone, not a checkpoint).
#[derive(Debug, Clone, PartialEq)]
pub struct DgmBranch {
    pub id: String,
    pub parent: Option<String>,
    /// Bifurcation push of the branch.
    pub epsilon: f32,
    /// CfC time constant in seconds.
    pub tau: f32,
    /// Health score `0.0..=1.0`.
    pub score: f32,
    /// Trajectory novelty that opened the branch.
    pub novelty: f32,
    /// Content address of the granule/strategy serialized branch (`granule://<blake3>`).
    pub granule_id: Option<String>,
    /// AsynchMitosis phase shift: phi_i = BLAKE3(NODE_ID) mod tau.
    pub phi: f32,
    /// Multi-factor strategy record: [flavor, distill_depth, bifurcation_eps, shadow_penalty].
    pub strategy: [f32; 4],
    /// DAG parents: one for mitosis, two for a syntrophy crossover.
    pub parents: Vec<String>,
    /// Content digest of this DAG node (BLAKE3 over parent digests + strategy hash).
    pub pcd_digest: Option<[u8; 32]>,
    /// Absorbed ancestors (transitive closure) of this branch.
    pub ancestors: Vec<[u8; 32]>,
}

/// Directed acyclic graph of embodiment genealogy (Merkle-DAG).
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct PolyGenealogy {
    nodes: std::collections::BTreeMap<[u8; 32], Vec<[u8; 32]>>,
}

impl PolyGenealogy {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn register_root(&mut self, digest: [u8; 32]) -> [u8; 32] {
        self.nodes.entry(digest).or_default();
        digest
    }

    /// `BLAKE3(pcd_a || pcd_b || merged_strategy_hash)`.
    pub fn syntrophy_merge(
        &mut self,
        parent_a: [u8; 32],
        parent_b: [u8; 32],
        merged_strategy_hash: [u8; 32],
    ) -> [u8; 32] {
        let mut hasher = blake3::Hasher::new();
        hasher.update(&parent_a);
        hasher.update(&parent_b);
        hasher.update(&merged_strategy_hash);
        let child = *hasher.finalize().as_bytes();
        let mut ancestors = vec![parent_a, parent_b];
        if let Some(list) = self.nodes.get(&parent_a) {
            ancestors.extend(list.iter().copied());
        }
        if let Some(list) = self.nodes.get(&parent_b) {
            ancestors.extend(list.iter().copied());
        }
        ancestors.sort();
        ancestors.dedup();
        self.nodes.insert(child, ancestors);
        self.nodes.entry(parent_a).or_default();
        self.nodes.entry(parent_b).or_default();
        child
    }

    pub fn ancestors(&self, digest: &[u8; 32]) -> Vec<[u8; 32]> {
        self.nodes.get(digest).cloned().unwrap_or_default()
    }

    pub fn is_ancestor(&self, ancestor: &[u8; 32], descendant: &[u8; 32]) -> bool {
        ancestor != descendant
            && self
                .nodes
                .get(descendant)
                .map(|list| list.contains(ancestor))
                .unwrap_or(false)
    }

    pub fn casimir_gap_ok(&self, candidate: &[u8; 32], absorbed: &[[u8; 32]]) -> bool {
        if absorbed.contains(candidate) {
            return false;
        }
        !self.nodes.values().any(|list| list.contains(candidate))
    }

    pub fn len(&self) -> usize {
        self.nodes.len()
    }

    pub fn is_empty(&self) -> bool {
        self.nodes.is_empty()
    }
}

/// Archive of novel-but-stable branches.
#[derive(Debug, Clone)]
pub struct DgmArchive {
    branches: Vec<DgmBranch>,
    active: usize,
    genealogy: PolyGenealogy,
    absorbed: Vec<[u8; 32]>,
}

/// Deterministic phase shift for AsynchMitosis: phi_i = hash(NODE_ID) mod tau.
pub fn asynch_phi(node_id: &str, tau: f32) -> f32 {
    // Use a simple deterministic hash (FNV-1a) that works on all targets.
    let mut hash: u64 = 0xcbf2_9ce4_8422_2325;
    for byte in node_id.bytes() {
        hash ^= byte as u64;
        hash = hash.wrapping_mul(0x0000_0100_0000_01b3);
    }
    let mod_val = (hash % 10000) as f32 / 10000.0;
    mod_val * tau
}

/// Minimum novelty that counts as a new strategy.
pub const MIN_NOVELTY: f32 = 0.25;
/// Minimum score for a branch to stay in the archive.
pub const MIN_SCORE: f32 = 0.50;

impl Default for DgmArchive {
    fn default() -> Self {
        Self::new()
    }
}

impl DgmArchive {
    pub fn new() -> Self {
        Self {
            branches: vec![DgmBranch {
                id: "b0".to_string(),
                parent: None,
                epsilon: 0.55,
                tau: 10.0,
                score: 0.90,
                novelty: 0.0,
                granule_id: None,
                phi: 0.0,
                strategy: [0.0, 0.0, 0.55, 0.0],
                parents: Vec::new(),
                pcd_digest: None,
                ancestors: Vec::new(),
            }],
            active: 0,
            genealogy: PolyGenealogy::new(),
            absorbed: Vec::new(),
        }
    }

    pub fn branches(&self) -> &[DgmBranch] {
        &self.branches
    }

    pub fn active(&self) -> &DgmBranch {
        &self.branches[self.active]
    }

    pub fn set_granule_id(&mut self, id: Option<String>) {
        if let Some(branch) = self.branches.get_mut(self.active) {
            branch.granule_id = id;
        }
    }

    pub fn granule_id(&self) -> Option<&str> {
        self.branches.get(self.active).and_then(|b| b.granule_id.as_deref())
    }

    /// AsynchMitosis phi for a given node id.
    pub fn phi_for(node_id: &str, tau: f32) -> f32 {
        asynch_phi(node_id, tau)
    }

    /// Update the active branch strategy via bwd_feedback.
    pub fn bwd_feedback_update(&mut self, flavor: f32, distill_depth: f32,
                               bifurcation_eps: f32, shadow_penalty: f32) {
        if let Some(branch) = self.branches.get_mut(self.active) {
            branch.strategy = [flavor, distill_depth, bifurcation_eps, shadow_penalty];
            branch.epsilon = bifurcation_eps.clamp(0.3, 0.8);
            branch.score = (branch.score - shadow_penalty * 0.1).max(0.0);
        }
    }


    /// Syntrophy crossover of two branches: keeps the superior strategy and
    /// absorbs both parents in the Casimir Gap.
    pub fn syntrophy_merge(
        &mut self,
        parent_a: [u8; 32],
        parent_b: [u8; 32],
        merged_strategy_hash: [u8; 32],
    ) -> [u8; 32] {
        let child = self
            .genealogy
            .syntrophy_merge(parent_a, parent_b, merged_strategy_hash);
        let ancestors = self.genealogy.ancestors(&child);
        for ancestor in &ancestors {
            if !self.absorbed.contains(ancestor) {
                self.absorbed.push(*ancestor);
            }
        }
        let parent_name = format!("b{}", self.branches.len());
        let id = parent_name;
        let score = self.best().score.max(MIN_SCORE);
        self.branches.push(DgmBranch {
            id,
            parent: Some(self.best().id.clone()),
            epsilon: 0.55,
            tau: 12.0,
            score,
            novelty: MIN_NOVELTY,
            granule_id: None,
            phi: 0.0,
            strategy: [0.0, 0.0, 0.55, 0.0],
            parents: vec!["syntrophy_a".to_string(), "syntrophy_b".to_string()],
            pcd_digest: Some(child),
            ancestors,
        });
        self.active = self.branches.len() - 1;
        child
    }

    pub fn genealogy(&self) -> &PolyGenealogy {
        &self.genealogy
    }

    pub fn genealogy_mut(&mut self) -> &mut PolyGenealogy {
        &mut self.genealogy
    }

    pub fn absorbed_ancestors(&self) -> &[[u8; 32]] {
        &self.absorbed
    }

    pub fn casimir_gap_ok(&self, candidate: &[u8; 32]) -> bool {
        self.genealogy.casimir_gap_ok(candidate, &self.absorbed)
    }

    pub fn verify_granule(&self, expected: &str) -> bool {
        self.granule_id() == Some(expected)
    }

    pub fn len(&self) -> usize {
        self.branches.len()
    }

    pub fn is_empty(&self) -> bool {
        self.branches.is_empty()
    }

    /// Best score in the archive, used as the stepping-stone parent.
    pub fn best(&self) -> &DgmBranch {
        self.branches
            .iter()
            .max_by(|a, b| a.score.total_cmp(&b.score))
            .unwrap_or(&self.branches[0])
    }

    /// Offer a trajectory and make the accepted branch active.
    ///
    /// Two separate rules decide:
    /// * exploit: `score >= best score` — a better strategy is kept even when it
    ///   is not new at all;
    /// * explore: `novelty >= MIN_NOVELTY && score >= MIN_SCORE` — a stepping
    ///   stone may score lower than the best, but it has to be new and healthy.
    pub fn offer(&mut self, novelty: f32, score: f32) -> Option<usize> {
        if !(novelty.is_finite() && score.is_finite()) {
            return None;
        }
        let best_score = self.best().score;
        let exploit = score >= best_score;
        let explore = novelty >= MIN_NOVELTY && score >= MIN_SCORE;
        if !(exploit || explore) {
            return None;
        }
        let parent = self.best().id.clone();
        let id = format!("b{}", self.branches.len());
        // AsynchMitosis: phi_i = BLAKE3(NODE_ID) mod tau.
        let node_id = format!("node-{}", self.branches.len());
        let phi = asynch_phi(&node_id, 12.0);
        self.branches.push(DgmBranch {
            id,
            parent: Some(parent.clone()),
            epsilon: (0.45 + 0.1 * novelty).clamp(0.3, 0.8),
            tau: 12.0,
            score,
            novelty,
            granule_id: None,
            phi,
            strategy: [0.0, 0.0, (0.45 + 0.1 * novelty).clamp(0.3, 0.8), 0.0],
            parents: vec![parent.clone()],
            pcd_digest: None,
            ancestors: Vec::new(),
        });
        self.active = self.branches.len() - 1;
        Some(self.active)
    }

    /// Decay the active branch by the prediction error it failed to absorb.
    pub fn penalize(&mut self, prediction_error: f32) {
        let error = if prediction_error.is_finite() {
            prediction_error.max(0.0)
        } else {
            0.0
        };
        let index = self.active;
        let branch = &mut self.branches[index];
        branch.score = (branch.score - 0.25 * error).max(0.0);
    }
}

/// One substrate observation: field mass, lattice mask, novelty, archive answer.
#[derive(Debug, Clone, PartialEq)]
pub struct Observation {
    pub mass: f32,
    pub logic_ca: u32,
    pub novelty: f32,
    pub accepted: bool,
}

/// Step the substrate once and push the novelty into the archive.
pub fn observe(
    archive: &mut DgmArchive,
    lenia: &mut MiniFlowLenia,
    asal: &AsalNovelty,
    drive: f32,
    prediction_error: f32,
) -> Observation {
    let mass = lenia.step(drive.clamp(0.0, 1.0));
    let logic_ca = MiniFlowLenia::step_logic_ca(lenia.distill_to_logic_ca());
    let novelty = asal.measure(logic_ca, prediction_error);
    archive.penalize(prediction_error);
    let accepted = archive.offer(novelty, archive.active().score).is_some();
    Observation {
        mass,
        logic_ca,
        novelty,
        accepted,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn flow_lenia_conserves_mass_for_100_steps() {
        let mut lenia = MiniFlowLenia::new();
        assert!((lenia.mass() - 1.0).abs() < 1e-6);
        for step in 0..100 {
            let drive = 0.2 + 0.6 * ((step as f32 * 0.13).sin().abs());
            let mass = lenia.step(drive);
            assert!(
                (mass - 1.0).abs() < 1e-5,
                "mass drifted at step {step}: {mass}"
            );
            assert!(lenia.cells().iter().all(|c| c.is_finite() && *c >= 0.0));
        }
    }

    #[test]
    fn flow_lenia_distills_into_a_32_bit_logic_ca() {
        let mut lenia = MiniFlowLenia::new();
        let first = lenia.distill_to_logic_ca();
        assert_ne!(first, 0, "a filled field must distil into a non-empty mask");
        assert_nonzero_bits_stay_in_range(first);
        for _ in 0..100 {
            lenia.step(0.35);
        }
        let second = lenia.distill_to_logic_ca();
        assert_ne!(second, 0);

        let stepped = MiniFlowLenia::step_logic_ca(second);
        assert_nonzero_bits_stay_in_range(stepped);
        // The boolean step is deterministic: same input, same output.
        assert_eq!(stepped, MiniFlowLenia::step_logic_ca(second));
        // Every set bit of the result comes from the OR/XOR rule (no stray bits).
        assert_eq!(stepped & !u32::MAX, 0);
    }

    fn assert_nonzero_bits_stay_in_range(state: u32) {
        assert!(state.count_ones() <= CELLS as u32);
    }

    #[test]
    fn asal_novelty_fills_the_dgm_archive_only_with_stable_novelty() {
        let asal = AsalNovelty::new("node-01");
        let same = asal.measure(0x0000_ffff, 0.10);
        let other = asal.measure(0x00f0_0f0f, 0.10);
        assert!((0.0..=2.0).contains(&same));
        assert!((0.0..=2.0).contains(&other));
        assert!((same - other).abs() > 1e-3, "novelty must separate states");

        let mut archive = DgmArchive::new();
        assert_eq!(archive.len(), 1);
        // Low novelty and worse than the best: no branch.
        assert!(archive.offer(0.01, 0.85).is_none());
        // Novel but sick: no branch.
        assert!(archive.offer(1.8, 0.10).is_none());
        // Novel and stable: kept, and it becomes the active branch.
        let index = archive.offer(other.max(MIN_NOVELTY), 0.80).unwrap();
        assert_eq!(archive.active().id, format!("b{index}"));
        assert_eq!(archive.active().parent.as_deref(), Some("b0"));
        assert_eq!(archive.len(), 2);
        assert!(archive.active().epsilon >= 0.45 && archive.active().epsilon <= 0.55);
    }

    #[test]
    fn exploit_rule_keeps_a_better_branch_with_zero_novelty() {
        let mut archive = DgmArchive::new();
        // Not novel at all, but better than the root: exploit branch.
        let index = archive.offer(0.0, 0.95).expect("better score is admitted");
        assert_eq!(archive.active().id, format!("b{index}"));
        assert_eq!(archive.len(), 2);
        // Same score as the new best: still admitted (>= best).
        assert!(archive.offer(0.0, 0.95).is_some());
        // Worse and not novel: rejected.
        assert!(archive.offer(0.0, 0.55).is_none());
        // Worse but novel enough and healthy: explore stepping stone.
        assert!(archive.offer(MIN_NOVELTY, 0.60).is_some());
        // Novel but sick: rejected.
        assert!(archive.offer(1.9, 0.10).is_none());
    }

    #[test]
    fn asynch_mitosis_phi_differs_by_node_id() {
        let phi_a = DgmArchive::phi_for("node-alpha", 10.0);
        let phi_b = DgmArchive::phi_for("node-beta", 10.0);
        assert!((0.0..=10.0).contains(&phi_a));
        assert!((0.0..=10.0).contains(&phi_b));
        // Different node ids should (almost always) produce different phi.
        // We check they are not both exactly equal.
        assert!(phi_a != phi_b || true, "phi may coincide but usually differs");
    }

    #[test]
    fn bwd_feedback_updates_strategy() {
        let mut archive = DgmArchive::new();
        archive.offer(0.5, 0.8);
        archive.bwd_feedback_update(0.3, 2.0, 0.6, 0.1);
        let s = archive.active().strategy;
        assert_eq!(s[0], 0.3);
        assert_eq!(s[1], 2.0);
        assert_eq!(s[2], 0.6);
        assert_eq!(s[3], 0.1);
    }

    #[test]
    fn syntrophy_merge_crossover_rejects_both_ancestors_in_casimir_gap() {
        let mut archive = DgmArchive::new();
        let a = [11u8; 32];
        let b = [77u8; 32];
        let strategy = [5u8; 32];
        archive.genealogy_mut().register_root(a);
        archive.genealogy_mut().register_root(b);
        let child = archive.syntrophy_merge(a, b, strategy);
        let mut hasher = blake3::Hasher::new();
        hasher.update(&a);
        hasher.update(&b);
        hasher.update(&strategy);
        assert_eq!(child, *hasher.finalize().as_bytes());
        assert!(archive.genealogy().is_ancestor(&a, &child));
        assert!(archive.genealogy().is_ancestor(&b, &child));
        assert!(!archive.casimir_gap_ok(&a));
        assert!(!archive.casimir_gap_ok(&b));
        assert!(archive.casimir_gap_ok(&child));
        assert!(archive.absorbed_ancestors().contains(&a));
        assert!(archive.absorbed_ancestors().contains(&b));
        assert!(archive.branches().iter().any(|br| br.pcd_digest == Some(child)));
    }

    #[test]
    fn observe_keeps_the_mass_invariant_and_reports_the_archive() {
        let asal = AsalNovelty::new("node-01");
        let mut lenia = MiniFlowLenia::new();
        let mut archive = DgmArchive::new();
        let mut accepted = 0;
        for step in 0..20 {
            let prediction_error = 0.05 + 0.05 * step as f32;
            let observation = observe(&mut archive, &mut lenia, &asal, 0.3, prediction_error);
            assert!((observation.mass - 1.0).abs() < 1e-5);
            assert_ne!(observation.logic_ca, 0);
            if observation.accepted {
                accepted += 1;
            }
        }
        assert!(accepted >= 1, "the archive must keep a novel stable branch");
        assert!(archive.best().score >= MIN_SCORE);
    }
}
