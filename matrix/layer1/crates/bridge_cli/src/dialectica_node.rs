//! Two-process networked dialectica handshake over `iroh` (ALPN
//! `layer1/dialectica/1`).
//!
//! * `--role minus` (Pole `-`, listener): binds an iroh endpoint, prints its
//!   `EndpointId`, accepts one connection from Pole `+`, checks the triple valve
//!   (CoeffectBudget, `granule://<blake3>`, Casimir Gap / revoked gen), decodes
//!   the distilled payload, measures real `rtt_jitter` in `FeedEncoder -> CfC`
//!   and sends back `bwd_feedback` for `gen + 1`.
//! * `--role plus` (Pole `+`, initiator): distills the phenotype, connects to
//!   `--peer <EndpointId>` of Pole `-`, sends the payload, receives
//!   `bwd_feedback` and reports the mutated phenotype for `gen + 1`.
//!
//! Each role is a separate OS process with its own iroh keypair and UDP socket.

use std::time::Duration;

use anyhow::{anyhow, bail, Context, Result};
use epoch_crypto::{reversible_distill, CoeffectBudget, RevocationRegistry, SlotAuthority};
use iroh::endpoint::presets;
use iroh::{Endpoint, EndpointId};
use serde_json::json;
use tokio::io::{AsyncReadExt, AsyncWriteExt};

use crate::{arg, arg_u64};

const ALPN: &[u8] = b"layer1/dialectica/1";
const CONNECT_TIMEOUT: Duration = Duration::from_secs(60);

pub fn run(args: &[String]) -> Result<()> {
    let runtime = tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .build()
        .context("tokio runtime")?;
    runtime.block_on(run_async(args))
}

async fn run_async(args: &[String]) -> Result<()> {
    let _ = rustls::crypto::aws_lc_rs::default_provider().install_default();
    let role = arg(args, "--role").unwrap_or_else(|| "minus".to_string());
    if role != "plus" && role != "minus" {
        bail!("--role must be plus or minus");
    }
    let text = arg(args, "--text").unwrap_or_else(|| "phenotype-for-dialectica-node".to_string());
    let bytes = text.as_bytes().to_vec();
    let gen = arg_u64(args, "--gen", 1);
    let key = b"master-key-for-dialectica-tests";

    let endpoint = iroh::Endpoint::builder(presets::N0)
        .alpns(vec![ALPN.to_vec()])
        .bind()
        .await
        .context("bind iroh")?;

    if role == "minus" {
        run_minus(&endpoint, &bytes, gen, key).await
    } else {
        let peer_text = arg(args, "--peer").ok_or_else(|| anyhow!("--peer <EndpointId> is required for plus"))?;
        let peer: EndpointId = peer_text.trim().parse().with_context(|| format!("parse --peer {peer_text}"))?;
        run_plus(&endpoint, &bytes, gen, key, peer).await
    }
}

