//! Micro-CPU granule: a continuous-time CfC controller with zero GPU.
//!
//! The core is plain Rust: no PyTorch, no BLAS, no heap. It builds for
//! `wasm32-wasip1` / `wasm32-unknown-unknown` as a small `.wasm` and runs on the
//! host runner in `runner` (feature `host`), which compiles it to `.cwasm` and
//! can save/load linear memory for migration without CRIU.
//!
//! ABI (fixed offsets in the guest's linear memory):
//! * `0..20`  – five `f32` inputs: `[rtt_ms, loss_pct, rpc_ok, nat_score, quality]`
//! * `64`     – `f32` membrane state, `68` – `f32` delta time in seconds
//! * `80`     – `i32` decision (0..3)

/// Number of input features.
pub const INPUT_FLOATS: usize = 5;
pub const INPUT_OFFSET: usize = 0;
pub const STATE_OFFSET: usize = 64;
pub const DECISION_OFFSET: usize = 80;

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

pub mod flow_lenia;
pub use flow_lenia::{
    observe, AsalNovelty, DgmArchive, DgmBranch, MiniFlowLenia, Observation, CELLS, MIN_NOVELTY,
    MIN_SCORE,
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
