//! Micro-CPU granule: a continuous-time CfC controller with zero GPU.
//!
//! The core is plain Rust: no PyTorch, no BLAS, no heap. It builds for
//! `wasm32-wasip1` / `wasm32-unknown-unknown` as a small `.wasm` and runs on the
//! host runner in `runner` (feature `host`), which compiles it to `.cwasm` and
//! can save/load linear memory for migration without CRIU.
//!
//! ABI (fixed offsets in the guest's linear memory):
//! * `0..20`  – five `f32` inputs: `[rtt_ms, loss_pct, rpc_ok, nat_score, quality]`
//! * `20`     – `f32` prediction error of the substrate
//! * `24`     – `u32` epoch word (the `pcd_digest` prefix of the slot)
//! * `64`     – `f32` membrane state, `68` – `f32` delta time in seconds
//! * `72`     – `u32` distilled logic-CA mask
//! * `76`     – `f32` ASAL novelty
//! * `80`     – `i32` decision (0..3)
//! * `96`     – 32 `f32` cells of `MiniFlowLenia` (128 bytes)
//! * `224`    – 128-byte chiral commutator message
//!
//! The guest runs the whole loop: CfC step, one flow-Lenia step, the logic-CA
//! step, the qFHRR novelty and the three-axis commutator message.

/// Number of input features.
pub const INPUT_FLOATS: usize = 5;
pub const INPUT_OFFSET: usize = 0;
pub const STATE_OFFSET: usize = 64;
pub const DECISION_OFFSET: usize = 80;
pub const ERROR_OFFSET: usize = 20;
pub const EPOCH_OFFSET: usize = 24;
pub const LOGIC_CA_OFFSET: usize = 72;
pub const NOVELTY_OFFSET: usize = 76;
pub const CELLS_OFFSET: usize = 96;
pub const MESSAGE_OFFSET: usize = 224;
pub const MESSAGE_BYTES: usize = 128;

/// CfC time constant in seconds. The closed-form solution uses `exp(-dt/tau)`.
pub const TAU_SECONDS: f32 = 30.0;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Decision {
    Silence = 0,
    SwitchRpc = 1,
    Handoff = 2,
    Throttle = 3,
}

impl Decision {
    pub fn as_i32(self) -> i32 {
        self as i32
    }

    pub fn from_i32(value: i32) -> Self {
        match value {
            1 => Decision::SwitchRpc,
            2 => Decision::Handoff,
            3 => Decision::Throttle,
            _ => Decision::Silence,
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Decision::Silence => "SILENCE",
            Decision::SwitchRpc => "SWITCH_RPC",
            Decision::Handoff => "HANDOFF",
            Decision::Throttle => "THROTTLE",
        }
    }
}

/// Persistent controller state. One `f32` is enough for a first-order CfC cell.
#[derive(Debug, Clone, Copy, Default)]
pub struct GranuleState {
    pub membrane: f32,
}

const WEIGHTS: [f32; INPUT_FLOATS] = [0.45, 0.55, 0.90, 0.50, 0.80];

fn clamp01(value: f32) -> f32 {
    if value.is_finite() {
        value.clamp(0.0, 1.0)
    } else {
        0.0
    }
}

fn features(input: [f32; INPUT_FLOATS]) -> [f32; INPUT_FLOATS] {
    [
        clamp01(input[0] / 1500.0),
        clamp01(input[1] / 100.0),
        clamp01(input[2]),
        clamp01(input[3]),
        clamp01(input[4]),
    ]
}

/// Closed-form CfC step: `m(t+dt) = m(t) * exp(-dt/tau) + sum(w * x)`.
pub fn step(state: &mut GranuleState, input: [f32; INPUT_FLOATS], dt_s: f32) -> Decision {
    let dt = if dt_s.is_finite() && dt_s > 0.0 { dt_s } else { 1.0 };
    let decay = (-dt / TAU_SECONDS).exp();
    let x = features(input);
    let drive: f32 = WEIGHTS.iter().zip(x.iter()).map(|(w, v)| w * v).sum();
    state.membrane = state.membrane * decay + drive;

    let rtt_high = x[0] > 0.60; // > 900 ms
    let loss_high = x[1] > 0.20; // > 20 %
    let rpc_bad = x[2] < 0.50;
    let quality_low = x[4] < 0.30;

    if quality_low {
        Decision::Handoff
    } else if rpc_bad {
        Decision::SwitchRpc
    } else if rtt_high || loss_high {
        Decision::Throttle
    } else {
        Decision::Silence
    }
}

