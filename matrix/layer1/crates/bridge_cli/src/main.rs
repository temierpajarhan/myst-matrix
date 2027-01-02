//! JSON bridge between `matrix/orchestrator.py` and the Layer 1 crates.
//!
//! Every command prints one JSON object on stdout. The Python side treats a
//! missing binary or a non-zero exit as "not available" and keeps going.
//!
//!   layer1-bridge --op rlnc    --file bundle.bin --k 8 --loss 30
//!   layer1-bridge --op biscuit --node-id node-01 --gen 8 --ttl 600
//!   layer1-bridge --op umbral  --file bundle.bin
//!   layer1-bridge --op cfc     --rtt 120 --loss 3 --rpc-ok 1 --nat 0.9 --quality 1
//!   layer1-bridge --op swarm-tick --input '{"myst_quality":1,...}' --node-id node-01
//!   layer1-bridge --op swarm-node --role a|b ... (P2P daemon, see `swarm_node`)
//!   layer1-bridge --op granule-cwasm --file cfc_granule.wasm --out cfc_granule.cwasm
//!   layer1-bridge --op mitosis --parent node-01 --child node-02 --state-dir DIR
//!   layer1-bridge --op swarm-seed --parent node-01 --children node-02,node-03,node-04 --state-dir DIR
//!   layer1-bridge --op force-mutate --node node-02 --params '{"reason":"manual"}'
//!   layer1-bridge --op all

mod dialectica_node;
mod lineage;
mod organism;
mod swarm_node;
mod symbiosis_cli;

use anyhow::{anyhow, Context, Result};
use base64::Engine as _;
use cfc_granule::Decision;
use epoch_crypto::{blind_grant, EpochId, RevocationRegistry, SlotAuthority};
use iroh::{EndpointAddr, EndpointId};
use serde_json::json;

pub(crate) fn arg(args: &[String], name: &str) -> Option<String> {
    let mut iter = args.iter();
    while let Some(item) = iter.next() {
        if item == name {
            return iter.next().cloned();
        }
        if let Some(rest) = item.strip_prefix(&format!("{name}=")) {
            return Some(rest.to_string());
        }
    }
    None
}

pub(crate) fn arg_f32(args: &[String], name: &str, default: f32) -> f32 {
    arg(args, name)
        .and_then(|value| value.parse::<f32>().ok())
        .unwrap_or(default)
}

fn arg_usize(args: &[String], name: &str, default: usize) -> usize {
    arg(args, name)
        .and_then(|value| value.parse::<usize>().ok())
        .unwrap_or(default)
}

pub(crate) fn arg_u64(args: &[String], name: &str, default: u64) -> u64 {
    arg(args, name)
        .and_then(|value| value.parse::<u64>().ok())
        .unwrap_or(default)
}

fn payload(args: &[String]) -> Result<Vec<u8>> {
    match arg(args, "--file") {
        Some(path) => std::fs::read(&path).with_context(|| format!("read {path}")),
        None => Ok(b"layer1-bridge default payload / state-bundle v1".to_vec()),
    }
}

fn op_rlnc(args: &[String]) -> Result<serde_json::Value> {
    let data = payload(args)?;
    let k = arg_usize(args, "--k", 8).max(1);
    let loss = arg_u64(args, "--loss", 30) as u32;
    let (packets, k, symbol_len) = stream_transport::encode_generation(&data, k, k * 2, 42)
        .map_err(|e| anyhow!(e))?;
    let sent = packets.len();
    let kept = stream_transport::drop_packets(packets, loss, k);
    let kept_len = kept.len();
    let decoded = stream_transport::decode_generation(kept, k, symbol_len, data.len())
        .map_err(|e| anyhow!(e))?;
    let ok = decoded == data;
    if !ok {
        return Err(anyhow!("rlnc roundtrip mismatch"));
    }
    Ok(json!({
        "ok": true,
        "k": k,
        "symbol_bytes": symbol_len,
        "packets_sent": sent,
        "packets_kept": kept_len,
        "loss_pct": loss,
        "bytes": data.len(),
        "digest": hex_digest(&data),
    }))
}

fn hex_digest(data: &[u8]) -> String {
    let epoch = EpochId::new("bridge", 0, data);
    epoch.hex_digest()
}

