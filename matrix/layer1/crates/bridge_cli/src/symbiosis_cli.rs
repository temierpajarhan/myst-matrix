//! CLI ops for multi-texture subjectivity: `SymbioticBinding`,
//! `PolyGenealogy::syntrophy_merge`, `ErgonomicProfile` and `SubjectPassport`.

use anyhow::{anyhow, Context, Result};
use ed25519_dalek::SigningKey;
use epoch_crypto::{
    syntrophy_digest, ErgonomicEnv, ErgonomicProfile, EpochId, LiveSubjectAct, PolyGenealogy,
    RevocationRegistry, SubjectPassport, SubjectPubkey, SymbioticBinding,
};
use serde_json::{json, Value};

use crate::{arg, arg_u64};

fn parse_hex32(text: &str) -> Result<[u8; 32]> {
    let bytes = hex::decode(text.trim()).map_err(|e| anyhow!("bad hex: {e}"))?;
    if bytes.len() != 32 {
        return Err(anyhow!("expected 32 bytes of hex, got {}", bytes.len()));
    }
    let mut out = [0u8; 32];
    out.copy_from_slice(&bytes);
    Ok(out)
}

fn has_flag(args: &[String], flag: &str) -> bool {
    args.iter().any(|item| item == flag)
}

fn parse_env(args: &[String]) -> Result<ErgonomicEnv> {
    if let Some(raw) = arg(args, "--env") {
        let value: Value = serde_json::from_str(&raw).context("parse --env JSON")?;
        let flag = |name: &str| value.get(name).and_then(|v| v.as_bool()).unwrap_or(false);
        return Ok(ErgonomicEnv {
            edge_isolate: flag("edge_isolate") || flag("edge-isolate"),
            wasm_only: flag("wasm_only") || flag("wasm-only"),
            has_net_admin: flag("has_net_admin") || flag("has-net-admin"),
            tmpfs_exec: flag("tmpfs_exec") || flag("tmpfs-exec"),
            full_container: flag("full_container") || flag("full-container"),
            native_host: flag("native_host") || flag("native-host"),
        });
    }
    Ok(ErgonomicEnv {
        edge_isolate: has_flag(args, "--edge-isolate"),
        wasm_only: has_flag(args, "--wasm-only"),
        has_net_admin: has_flag(args, "--has-net-admin"),
        tmpfs_exec: has_flag(args, "--tmpfs-exec"),
        full_container: has_flag(args, "--full-container"),
        native_host: has_flag(args, "--native-host"),
    })
}

pub fn op_ergonomic_profile(args: &[String]) -> Result<Value> {
    let env = parse_env(args)?;
    let profile = ErgonomicProfile::select(&env);
    Ok(json!({
        "ok": true,
        "op": "ergonomic-profile",
        "profile": profile.as_str(),
        "profiles": ErgonomicProfile::NAMES,
        "env": {
            "edge_isolate": env.edge_isolate,
            "wasm_only": env.wasm_only,
            "has_net_admin": env.has_net_admin,
            "tmpfs_exec": env.tmpfs_exec,
            "full_container": env.full_container,
            "native_host": env.native_host,
        },
        "rule": "edge_isolate|wasm_only -> Edge-Isolate; full_container+tmpfs_exec+net_admin -> Container-Full; native_host -> Native-Host; default -> P2P-Micro-Kernel",
    }))
}

pub fn op_symbiotic_binding(args: &[String]) -> Result<Value> {
    let subject_id = arg(args, "--subject-id").unwrap_or_else(|| "subject-01".to_string());
    let mut binding = SymbioticBinding::new(subject_id);
    if let Some(raw) = arg(args, "--weights") {
        let parts: Vec<f32> = raw
            .split(',')
            .map(|p| p.trim().parse::<f32>().unwrap_or(0.0))
            .collect();
        if parts.len() == 4 {
            binding = SymbioticBinding::with_weights(binding.subject_id.clone(), [
                parts[0], parts[1], parts[2], parts[3],
            ]);
        }
    }
    let before = binding.weights;
    let texture = arg(args, "--shadow-texture")
        .or_else(|| arg(args, "--texture"))
        .unwrap_or_else(|| "memory".to_string());
    let penalty = arg(args, "--shadow-penalty")
        .or_else(|| arg(args, "--penalty"))
        .and_then(|value| value.parse::<f32>().ok())
        .unwrap_or(0.5);
    let after = binding.rebalance_on_shadow_burn(&texture, penalty);
    let spent = binding.spend(1, 10, 1024);
    Ok(json!({
        "ok": true,
        "op": "symbiotic-binding",
        "subject_id": binding.subject_id,
        "texture": texture,
        "penalty": penalty,
        "before": before,
        "after": after,
        "total_weight": binding.total_weight(),
        "dominant_texture": binding.dominant_texture(),
        "active_textures": binding.active_textures(),
        "budget_ok": spent && binding.can_spend(0, 0, 0),
        "binding": binding.to_json(),
    }))
}