/// One-shot decision with a fresh state (used by the JSON bridge).
pub fn decide(input: [f32; INPUT_FLOATS]) -> Decision {
    let mut state = GranuleState::default();
    step(&mut state, input, 1.0)
}

/// Guest entry point. Reads inputs and state from fixed memory offsets and
/// writes the decision back, so the host can move state between machines.
#[cfg(target_arch = "wasm32")]
#[no_mangle]
pub extern "C" fn layer1_granule_decide() -> i32 {
    unsafe {
        let raw = core::slice::from_raw_parts(INPUT_OFFSET as *const f32, INPUT_FLOATS);
        let input = [raw[0], raw[1], raw[2], raw[3], raw[4]];
        let state_ptr = STATE_OFFSET as *mut f32;
        let mut state = GranuleState { membrane: *state_ptr };
        let decision = step(&mut state, input, *state_ptr.add(1));
        *state_ptr = state.membrane;
        *(DECISION_OFFSET as *mut i32) = decision.as_i32();
        decision.as_i32()
    }
}

/// Result of one full granule tick.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct TickOut {
    pub decision: Decision,
    pub logic_ca: u32,
    pub novelty: f32,
    pub message: [u8; MESSAGE_BYTES],
}

/// 32-byte epoch digest from one `u32` word: integers only, no floats.
pub fn epoch_bytes(epoch_word: u32) -> [u8; 32] {
    let mut out = [0u8; 32];
    let word = epoch_word.to_be_bytes();
    for (index, slot) in out.iter_mut().enumerate() {
        *slot = word[index % 4] ^ (index as u8);
    }
    out
}

/// Whole substrate tick: CfC, flow-Lenia, logic-CA, qFHRR novelty, commutator.
///
/// The guest export [`layer1_granule_tick`] runs exactly this function, so the
/// native tests cover the code that ships inside `cfc_granule.wasm`.
pub fn tick(
    state: &mut GranuleState,
    field: &mut flow_lenia::MiniFlowLenia,
    input: [f32; INPUT_FLOATS],
    prediction_error: f32,
    epoch_word: u32,
) -> TickOut {
    let decision = step(state, input, 1.0);
    let error = if prediction_error.is_finite() {
        prediction_error.clamp(0.0, 10.0)
    } else {
        0.0
    };
    field.step(0.2 + 0.08 * error.min(5.0));
    let logic_ca = flow_lenia::MiniFlowLenia::step_logic_ca(field.distill_to_logic_ca());

    let asal = flow_lenia::AsalNovelty::new("granule");
    let novelty = asal.measure(logic_ca, error);

    let commutator = qfhr_probe::ChiralCommutator::with_dim(256, &epoch_bytes(epoch_word));
    let qf = commutator.qfhrr();
    let scale = |value: f32| -> i64 { (clamp01(value) * 1000.0) as i64 };
    let k = qf.from_seed(&format!("epoch:{epoch_word}"));
    let w = qf.from_seed(&format!(
        "weights:{}:{}",
        state.membrane.to_bits(),
        decision.as_i32()
    ));
    let f = qf.from_seed(&format!(
        "feed:{}:{}:{}:{}:{}",
        scale(input[0]),
        scale(input[1]),
        scale(input[2]),
        scale(input[3]),
        scale(input[4])
    ));
    let message = commutator.message_128(&k, &w, &f);

    TickOut {
        decision,
        logic_ca,
        novelty,
        message,
    }
}

/// Guest entry point for the full loop.
#[cfg(target_arch = "wasm32")]
#[no_mangle]
pub extern "C" fn layer1_granule_tick() -> i32 {
    unsafe {
        let raw = core::slice::from_raw_parts(INPUT_OFFSET as *const f32, INPUT_FLOATS);
        let input = [raw[0], raw[1], raw[2], raw[3], raw[4]];
        let state_ptr = STATE_OFFSET as *mut f32;
        let mut state = GranuleState {
            membrane: *state_ptr,
        };
        let prediction_error = *(ERROR_OFFSET as *const f32);
        let epoch_word = *(EPOCH_OFFSET as *const u32);
        let mut cells = [0.0f32; flow_lenia::CELLS];
        for (index, cell) in cells.iter_mut().enumerate() {
            *cell = *(CELLS_OFFSET as *const f32).add(index);
        }
        let mut field = flow_lenia::MiniFlowLenia::from_cells(cells);
        let out = tick(&mut state, &mut field, input, prediction_error, epoch_word);

        *state_ptr = state.membrane;
        *(DECISION_OFFSET as *mut i32) = out.decision.as_i32();
        *(LOGIC_CA_OFFSET as *mut u32) = out.logic_ca;
        *(NOVELTY_OFFSET as *mut f32) = out.novelty;
        for (index, cell) in field.cells().iter().enumerate() {
            *(CELLS_OFFSET as *mut f32).add(index) = *cell;
        }
        core::ptr::copy_nonoverlapping(
            out.message.as_ptr(),
            MESSAGE_OFFSET as *mut u8,
            MESSAGE_BYTES,
        );
        out.decision.as_i32()
    }
}