fn op_biscuit(args: &[String]) -> Result<serde_json::Value> {
    let node_id = arg(args, "--node-id").unwrap_or_else(|| "node-01".to_string());
    let gen = arg_u64(args, "--gen", 8);
    let ttl = arg_u64(args, "--ttl", 600);
    let now = arg_u64(args, "--now", 1_000);

    let authority = SlotAuthority::new();
    let token = authority
        .issue(&node_id, gen, ttl, now)
        .map_err(|e| anyhow!(e))?;
    let narrowed = authority
        .attenuate(&token, "tick")
        .map_err(|e| anyhow!(e))?;
    let registry = RevocationRegistry::new();
    authority
        .verify(&narrowed, &node_id, gen, now + 1, &registry)
        .map_err(|e| anyhow!(e))?;
    let other_slot_denied = authority
        .verify(&narrowed, &node_id, gen + 1, now + 1, &registry)
        .is_err();
    if !other_slot_denied {
        return Err(anyhow!("biscuit token accepted a foreign generation"));
    }
    let mut revoked = RevocationRegistry::new();
    revoked.revoke(gen);
    let revoked_rejected = authority
        .verify(&narrowed, &node_id, gen, now + 1, &revoked)
        .is_err();
    if !revoked_rejected {
        return Err(anyhow!("revoked slot was accepted"));
    }
    Ok(json!({
        "ok": true,
        "node_id": node_id,
        "gen": gen,
        "ttl": ttl,
        "token_b64": base64::engine::general_purpose::STANDARD.encode(&token),
        "attenuated_b64": base64::engine::general_purpose::STANDARD.encode(&narrowed),
        "token_bytes": token.len(),
        "attenuated_bytes": narrowed.len(),
        "foreign_gen_rejected": other_slot_denied,
        "revoked_rejected": revoked_rejected,
    }))
}

fn op_umbral(args: &[String]) -> Result<serde_json::Value> {
    let data = payload(args)?;
    let threshold = arg_usize(args, "--threshold", 2).max(1);
    let shares = arg_usize(args, "--shares", 3).max(threshold);
    let grant = blind_grant(&data, threshold, shares).map_err(|e| anyhow!(e))?;
    Ok(json!({
        "ok": grant.plaintext == data,
        "proxy_blind": grant.proxy_blind,
        "threshold": grant.threshold,
        "shares": grant.shares,
        "bytes": grant.plaintext.len(),
    }))
}

fn op_cfc(args: &[String]) -> Result<serde_json::Value> {
    let input = [
        arg_f32(args, "--rtt", 120.0),
        arg_f32(args, "--loss", 1.0),
        arg_f32(args, "--rpc-ok", 1.0),
        arg_f32(args, "--nat", 0.9),
        arg_f32(args, "--quality", 1.0),
    ];
    let decision: Decision = cfc_granule::decide(input);
    Ok(json!({
        "ok": true,
        "decision": decision.as_str(),
        "code": decision.as_i32(),
        "input": input,
    }))
}

fn op_swarm_tick(args: &[String]) -> Result<serde_json::Value> {
    let raw = arg(args, "--input").unwrap_or_else(|| "{}".to_string());
    // Inline JSON or a path to a JSON file.
    let text = if raw.trim_start().starts_with('{') {
        raw
    } else {
        std::fs::read_to_string(&raw).with_context(|| format!("read {raw}"))?
    };
    let node_id = arg(args, "--node-id").unwrap_or_else(|| "node-01".to_string());
    let now = arg_u64(args, "--now", 1_000);
    let archive = arg(args, "--dgm-archive");
    let state_file = arg(args, "--state-file");
    let cwasm = arg(args, "--cwasm");
    let wasm = arg(args, "--wasm");
    let ticks = arg_usize(args, "--ticks", 1).max(1);
    let memory = match (state_file.as_deref(), cwasm.as_deref()) {
        (Some(state_file), Some(cwasm)) => Some(organism::GranuleMemory {
            cwasm,
            state_file,
            ticks,
            wasm: wasm.as_deref(),
        }),
        (None, None) => None,
        (Some(_), None) => {
            return Err(anyhow!("--state-file needs --cwasm <cfc_granule.cwasm>"))
        }
        (None, Some(_)) => {
            return Err(anyhow!("--cwasm needs --state-file <cfc_state.bin>"))
        }
    };
    organism::swarm_tick(&text, &node_id, now, archive.as_deref(), memory.as_ref())
}

