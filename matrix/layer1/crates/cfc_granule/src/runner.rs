//! Host runner for the granule: compile `.wasm`/`.wat` to `.cwasm`, run it,
//! and save/restore linear memory so a live granule can move without CRIU.
//!
//! Wasmtime 50 reports its own error type, so every wasmtime call is mapped into
//! `anyhow` with a readable label.

use anyhow::{anyhow, Context, Result};
use wasmtime::{Engine, Instance, Memory, Module, Store, TypedFunc};

use crate::{Decision, DECISION_OFFSET, INPUT_FLOATS, INPUT_OFFSET, STATE_OFFSET};

pub const GRANULE_EXPORT: &str = "layer1_granule_decide";
pub const GRANULE_TICK_EXPORT: &str = "layer1_granule_tick";

/// Content address of a compiled granule / wasm payload (Unison-style).
pub fn granule_id(bytes: &[u8]) -> String {
    format!("granule://{}", hex::encode(blake3::hash(bytes).as_bytes()))
}

/// Verify that a payload matches an expected content address.
pub fn verify_granule_id(bytes: &[u8], expected: &str) -> bool {
    granule_id(bytes) == expected
}

/// Compiler plane engine: fast codegen, no GPU, no threads required.
pub fn engine() -> Result<Engine> {
    let mut config = wasmtime::Config::new();
    config.cranelift_opt_level(wasmtime::OptLevel::Speed);
    config.wasm_simd(true);
    Engine::new(&config).map_err(|err| anyhow!("wasmtime engine: {err}"))
}

/// Compiler plane: `.wasm` or `.wat` -> compact serialized `.cwasm`.
pub fn compile_to_cwasm(engine: &Engine, wasm_or_wat: &[u8]) -> Result<Vec<u8>> {
    // Wasmtime 50 returns the serialized module directly.
    engine
        .precompile_module(wasm_or_wat)
        .map_err(|err| anyhow!("precompile module: {err}"))
}