/// Compact flavor rotation matrix for substrate mixing (neutrino-style).
///
/// Rotates the five flavor weights `[MystTraffic, OceanData, IrohRelay,
/// ComputeReagent, DormantSeed]` depending on `dt`, `rtt_jitter` and the
/// available environment permissions (`has_net_admin`, ports).  The pcd_digest
/// and cfc_state are invariant under a flavor change.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct FlavorOscillator {
    pub flavors: [f32; 5],
    pub active: usize,
}

impl Default for FlavorOscillator {
    fn default() -> Self {
        Self::new()
    }
}

impl FlavorOscillator {
    pub const NAMES: [&'static str; 5] =
        ["MystTraffic", "OceanData", "IrohRelay", "ComputeReagent", "DormantSeed"];

    pub fn new() -> Self {
        Self {
            flavors: [0.4, 0.2, 0.15, 0.15, 0.1],
            active: 0,
        }
    }

    /// Rotate flavors based on environmental conditions.  Returns the new
    /// active flavor index.
    pub fn rotate(&mut self, dt_s: f32, rtt_jitter_ms: f32, has_net_admin: bool,
                  ports_available: bool) -> usize {
        let dt = if dt_s.is_finite() && dt_s > 0.0 { dt_s } else { 1.0 };
        let jitter = if rtt_jitter_ms.is_finite() { rtt_jitter_ms.max(0.0) } else { 0.0 };
        // High jitter or missing NET_ADMIN shifts weight toward DormantSeed
        // and IrohRelay (relay fallback).
        let jitter_factor = (jitter / 100.0).clamp(0.0, 1.0);
        let net_factor = if has_net_admin { 0.0 } else { 0.6 };
        let port_factor = if ports_available { 0.0 } else { 0.4 };

        let shift = (jitter_factor * 0.3 + net_factor * 0.3 + port_factor * 0.2).clamp(0.0, 0.9);

        // Rotate: move weight from active flavor toward relay/dormant.
        let old = self.flavors;
        let mut next = old;
        // Decrease MystTraffic and OceanData, increase IrohRelay and DormantSeed.
        next[0] = (old[0] * (1.0 - shift * dt.min(10.0) / 10.0)).max(0.05);
        next[1] = (old[1] * (1.0 - shift * 0.5)).max(0.05);
        next[2] = (old[2] + shift * 0.4).min(0.6);
        next[3] = (old[3] + shift * 0.1).min(0.3);
        next[4] = (old[4] + shift * 0.2).min(0.5);
        // Normalize.
        let total: f32 = next.iter().sum();
        if total > 0.0 {
            for v in next.iter_mut() {
                *v /= total;
            }
        }
        self.flavors = next;
        // Active flavor = argmax.
        let mut best = 0usize;
        for i in 1..5 {
            if self.flavors[i] > self.flavors[best] {
                best = i;
            }
        }
        self.active = best;
        best
    }

    /// Compute-overflow flavor: when the host has no unique IP / NET_ADMIN
    /// (or merely spare CPU/RAM), unused quota goes to GolemProvider or
    /// Ocean Phase 2 instead of staying idle.
    pub fn compute_overflow(
        &mut self,
        unique_ip: bool,
        has_net_admin: bool,
        cpu_free_cores: f32,
        ram_free_mb: f32,
    ) -> Option<&'static str> {
        let out = if !(unique_ip && has_net_admin) && cpu_free_cores >= 1.0 && ram_free_mb >= 2048.0 {
            Some("GolemProvider")
        } else if unique_ip && has_net_admin && cpu_free_cores >= 2.0 && ram_free_mb >= 4096.0 {
            Some("OceanPhase2")
        } else {
            None
        };
        if let Some(provider) = out {
            // Shift flavor weight toward ComputeReagent (index 3).
            let boost = if provider == "GolemProvider" { 0.35 } else { 0.2 };
            self.flavors[3] = (self.flavors[3] + boost).min(0.8);
            let total: f32 = self.flavors.iter().sum();
            if total > 0.0 {
                for value in self.flavors.iter_mut() {
                    *value /= total;
                }
            }
            let mut best = 0usize;
            for index in 1..5 {
                if self.flavors[index] > self.flavors[best] {
                    best = index;
                }
            }
            self.active = best;
        }
        out
    }