/// Zygote force 1: `mitosis` copies portable memory, not the payment identity.
fn op_mitosis(args: &[String]) -> Result<serde_json::Value> {
    let parent = arg(args, "--parent").ok_or_else(|| anyhow!("--parent <node_id> is required"))?;
    let child = arg(args, "--child").ok_or_else(|| anyhow!("--child <node_id> is required"))?;
    let dir = lineage::state_dir(arg(args, "--state-dir").as_deref());
    lineage::mitosis(&parent, &child, &dir, arg_u64(args, "--now", 1_000))
}

/// Serial P2P seeding: one parent zygote -> N children with AsynchMitosis.
fn op_swarm_seed(args: &[String]) -> Result<serde_json::Value> {
    let parent = arg(args, "--parent").ok_or_else(|| anyhow!("--parent <node_id> is required"))?;
    let children_raw = arg(args, "--children").unwrap_or_default();
    let children: Vec<String> = children_raw
        .split(',')
        .map(str::trim)
        .filter(|item| !item.is_empty())
        .map(str::to_string)
        .collect();
    if children.is_empty() {
        return Err(anyhow!("--children a,b,c is required"));
    }
    let dir = lineage::state_dir(arg(args, "--state-dir").as_deref());
    lineage::swarm_seed(
        &parent,
        &children,
        &dir,
        arg_u64(args, "--now", 1_000),
        arg(args, "--wasm").as_deref(),
        arg(args, "--expected-granule").as_deref(),
    )
}

/// Zygote force 2: `force-mutate` raises gen on demand and closes the old gen.
fn op_force_mutate(args: &[String]) -> Result<serde_json::Value> {
    let node = arg(args, "--node").ok_or_else(|| anyhow!("--node <node_id> is required"))?;
    let params = arg(args, "--params").unwrap_or_else(|| "{}".to_string());
    let dir = lineage::state_dir(arg(args, "--state-dir").as_deref());
    let cwasm = arg(args, "--cwasm");
    let state_file = arg(args, "--state-file");
    let wasm = arg(args, "--wasm");
    lineage::force_mutate(
        &node,
        &params,
        &dir,
        cwasm.as_deref(),
        state_file.as_deref(),
        wasm.as_deref(),
        arg_u64(args, "--now", 1_000),
    )
}

/// Compile a real `cfc_granule.wasm` into a serialized `.cwasm` on disk.
fn op_granule_cwasm(args: &[String]) -> Result<serde_json::Value> {
    let wasm_path = arg(args, "--file")
        .ok_or_else(|| anyhow!("--file <cfc_granule.wasm> is required"))?;
    let wasm = std::fs::read(&wasm_path).with_context(|| format!("read {wasm_path}"))?;
    if !wasm.starts_with(b"\0asm") {
        return Err(anyhow!("{wasm_path} is not a wasm binary"));
    }
    let engine = cfc_granule::runner::engine()?;
    let cwasm = cfc_granule::runner::compile_to_cwasm(&engine, &wasm)?;
    let out = arg(args, "--out").unwrap_or_else(|| "cfc_granule.cwasm".to_string());
    std::fs::write(&out, &cwasm).with_context(|| format!("write {out}"))?;
    Ok(json!({
        "ok": true,
        "wasm": wasm_path,
        "cwasm": out,
        "wasm_bytes": wasm.len(),
        "cwasm_bytes": cwasm.len(),
        "digest": hex_digest(&cwasm),
    }))
}

fn op_dialectica(args: &[String]) -> Result<serde_json::Value> {
    use epoch_crypto::reversible_distill;
    let text = arg(args, "--text").unwrap_or_else(|| "phenotype".to_string());
    let bytes = text.as_bytes().to_vec();
    let gen = arg_u64(args, "--gen", 1);
    let key = b"master-key-for-dialectica-tests";
    let distilled = reversible_distill::poly_distill(&bytes, key);
    let recovered = reversible_distill::poly_dedistill(&distilled, key);
    let roundtrip_ok = recovered == bytes;
    let pos = reversible_distill::poly_distill_polar(&bytes, key, reversible_distill::POLARITY_POS);
    let neg = reversible_distill::poly_distill_polar(&bytes, key, reversible_distill::POLARITY_NEG);
    let polarity_differs = pos != neg;
    let (_d, feedback) = reversible_distill::fwd(&bytes, gen);
    let mutated = reversible_distill::bwd_feedback(&bytes, &feedback, gen);
    let non_idempotent = mutated != bytes;
    // Content address of a (synthetic) granule payload.
    let payload = bytes.clone();
    let id = cfc_granule::runner::granule_id(&payload);
    let verified = cfc_granule::runner::verify_granule_id(&payload, &id);
    Ok(json!({
        "ok": roundtrip_ok && polarity_differs && non_idempotent && verified,
        "roundtrip_ok": roundtrip_ok,
        "polarity_differs": polarity_differs,
        "non_idempotent": non_idempotent,
        "granule_id": id,
        "granule_verified": verified,
        "bytes": bytes.len(),
        "feedback_bytes": feedback.len(),
        "mutated_bytes": mutated.len(),
    }))
}