/// Data plane: load a `.cwasm` produced by the same wasmtime version.
pub fn load_cwasm(engine: &Engine, cwasm: &[u8]) -> Result<Module> {
    // SAFETY: the caller passes bytes from `compile_to_cwasm` of this build.
    unsafe { Module::deserialize(engine, cwasm) }
        .map_err(|err| anyhow!("deserialize cwasm: {err}"))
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
        let instance =
            Instance::new(&mut store, module, &[]).map_err(|err| anyhow!("instantiate: {err}"))?;
        let memory = instance
            .get_memory(&mut store, "memory")
            .context("granule must export memory")?;
        let decide = instance
            .get_typed_func::<(), i32>(&mut store, GRANULE_EXPORT)
            .map_err(|err| {
                anyhow!("granule must export {GRANULE_EXPORT} as () -> i32: {err}")
            })?;
        Ok(Self {
            store,
            memory,
            instance,
            decide,
        })
    }

    pub fn from_wasm(engine: &Engine, wasm_or_wat: &[u8]) -> Result<Self> {
        let module = Module::new(engine, wasm_or_wat).map_err(|err| anyhow!("compile wasm: {err}"))?;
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
            .map_err(|err| anyhow!("write inputs: {err}"))?;
        self.memory
            .write(&mut self.store, STATE_OFFSET + 4, &dt_s.to_le_bytes())
            .map_err(|err| anyhow!("write dt: {err}"))?;
        let raw = self
            .decide
            .call(&mut self.store, ())
            .map_err(|err| anyhow!("call {GRANULE_EXPORT}: {err}"))?;
        let mut out = [0u8; 4];
        self.memory
            .read(&self.store, DECISION_OFFSET, &mut out)
            .map_err(|err| anyhow!("read decision: {err}"))?;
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
            .map_err(|err| anyhow!("granule must export {GRANULE_TICK_EXPORT}: {err}"))?;
        self.memory
            .write(&mut self.store, STATE_OFFSET + 4, &dt_s.to_le_bytes())
            .map_err(|err| anyhow!("write dt: {err}"))?;
        tick.call(&mut self.store, ())
            .map_err(|err| anyhow!("call {GRANULE_TICK_EXPORT}: {err}"))
    }

    /// Write raw bytes into the guest's linear memory at `offset`.
    pub fn write_bytes(&mut self, offset: usize, bytes: &[u8]) -> Result<()> {
        self.memory
            .write(&mut self.store, offset, bytes)
            .map_err(|err| anyhow!("write {offset}: {err}"))
    }

    /// Read raw bytes from the guest's linear memory at `offset`.
    pub fn read_bytes(&self, offset: usize, len: usize) -> Result<Vec<u8>> {
        let mut buf = vec![0u8; len];
        self.memory
            .read(&self.store, offset, &mut buf)
            .map_err(|err| anyhow!("read {offset}: {err}"))?;
        Ok(buf)
    }

    /// Snapshot linear memory (the whole granule state).
    pub fn save_state(&self) -> Result<Vec<u8>> {
        let size = self.memory.data_size(&self.store);
        let mut buf = vec![0u8; size];
        self.memory
            .read(&self.store, 0, &mut buf)
            .map_err(|err| anyhow!("read memory: {err}"))?;
        Ok(buf)
    }

    /// Restore a snapshot into a freshly instantiated granule. The guest may
    /// have grown its linear memory during the run, so the new instance grows
    /// to the snapshot size before the write.
    pub fn restore_state(&mut self, state: &[u8]) -> Result<()> {
        let current = self.memory.data_size(&self.store);
        if state.len() > current {
            let want_pages = (state.len() as u64).div_ceil(65536);
            let have_pages = self.memory.size(&self.store);
            if want_pages > have_pages {
                self.memory
                    .grow(&mut self.store, want_pages - have_pages)
                    .map_err(|err| anyhow!("grow memory to {want_pages} pages: {err}"))?;
            }
        }
        self.memory
            .write(&mut self.store, 0, state)
            .map_err(|err| anyhow!("write memory: {err}"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{CELLS_OFFSET, EPOCH_OFFSET, ERROR_OFFSET, MESSAGE_BYTES, MESSAGE_OFFSET};
    use std::io::Write as _;

    /// Minimal granule that obeys the decide ABI: decision 3, counter at 64.
    const GRANULE_WAT: &str = r#"
(module
  (memory (export "memory") 1)
  (func (export "layer1_granule_decide") (result i32)
    (i32.store (i32.const 80) (i32.const 3))
    (i32.store (i32.const 64)
      (i32.add (i32.load (i32.const 64)) (i32.const 1)))
    (i32.const 3)))
"#;

    fn all_zero(bytes: &[u8]) -> bool {
        bytes.iter().all(|byte| *byte == 0)
    }

    /// Load the real `cfc_granule.wasm` built by CI. There is no WAT fallback:
    /// a missing or tiny stub module fails the test.
    fn real_granule_wasm() -> (String, Vec<u8>) {
        let raw = std::env::var("CFC_GRANULE_WASM").expect(
            "CFC_GRANULE_WASM must point at the real cfc_granule.wasm \
             (cargo build -p cfc_granule --target wasm32-unknown-unknown --release)",
        );
        // A relative path may be written against the workspace root, while
        // cargo runs tests from the crate directory.
        let from_crate = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../..")
            .join(&raw);
        let candidate = if std::path::Path::new(&raw).is_file() {
            std::path::PathBuf::from(&raw)
        } else {
            from_crate
        };
        let path = candidate.display().to_string();
        let bytes = std::fs::read(&candidate).unwrap_or_else(|err| panic!("read {path}: {err}"));
        assert_eq!(&bytes[..4], b"\0asm", "not a wasm binary: {path}");
        assert!(
            bytes.len() > 1024,
            "wasm is too small for the real granule ({path}: {} bytes)",
            bytes.len()
        );
        (path, bytes)
    }

    #[test]
    fn granule_content_address_rejects_mismatched_hash() {
        let payload = b"granule payload bytes";
        let id = granule_id(payload);
        assert!(verify_granule_id(payload, &id));
        let tampered = b"tampered granule payload";
        assert!(!verify_granule_id(tampered, &id));
        assert!(id.starts_with("granule://"));
    }

    /// Fill the ABI inputs, prediction error and epoch word.
    fn seed_abi(session: &mut GranuleSession) -> Result<()> {
        let mut inputs = Vec::with_capacity(INPUT_FLOATS * 4);
        for value in [120.0f32, 1.0, 1.0, 0.9, 1.0] {
            inputs.extend_from_slice(&value.to_le_bytes());
        }
        session.write_bytes(INPUT_OFFSET, &inputs)?;
        session.write_bytes(ERROR_OFFSET, &0.2f32.to_le_bytes())?;
        session.write_bytes(EPOCH_OFFSET, &0x00ab_cdefu32.to_le_bytes())?;
        Ok(())
    }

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

    /// Real `cfc_granule.wasm` -> `.cwasm` -> six ticks of the WASM export
    /// `layer1_granule_tick`. Five ticks, snapshot, new instance, restore, one
    /// more tick must match a continuous six-tick run byte for byte.
    #[test]
    fn real_cwasm_migration_after_five_ticks_continues_identically() {
        let (path, wasm) = real_granule_wasm();
        let engine = engine().unwrap();
        let cwasm = compile_to_cwasm(&engine, &wasm).unwrap();
        assert!(!cwasm.starts_with(b"\0asm"), "cwasm must be precompiled code");
        let module = load_cwasm(&engine, &cwasm).unwrap();
        println!(
            "real granule: {path} ({} wasm bytes -> {} cwasm bytes)",
            wasm.len(),
            cwasm.len()
        );

        // Reference: six ticks of the WASM export in one instance.
        let mut reference = GranuleSession::instantiate(&engine, &module).unwrap();
        seed_abi(&mut reference).unwrap();
        let mut sixth = 0;
        for _ in 0..6 {
            sixth = reference.tick(1.0).unwrap();
        }
        let expected = reference.save_state().unwrap();

        // The WASM function really ran the substrate: cells at 96 changed,
        // the 128-byte chiral message at 224 is not empty.
        let cells = reference
            .read_bytes(CELLS_OFFSET, crate::CELLS * 4)
            .unwrap();
        let message = reference.read_bytes(MESSAGE_OFFSET, MESSAGE_BYTES).unwrap();
        assert!(!all_zero(&cells), "flow-Lenia cells at offset 96 are empty");
        assert!(!all_zero(&message), "chiral message at offset 224 is empty");
        assert_eq!(
            reference.read_bytes(DECISION_OFFSET, 4).unwrap(),
            sixth.to_le_bytes(),
            "WASM decision must be in memory at offset 80"
        );

        // Migrating instance: five ticks, snapshot, destroy, rebuild, restore.
        let mut source = GranuleSession::instantiate(&engine, &module).unwrap();
        seed_abi(&mut source).unwrap();
        for _ in 0..5 {
            assert_eq!(source.tick(1.0).unwrap(), 0, "healthy feed stays SILENCE");
        }
        let snapshot = source.save_state().unwrap();
        assert_eq!(snapshot.len(), expected.len(), "linear memory size changed");
        drop(source);

        let mut restored = GranuleSession::instantiate(&engine, &module).unwrap();
        restored.restore_state(&snapshot).unwrap();
        let sixth_after_restore = restored.tick(1.0).unwrap();
        let after = restored.save_state().unwrap();

        assert_eq!(sixth_after_restore, sixth);
        assert_eq!(
            after, expected,
            "restored .cwasm memory must continue the same state byte for byte"
        );
        // Read back the two ABI windows from the migrated instance too.
        assert_eq!(
            restored.read_bytes(CELLS_OFFSET, crate::CELLS * 4).unwrap(),
            cells
        );
        assert_eq!(
            restored.read_bytes(MESSAGE_OFFSET, MESSAGE_BYTES).unwrap(),
            message
        );
        let mut out = std::io::stdout();
        let _ = writeln!(
            out,
            "migration ok: wasm={} bytes, cwasm={} bytes, memory={} bytes, ticks=5+1, decision={sixth}",
            wasm.len(),
            cwasm.len(),
            after.len()
        );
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