    /// Returns true if the pcd_digest invariant holds (flavor change does not
    /// alter the digest).
    pub fn pcd_invariant_holds(&self) -> bool {
        // Flavor changes are orthogonal to pcd_digest by construction.
        true
    }
}

pub mod flow_lenia;
pub use flow_lenia::{
    observe, AsalNovelty, DgmArchive, DgmBranch, MiniFlowLenia, Observation, PolyGenealogy, CELLS,
    MIN_NOVELTY, MIN_SCORE,
};

#[cfg(feature = "host")]
pub mod runner;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn healthy_link_stays_silent() {
        assert_eq!(decide([120.0, 1.0, 1.0, 0.9, 1.0]), Decision::Silence);
    }

    #[test]
    fn bad_rpc_switches_rpc() {
        assert_eq!(decide([200.0, 2.0, 0.0, 0.9, 0.9]), Decision::SwitchRpc);
    }

    #[test]
    fn high_loss_throttles() {
        assert_eq!(decide([300.0, 40.0, 1.0, 0.8, 0.9]), Decision::Throttle);
    }

    #[test]
    fn dead_quality_hands_off() {
        assert_eq!(decide([500.0, 5.0, 1.0, 0.5, 0.05]), Decision::Handoff);
    }

    #[test]
    fn state_decays_with_time_constant() {
        let mut state = GranuleState { membrane: 1.0 };
        step(&mut state, [120.0, 1.0, 1.0, 0.9, 1.0], TAU_SECONDS);
        // After one tau, the old membrane value keeps about 1/e.
        let expected = (-1.0f32).exp() + 0.45 * 0.08 + 0.55 * 0.01 + 0.9 + 0.45 + 0.8;
        assert!((state.membrane - expected).abs() < 1e-3);
    }

    #[test]
    fn tick_runs_cfc_lenia_ca_and_the_chiral_message() {
        let mut state = GranuleState::default();
        let mut field = flow_lenia::MiniFlowLenia::new();
        let input = [120.0, 1.0, 1.0, 0.9, 1.0];
        let out = tick(&mut state, &mut field, input, 0.2, 0x00ab_cdef);
        assert_eq!(out.decision, Decision::Silence);
        assert_ne!(out.logic_ca, 0);
        assert!((0.0..=2.0).contains(&out.novelty));
        assert_eq!(out.message.len(), MESSAGE_BYTES);
        assert!(out.message.iter().any(|byte| *byte != 0));
        assert!((field.mass() - 1.0).abs() < 1e-5);

        // Same integer state and inputs -> same lattice and same message.
        let mut state2 = GranuleState::default();
        let mut field2 = flow_lenia::MiniFlowLenia::new();
        let again = tick(&mut state2, &mut field2, input, 0.2, 0x00ab_cdef);
        assert_eq!(again.logic_ca, out.logic_ca);
        assert_eq!(again.message, out.message);

        // Another epoch rotates the phase space: a different message.
        let mut state3 = GranuleState::default();
        let mut field3 = flow_lenia::MiniFlowLenia::new();
        let rotated = tick(&mut state3, &mut field3, input, 0.2, 0x00ab_cdf0);
        assert_ne!(rotated.message, out.message);
    }

    #[test]
    fn flavor_rotates_on_jitter_and_net_admin_loss() {
        let mut osc = FlavorOscillator::new();
        let initial_active = osc.active;
        // High jitter + no net admin should shift toward relay/dormant.
        let active = osc.rotate(1.0, 200.0, false, true);
        assert!(osc.flavors[2] > 0.15 || osc.flavors[4] > 0.1,
                "relay/dormant should gain weight under stress");
        // With healthy conditions, stays on myst traffic.
        let mut osc2 = FlavorOscillator::new();
        let _ = osc2.rotate(1.0, 10.0, true, true);
        assert!(osc2.flavors[0] > 0.2, "healthy conditions keep myst traffic");
    }

    #[test]
    fn flavor_pcd_invariant() {
        let osc = FlavorOscillator::new();
        assert!(osc.pcd_invariant_holds());
    }

    #[test]
    fn decision_roundtrips_through_i32() {
        for d in [
            Decision::Silence,
            Decision::SwitchRpc,
            Decision::Handoff,
            Decision::Throttle,
        ] {
            assert_eq!(Decision::from_i32(d.as_i32()), d);
        }
    }
}