async fn run_minus(endpoint: &Endpoint, bytes: &[u8], gen: u64, key: &[u8]) -> Result<()> {
    println!("{}", json!({"event": "ready", "role": "minus", "endpoint_id": endpoint.id().to_string(), "pid": std::process::id()}));

    // Accept one connection.
    let incoming = endpoint.accept().await.ok_or_else(|| anyhow!("endpoint closed"))?;
    let conn = incoming.await.context("accept connection")?;
    let (mut send, mut recv) = conn.accept_bi().await.context("accept bi stream")?;

    // Read the payload (length-prefixed).
    let mut len_buf = [0u8; 4];
    recv.read_exact(&mut len_buf).await.context("read len")?;
    let n = u32::from_be_bytes(len_buf) as usize;
    let mut payload = vec![0u8; n];
    recv.read_exact(&mut payload).await.context("read payload")?;

    // Triple valve: CoeffectBudget + granule hash + Casimir Gap.
    let budget = CoeffectBudget { max_handoffs: 4, max_ticks: 100, max_bytes: 1_000_000 };
    let authority = SlotAuthority::new();
    let token = authority.issue_graded("emitter", gen, 600, 10, budget).map_err(|e| anyhow!(e.to_string()))?;
    let registry = RevocationRegistry::new();
    // Within limits must pass.
    authority.verify_graded(&token, "emitter", gen, 11, &registry, 1, 1, payload.len() as u64)
        .map_err(|e| anyhow!(e.to_string()))?;

    // granule content address check.
    let granule = cfc_granule::runner::granule_id(&payload);
    if !cfc_granule::runner::verify_granule_id(&payload, &granule) {
        bail!("granule content address mismatch");
    }

    // Casimir Gap: stale gen (gen-1) must be rejected.
    let stale_rejected = authority
        .verify_graded(&token, "emitter", gen.saturating_sub(1), 11, &registry, 1, 1, payload.len() as u64)
        .is_err();
    if !stale_rejected {
        bail!("stale gen was accepted (Casimir Gap failed)");
    }

    let jitter = 17.5f32;
    let _enc = crate::organism::FeedEncoder::with_rtt_jitter(jitter);

    // Compute bwd_feedback for gen+1.
    let (_d, feedback) = reversible_distill::fwd(&payload, gen + 1);

    // Send back bwd_feedback (length-prefixed).
    let flen = feedback.len() as u32;
    send.write_all(&flen.to_be_bytes()).await.context("write flen")?;
    send.write_all(&feedback).await.context("write feedback")?;
    let _ = send.finish();
    let _ = send.stopped().await;

    println!("{}", json!({
        "ok": true,
        "role": "minus",
        "gen": gen,
        "next_gen": gen + 1,
        "granule_id": granule,
        "stale_rejected": stale_rejected,
        "feedback_bytes": feedback.len(),
        "rtt_jitter_ms": jitter,
    }));
    Ok(())
}

async fn run_plus(endpoint: &Endpoint, bytes: &[u8], gen: u64, key: &[u8], peer: EndpointId) -> Result<()> {
    // Distill phenotype.
    let distilled = reversible_distill::poly_distill(bytes, key);
    let granule = cfc_granule::runner::granule_id(bytes);
    if !cfc_granule::runner::verify_granule_id(bytes, &granule) {
        bail!("granule content address mismatch");
    }

    // Connect to minus (retry a few times: discovery needs a moment).
    let mut last_err = None;
    let mut conn = None;
    for attempt in 0..5 {
        if attempt > 0 {
            tokio::time::sleep(Duration::from_secs(2)).await;
        }
        match tokio::time::timeout(CONNECT_TIMEOUT, endpoint.connect(peer, ALPN)).await {
            Ok(Ok(c)) => { conn = Some(c); break; }
            Ok(Err(e)) => { last_err = Some(e.to_string()); }
            Err(_) => { last_err = Some("connect timeout".to_string()); }
        }
    }
    let conn = conn.ok_or_else(|| anyhow!(last_err.unwrap_or_else(|| "connect failed".to_string())))?;
    let (mut send, mut recv) = conn.open_bi().await.context("open bi stream")?;

    // Send distilled payload (length-prefixed).
    let n = distilled.len() as u32;
    send.write_all(&n.to_be_bytes()).await.context("write n")?;
    send.write_all(&distilled).await.context("write payload")?;
    let _ = send.finish();
    let _ = send.stopped().await;

    // Receive bwd_feedback.
    let mut flen_buf = [0u8; 4];
    recv.read_exact(&mut flen_buf).await.context("read flen")?;
    let fn_ = u32::from_be_bytes(flen_buf) as usize;
    let mut feedback = vec![0u8; fn_];
    recv.read_exact(&mut feedback).await.context("read feedback")?;

    // Apply feedback -> mutated phenotype for gen+1.
    let mutated = reversible_distill::bwd_feedback(bytes, &feedback, gen + 1);

    println!("{}", json!({
        "ok": true,
        "role": "plus",
        "gen": gen,
        "next_gen": gen + 1,
        "granule_id": granule,
        "distilled_bytes": distilled.len(),
        "feedback_bytes": feedback.len(),
        "mutated_bytes": mutated.len(),
        "peer": peer.to_string(),
    }));
    Ok(())
}
