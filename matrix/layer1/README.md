# Layer 1 — Rust workspace

Zero-GPU, WASM-first transport and capability layer for the matrix bus.
Nothing here is built locally (disk rule); CI does every build and test.

| crate | what it does |
|---|---|
| `epoch_crypto` | `(node_id, gen, pcd_digest)` on blake3, HKDF key isolation per epoch, `biscuit-auth` slot tokens with TTL/attenuation, bitstring revocation of `gen+1`, `umbral-pre` threshold re-encryption |
| `stream_transport` | `state-bundle` coding over GF(2^8) with `rlnc-simdx` (Encoder/Decoder/Recoder) and P2P delivery over `iroh` 1.7 |
| `cfc_granule` | CfC controller (`exp(-dt/tau)`) compiled to `wasm32-wasip1`; `wasmtime` host runner compiles `.wasm`/`.wat` to `.cwasm` and saves/loads linear memory (migration without CRIU) |
| `bridge_cli` | JSON bridge `layer1-bridge --op rlnc|biscuit|umbral|cfc|all` for `matrix/orchestrator.py` |

## Checks (CI only)

`.github/workflows/layer1-ci.yml` runs `cargo check --workspace`,
`cargo test --workspace` (RLNC 30% loss, Umbral blind proxy, Biscuit
attenuation + revocation, wasmtime cwasm + memory migration, iroh loopback),
then builds and uploads the release granule `.wasm`.

## Bridge use

```sh
matrix/layer1/target/release/layer1-bridge --op cfc --rtt 900 --loss 5 --rpc-ok 0 --nat 0.4 --quality 1
{"code":1,"decision":"SWITCH_RPC","input":[900.0,5.0,0.0,0.4,1.0],"ok":true}
```

`orchestrator.py` calls the binary only when it exists (`LAYER1_BRIDGE` or the
release path) and silently skips it otherwise.