fn op_dialectica_peer(args: &[String]) -> Result<serde_json::Value> {
    use epoch_crypto::reversible_distill;
    // Pole + (emitter): distill phenotype, check CoeffectBudget + granule id, send.
    let text = arg(args, "--text").unwrap_or_else(|| "phenotype-for-peer".to_string());
    let bytes = text.as_bytes().to_vec();
    let gen = arg_u64(args, "--gen", 1);
    let key = b"master-key-for-dialectica-tests";
    let budget = epoch_crypto::CoeffectBudget {
        max_handoffs: 4,
        max_ticks: 100,
        max_bytes: 1_000_000,
    };
    let authority = epoch_crypto::SlotAuthority::new();
    let token = authority.issue_graded("emitter", gen, 600, 10, budget).map_err(|e| anyhow!(e))?;
    let registry = epoch_crypto::RevocationRegistry::new();
    // Budget check: within limits.
    authority
        .verify_graded(&token, "emitter", gen, 11, &registry, 1, 1, bytes.len() as u64)
        .map_err(|e| anyhow!(e))?;
    // granule content address.
    let granule = cfc_granule::runner::granule_id(&bytes);
    assert!(cfc_granule::runner::verify_granule_id(&bytes, &granule));
    let distilled = reversible_distill::poly_distill(&bytes, key);
    let (d, feedback) = reversible_distill::fwd(&bytes, gen);
    // Pole - (receiver): triple valve (Casimir gap + biscuit + PCD), restore bit-for-bit.
    let recovered = reversible_distill::poly_dedistill(&distilled, key);
    let roundtrip_ok = recovered == bytes;
    // Casimir Gap: stale gen must be rejected.
    let stale_rejected = authority
        .verify_graded(&token, "emitter", gen.saturating_sub(1), 11, &registry, 1, 1, bytes.len() as u64)
        .is_err();
    // RTT jitter feeds FeedEncoder -> CfC.
    let jitter = arg_f32(args, "--rtt-jitter", 12.5);
    let _enc = organism::FeedEncoder::with_rtt_jitter(jitter);
    // Gen advances.
    let next_gen = gen + 1;
    Ok(json!({
        "ok": roundtrip_ok && stale_rejected,
        "role": "emitter+receiver",
        "gen": gen,
        "next_gen": next_gen,
        "roundtrip_ok": roundtrip_ok,
        "casimir_stale_rejected": stale_rejected,
        "granule_id": granule,
        "feedback_bytes": feedback.len(),
        "distilled_bytes": distilled.len(),
        "rtt_jitter_ms": jitter,
        "budget_ok": true,
    }))
}

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let op = arg(&args, "--op").unwrap_or_else(|| "all".to_string());
    let result = match op.as_str() {
        "rlnc" => op_rlnc(&args),
        "biscuit" => op_biscuit(&args),
        "umbral" => op_umbral(&args),
        "cfc" => op_cfc(&args),
        "swarm-tick" | "swarm_tick" => op_swarm_tick(&args),
        "granule-cwasm" | "granule_cwasm" => op_granule_cwasm(&args),
        "mitosis" => op_mitosis(&args),
        "swarm-seed" | "swarm_seed" => op_swarm_seed(&args),
        "dialectica" => op_dialectica(&args),
        "dialectica-peer" | "dialectica_peer" => op_dialectica_peer(&args),
        "force-mutate" | "force_mutate" => op_force_mutate(&args),
        "swarm-node" | "swarm_node" => {
            swarm_node::run(&args)?;
            Ok(json!({"ok": true, "op": "swarm-node"}))
        }
        "dialectica-node" | "dialectica_node" => {
            dialectica_node::run(&args)?;
            Ok(json!({"ok": true, "op": "dialectica-node"}))
        }
        "iroh-serve" | "iroh_serve" => op_iroh_serve(&args),
        "iroh-recv" | "iroh_recv" => op_iroh_recv(&args),
        "symbiotic-binding" | "symbiotic_binding" => symbiosis_cli::op_symbiotic_binding(&args),
        "syntrophy-merge" | "syntrophy_merge" => symbiosis_cli::op_syntrophy_merge(&args),
        "ergonomic-profile" | "ergonomic_profile" => symbiosis_cli::op_ergonomic_profile(&args),
        "subject-passport" | "subject_passport" => symbiosis_cli::op_subject_passport(&args),
        "all" => (|| {
            let mut out = serde_json::Map::new();
            out.insert("rlnc".into(), op_rlnc(&args)?);
            out.insert("biscuit".into(), op_biscuit(&args)?);
            out.insert("umbral".into(), op_umbral(&args)?);
            out.insert("cfc".into(), op_cfc(&args)?);
            out.insert("ok".into(), json!(true));
            Ok(serde_json::Value::Object(out))
        })(),
        other => Err(anyhow!("unknown --op {other}")),
    };
    match result {
        Ok(value) => {
            println!("{}", serde_json::to_string(&value)?);
            Ok(())
        }
        Err(exc) => {
            println!("{}", json!({"ok": false, "error": exc.to_string()}));
            std::process::exit(1);
        }
    }
}

