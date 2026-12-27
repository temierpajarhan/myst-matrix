//! Host runner for the granule: compile `.wasm`/`.wat` to `.cwasm`, run it,
//! and save/restore linear memory so a live granule can move without CRIU.

use anyhow::{Context, Result};
use wasmtime::{Engine, Instance, Memory, Module, Store, TypedFunc};

use crate::{Decision, DECISION_OFFSET, INPUT_FLOATS, INPUT_OFFSET, STATE_OFFSET};

pub const GRANULE_EXPORT: &str = "layer1_granule_decide";
pub const GRANULE_TICK_EXPORT: &str = "layer1_granule_tick";

/// Compiler plane engine: fast codegen, no GPU, no threads required.
pub fn engine() -> Result<Engine> {
    let mut config = wasmtime::Config::new();
    config.cranelift_opt_level(wasmtime::OptLevel::Speed);
    config.wasm_simd(true);
    Engine::new(&config).context("wasmtime engine")
}

/// Compiler plane: `.wasm` or `.wat` -> compact serialized `.cwasm`.
pub fn compile_to_cwasm(engine: &Engine, wasm_or_wat: &[u8]) -> Result<Vec<u8>> {
    let serialized = engine.precompile_module(wasm_or_wat)?;
    Ok(serialized.serialize().to_vec())
}

/// Data plane: load a `.cwasm` produced by the same wasmtime version.
pub fn load_cwasm(engine: &Engine, cwasm: &[u8]) -> Result<Module> {
    // SAFETY: the caller passes bytes from `compile_to_cwasm` of this build.
    unsafe { Module::deserialize(engine, cwasm) }.context("deserialize cwasm")
}

/// A running granule with its own linear memory.
pub struct GranuleSession {
    store: Store<()>,
    memory: Memory,
    instance: Instance,
    decide: TypedFunc<(), i32>,
}

impl GranuleSession {
    pub fn instantiate(engine: &Engine, module: &Module) -> Result<Self> {
        let mut store = Store::new(engine, ());
        let instance = Instance::new(&mut store, module, &[]).context("instantiate")?;
        let memory = instance
            .get_memory(&mut store, "memory")
            .context("granule must export memory")?;
        let decide = instance
            .get_typed_func::<(), i32>(&mut store, GRANULE_EXPORT)
            .with_context(|| format!("granule must export {GRANULE_EXPORT}"))?;
        Ok(Self {
            store,
            memory,
            instance,
            decide,
        })
    }

    pub fn from_wasm(engine: &Engine, wasm_or_wat: &[u8]) -> Result<Self> {
        let module = Module::new(engine, wasm_or_wat).context("compile wasm")?;
        Self::instantiate(engine, &module)
    }

    /// Write the five inputs and the delta time, call the guest, read back the
    /// decision and the updated membrane state.
    pub fn decide(&mut self, input: [f32; INPUT_FLOATS], dt_s: f32) -> Result<Decision> {
        let mut bytes = [0u8; INPUT_FLOATS * 4];
        for (index, value) in input.iter().enumerate() {
            bytes[index * 4..index * 4 + 4].copy_from_slice(&value.to_le_bytes());
        }
        self.memory
            .write(&mut self.store, INPUT_OFFSET, &bytes)
            .context("write inputs")?;
        let mut dt = [0u8; 4];
        dt.copy_from_slice(&dt_s.to_le_bytes());
        self.memory
            .write(&mut self.store, STATE_OFFSET + 4, &dt)
            .context("write dt")?;
        let raw = self.decide.call(&mut self.store, ())?;
        let mut out = [0u8; 4];
        self.memory
            .read(&self.store, DECISION_OFFSET, &mut out)
            .context("read decision")?;
        // Prefer the guest's memory value; fall back to its return value.
        let stored = i32::from_le_bytes(out);
        Ok(Decision::from_i32(if stored == raw { stored } else { raw }))
    }

    /// Run the full-loop export `layer1_granule_tick` (CfC + flow-Lenia +
    /// logic-CA + qFHRR). Returns the decision the guest wrote to memory.
    pub fn tick(&mut self, dt_s: f32) -> Result<i32> {
        let tick = self
            .instance
            .get_typed_func::<(), i32>(&mut self.store, GRANULE_TICK_EXPORT)
            .with_context(|| format!("granule must export {GRANULE_TICK_EXPORT}"))?;
        let mut dt = [0u8; 4];
        dt.copy_from_slice(&dt_s.to_le_bytes());
        self.memory
            .write(&mut self.store, STATE_OFFSET + 4, &dt)
            .context("write dt")?;
        let raw = tick.call(&mut self.store, ())?;
        Ok(raw)
    }