pub fn op_syntrophy_merge(args: &[String]) -> Result<Value> {
    let parent_a_hex = arg(args, "--parent-a").ok_or_else(|| anyhow!("--parent-a is required"))?;
    let parent_b_hex = arg(args, "--parent-b").ok_or_else(|| anyhow!("--parent-b is required"))?;
    let parent_a = parse_hex32(&parent_a_hex)?;
    let parent_b = parse_hex32(&parent_b_hex)?;
    let strategy = match arg(args, "--strategy") {
        Some(raw) => parse_hex32(&raw)?,
        None => [0u8; 32],
    };
    let mut dag = PolyGenealogy::new();
    dag.register_root(parent_a, [0u8; 32], 0);
    dag.register_root(parent_b, [0u8; 32], 0);
    let child = dag.syntrophy_merge(parent_a, parent_b, strategy);
    let expected = syntrophy_digest(&parent_a, &parent_b, &strategy);
    let mut registry = RevocationRegistry::new();
    let absorbed = dag.absorb_ancestors(&child, &mut registry);
    let parent_a_rejected = !dag.casimir_gap_ok(&parent_a, &registry);
    let parent_b_rejected = !dag.casimir_gap_ok(&parent_b, &registry);
    let child_ok = dag.casimir_gap_ok(&child, &registry);
    let digest_matches = child == expected;
    let ok = digest_matches && parent_a_rejected && parent_b_rejected && child_ok;
    Ok(json!({
        "ok": ok,
        "op": "syntrophy-merge",
        "parent_a": hex::encode(parent_a),
        "parent_b": hex::encode(parent_b),
        "strategy": hex::encode(strategy),
        "child_pcd_digest": hex::encode(child),
        "digest_matches_blake3": digest_matches,
        "absorbed": absorbed.iter().map(hex::encode).collect::<Vec<_>>(),
        "casimir_gap": {
            "parent_a_rejected": parent_a_rejected,
            "parent_b_rejected": parent_b_rejected,
            "child_ok": child_ok,
        },
    }))
}

pub fn op_subject_passport(args: &[String]) -> Result<Value> {
    if let Some(path) = arg(args, "--verify-file") {
        let text = std::fs::read_to_string(&path).with_context(|| format!("read {path}"))?;
        let value: Value = serde_json::from_str(&text).context("parse passport JSON")?;
        let passport =
            SubjectPassport::from_json(&value).ok_or_else(|| anyhow!("invalid passport JSON"))?;
        let verified = passport.verify();
        if !verified {
            return Err(anyhow!(
                "subject-passport verification failed for {}",
                passport.subject_id
            ));
        }
        return Ok(json!({
            "ok": true,
            "op": "subject-passport",
            "mode": "verify",
            "verified": true,
            "subject_id": passport.subject_id,
            "pcd_digest": passport.pcd_digest_hex(),
            "gen": passport.gen,
            "active_textures": passport.active_textures,
            "ergonomic_profile": passport.ergonomic_profile.as_str(),
            "live_acts": passport.live_acts.len(),
            "signing_pubkey": passport.pubkey_hex(),
        }));
    }

    let subject_id = arg(args, "--subject-id").unwrap_or_else(|| "subject-01".to_string());
    let gen = arg_u64(args, "--gen", 1);
    let pcd_digest = match arg(args, "--pcd-digest") {
        Some(raw) => parse_hex32(&raw)?,
        None => {
            let text = arg(args, "--pcd-text")
                .unwrap_or_else(|| format!("subject-passport:{subject_id}:{gen}"));
            EpochId::pcd_digest(text.as_bytes())
        }
    };
    let active_textures: Vec<String> = arg(args, "--textures")
        .unwrap_or_else(|| "traffic,labor,memory,nerve".to_string())
        .split(',')
        .map(str::trim)
        .filter(|item| !item.is_empty())
        .map(str::to_string)
        .collect();
    let ergonomic_profile = match arg(args, "--ergonomic") {
        Some(text) => ErgonomicProfile::from_str(&text)
            .ok_or_else(|| anyhow!("unknown ergonomic profile: {text}"))?,
        None => ErgonomicProfile::select(&parse_env(args)?),
    };
    let seed = match arg(args, "--seed-hex") {
        Some(raw) => parse_hex32(&raw)?,
        None => EpochId::pcd_digest(format!("layer1-passport-key|{subject_id}").as_bytes()),
    };
    let signing_key = SigningKey::from_bytes(&seed);
    let nostr_pubkey = arg(args, "--nostr-pubkey").unwrap_or_else(|| {
        format!(
            "nostr:{}",
            hex::encode(EpochId::pcd_digest(
                format!("layer1-passport-nostr|{subject_id}").as_bytes()
            ))
        )
    });
    let biscuit_root =
        arg(args, "--biscuit-root").unwrap_or_else(|| "biscuit:root".to_string());
    let subject_pubkey = SubjectPubkey::new(
        signing_key.verifying_key().to_bytes(),
        nostr_pubkey,
        biscuit_root,
    );
    let mut passport = SubjectPassport::new(subject_id.clone(), subject_pubkey, pcd_digest, active_textures);
    passport.ergonomic_profile = ergonomic_profile;
    passport.gen = gen;
    let act_kind = arg(args, "--act-kind").unwrap_or_else(|| "nostr:kind30078".to_string());
    let act_at = arg_u64(args, "--act-at", gen);
    let payload_hash = match arg(args, "--act-payload") {
        Some(text) => EpochId::pcd_digest(text.as_bytes()),
        None => pcd_digest,
    };
    let act = LiveSubjectAct::sign(act_kind, subject_id.clone(), act_at, payload_hash, &signing_key);
    passport.add_act(act, &signing_key);
    let verified = passport.verify();
    let out_json = passport.to_json();
    let out_path = arg(args, "--out");
    if let Some(path) = &out_path {
        std::fs::write(path, serde_json::to_string_pretty(&out_json)?)
            .with_context(|| format!("write {path}"))?;
    }
    Ok(json!({
        "ok": verified,
        "op": "subject-passport",
        "mode": "issue",
        "verified": verified,
        "subject_id": passport.subject_id,
        "pcd_digest": passport.pcd_digest_hex(),
        "gen": passport.gen,
        "active_textures": passport.active_textures,
        "ergonomic_profile": passport.ergonomic_profile.as_str(),
        "live_acts": passport.live_acts.len(),
        "signing_pubkey": passport.pubkey_hex(),
        "signature": hex::encode(&passport.signature),
        "out": out_path,
        "passport": out_json,
    }))
}