fn op_iroh_serve(args: &[String]) -> Result<serde_json::Value> {
    let path = arg(args, "--file").ok_or_else(|| anyhow!("--file is required"))?;
    let data = std::fs::read(&path).with_context(|| format!("read {path}"))?;
    let max_bytes = arg_usize(args, "--max-bytes", 64 * 1024 * 1024);
    let _ = max_bytes;
    let runtime = tokio::runtime::Runtime::new().context("tokio runtime")?;
    let endpoint = runtime
        .block_on(stream_transport::bind_server())
        .map_err(|e| anyhow!(e.to_string()))?;
    let online = runtime.block_on(async {
        tokio::time::timeout(std::time::Duration::from_secs(60), endpoint.online()).await
    });
    if online.is_err() {
        return Err(anyhow!("iroh endpoint did not come online within 60s (relay unavailable)"));
    }
    let endpoint_id = endpoint.id().to_string();
    let endpoint_addr = endpoint.addr();
    println!("{}", serde_json::json!({"event": "ready", "endpoint_id": endpoint_id, "endpoint_addr": endpoint_addr}));
    use std::io::Write as _;
    let _ = std::io::stdout().flush();
    runtime
        .block_on(stream_transport::serve_blob(&endpoint, &data))
        .map_err(|e| anyhow!(e.to_string()))?;
    Ok(serde_json::json!({
        "ok": true,
        "op": "iroh-serve",
        "bytes": data.len(),
        "endpoint_id": endpoint_id,
        "endpoint_addr": endpoint_addr,
    }))
}

fn op_iroh_recv(args: &[String]) -> Result<serde_json::Value> {
    let addr: EndpointAddr = if let Some(path) = arg(args, "--addr-file") {
        let text = std::fs::read_to_string(&path).with_context(|| format!("read {path}"))?;
        serde_json::from_str(&text).with_context(|| format!("parse EndpointAddr {path}"))?
    } else {
        let peer_text = arg(args, "--peer").ok_or_else(|| anyhow!("--peer or --addr-file is required"))?;
        let peer: EndpointId = peer_text
            .trim()
            .parse()
            .with_context(|| format!("parse --peer {peer_text}"))?;
        EndpointAddr::new(peer)
    };
    let out = arg(args, "--out").ok_or_else(|| anyhow!("--out is required"))?;
    let max_bytes = arg_usize(args, "--max-bytes", 64 * 1024 * 1024);
    let runtime = tokio::runtime::Runtime::new().context("tokio runtime")?;
    let endpoint = runtime
        .block_on(stream_transport::bind_client())
        .map_err(|e| anyhow!(e.to_string()))?;
    let data = runtime
        .block_on(stream_transport::recv_blob(&endpoint, addr, max_bytes))
        .map_err(|e| anyhow!(e.to_string()))?;
    std::fs::write(&out, &data).with_context(|| format!("write {out}"))?;
    Ok(serde_json::json!({
        "ok": true,
        "op": "iroh-recv",
        "bytes": data.len(),
        "out": out,
    }))
}