    /// Snapshot linear memory (the whole granule state).
    pub fn save_state(&self) -> Result<Vec<u8>> {
        let size = self.memory.data_size(&self.store);
        let mut buf = vec![0u8; size];
        self.memory
            .read(&self.store, 0, &mut buf)
            .context("read memory")?;
        Ok(buf)
    }

    /// Restore a snapshot into a freshly instantiated granule.
    pub fn restore_state(&mut self, state: &[u8]) -> Result<()> {
        self.memory
            .write(&mut self.store, 0, state)
            .context("write memory")?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Minimal granule that obeys the ABI: decision 3, counter at offset 64.
    const GRANULE_WAT: &str = r#"
(module
  (memory (export "memory") 1)
  (func (export "layer1_granule_decide") (result i32)
    (i32.store (i32.const 80) (i32.const 3))
    (i32.store (i32.const 64)
      (i32.add (i32.load (i32.const 64)) (i32.const 1)))
    (i32.const 3)))
"#;

    #[test]
    fn compiles_to_cwasm_and_runs() {
        let engine = engine().unwrap();
        let cwasm = compile_to_cwasm(&engine, GRANULE_WAT.as_bytes()).unwrap();
        assert!(!cwasm.is_empty());
        // Serialized modules carry the wasmtime version tag, not raw wat.
        assert!(!cwasm.starts_with(b"(module"));
        let module = load_cwasm(&engine, &cwasm).unwrap();
        let mut session = GranuleSession::instantiate(&engine, &module).unwrap();
        assert_eq!(
            session.decide([120.0, 1.0, 1.0, 0.9, 1.0], 1.0).unwrap(),
            Decision::Throttle
        );
    }

    /// Full-loop stub: obeys the tick ABI offsets (membrane 64, CA 72,
    /// decision 80, counter 96).
    const TICK_WAT: &str = r#"
(module
  (memory (export "memory") 1)
  (func (export "layer1_granule_tick") (result i32)
    (f32.store (i32.const 64) (f32.add (f32.load (i32.const 64)) (f32.const 1)))
    (i32.store (i32.const 96) (i32.add (i32.load (i32.const 96)) (i32.const 1)))
    (i32.store (i32.const 72) (i32.load (i32.const 96)))
    (i32.store (i32.const 80) (i32.const 2))
    (i32.const 2)))
"#;

    #[test]
    fn cwasm_migration_after_five_ticks_continues_identically() {
        let engine = engine().unwrap();
        let cwasm = compile_to_cwasm(&engine, TICK_WAT.as_bytes()).unwrap();
        let module = load_cwasm(&engine, &cwasm).unwrap();

        // Reference: six ticks in one instance.
        let mut reference = GranuleSession::instantiate(&engine, &module).unwrap();
        for _ in 0..6 {
            reference.tick(1.0).unwrap();
        }
        let expected = reference.save_state().unwrap();

        // Migrating instance: five ticks, snapshot, new instance, restore, tick.
        let mut source = GranuleSession::instantiate(&engine, &module).unwrap();
        for _ in 0..5 {
            source.tick(1.0).unwrap();
        }
        let snapshot = source.save_state().unwrap();
        drop(source);

        let mut restored = GranuleSession::instantiate(&engine, &module).unwrap();
        restored.restore_state(&snapshot).unwrap();
        assert_eq!(restored.tick(1.0).unwrap(), 2);
        let after = restored.save_state().unwrap();

        assert_eq!(after, expected, "restored memory must continue the same state");
        let membrane = f32::from_le_bytes(after[64..68].try_into().unwrap());
        let counter = i32::from_le_bytes(after[96..100].try_into().unwrap());
        assert!((membrane - 6.0).abs() < 1e-6);
        assert_eq!(counter, 6);
    }

    #[test]
    fn memory_snapshot_migrates_state_without_criu() {
        let engine = engine().unwrap();
        let module = Module::new(&engine, GRANULE_WAT.as_bytes()).unwrap();
        let mut source = GranuleSession::instantiate(&engine, &module).unwrap();
        source.decide([120.0, 1.0, 1.0, 0.9, 1.0], 1.0).unwrap();
        let snapshot = source.save_state().unwrap();

        let mut target = GranuleSession::instantiate(&engine, &module).unwrap();
        target.restore_state(&snapshot).unwrap();
        target.decide([120.0, 1.0, 1.0, 0.9, 1.0], 1.0).unwrap();

        let after = target.save_state().unwrap();
        let counter = |mem: &[u8]| i32::from_le_bytes(mem[64..68].try_into().unwrap());
        assert_eq!(counter(&after), 2);
    }
}
