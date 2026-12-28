//! Two-process networked dialectica handshake over `iroh-gossip` (ALPN handled
//! by the gossip actor). Each role is a separate OS process.
//!
//! * `--role minus` (Pole `-`, bootstrap/listener): binds an iroh endpoint,
//!   spawns gossip, joins the slot topic, waits for the distilled payload from
//!   Pole `+`, runs the triple valve (CoeffectBudget, `granule://<blake3>`,
//!   Casimir Gap), computes `bwd_feedback` and broadcasts it back.
//! * `--role plus` (Pole `+`, initiator): joins the slot topic with Pole `-`
//!   as bootstrap, broadcasts the distilled payload, waits for `bwd_feedback`
//!   and reports the mutated phenotype for `gen + 1`.

use std::time::Duration;

use anyhow::{anyhow, bail, Context, Result};
use epoch_crypto::{reversible_distill, CoeffectBudget, RevocationRegistry, SlotAuthority};
use iroh::endpoint::presets;
use iroh::Endpoint;
use iroh_gossip::GossipReceiver;
use serde_json::json;
use tokio_stream::StreamExt;
use swarm_gossip::{net, topic_for_slot};
use iroh_gossip::TopicId;

use crate::{arg, arg_u64};

const JOIN_TIMEOUT: Duration = Duration::from_secs(120);
const RECV_TIMEOUT: Duration = Duration::from_secs(60);
const DIGEST: [u8; 32] = [7u8; 32];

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

    let endpoint = Endpoint::bind(presets::N0).await.context("bind iroh")?;
    let (gossip, router) = net::spawn(endpoint.clone()).await.map_err(|e| anyhow!(e))?;

    if role == "minus" {
        let res = run_minus(&endpoint, &gossip, &bytes, gen, key).await;
        let _ = router.shutdown().await;
        res
    } else {
        let peer_text = arg(args, "--peer").ok_or_else(|| anyhow!("--peer <EndpointId> required"))?;
        let peer: iroh::EndpointId = peer_text.trim().parse().with_context(|| format!("parse --peer {peer_text}"))?;
        let res = run_plus(&endpoint, &gossip, &bytes, gen, key, peer).await;
        let _ = router.shutdown().await;
        res
    }
}

async fn run_minus(endpoint: &Endpoint, gossip: &iroh_gossip::Gossip, _bytes: &[u8], gen: u64, key: &[u8]) -> Result<()> {
    let topic = topic_for_slot(&DIGEST, gen);
    let mut subscriber = gossip.subscribe(TopicId::from_bytes(topic), vec![]).await.map_err(|e| anyhow!(e.to_string()))?;
    match tokio::time::timeout(JOIN_TIMEOUT, subscriber.joined()).await {
        Ok(Ok(())) => {}
        Ok(Err(e)) => bail!("join minus: {e}"),
        Err(_) => bail!("join minus: timeout"),
    }
    let (sender, mut receiver) = subscriber.split();
    println!("{}", json!({"event": "ready", "role": "minus", "endpoint_id": endpoint.id().to_string(), "pid": std::process::id()}));

    // Wait for payload from plus.
    let payload = loop {
        match tokio::time::timeout(RECV_TIMEOUT, receiver.next()).await {
            Ok(Some(Ok(iroh_gossip::Event::Received(msg)))) => {
                let data = msg.content.to_vec();
                if data.starts_with(b"P:") { break data[2..].to_vec(); }
                // ignore other messages
            }
            Ok(Some(Ok(_))) => {}
            Ok(Some(Err(e))) => bail!("gossip recv error: {e}"),
            Ok(None) => bail!("gossip stream ended"),
            Err(_) => bail!("timeout waiting for payload"),
        }
    };

    // Triple valve.
    let budget = CoeffectBudget { max_handoffs: 4, max_ticks: 100, max_bytes: 1_000_000 };
    let authority = SlotAuthority::new();
    let token = authority.issue_graded("emitter", gen, 600, 10, budget).map_err(|e| anyhow!(e.to_string()))?;
    let registry = RevocationRegistry::new();
    authority.verify_graded(&token, "emitter", gen, 11, &registry, 1, 1, payload.len() as u64)
        .map_err(|e| anyhow!(e.to_string()))?;
    let granule = cfc_granule::runner::granule_id(&payload);
    if !cfc_granule::runner::verify_granule_id(&payload, &granule) {
        bail!("granule content address mismatch");
    }
    let stale_rejected = authority
        .verify_graded(&token, "emitter", gen.saturating_sub(1), 11, &registry, 1, 1, payload.len() as u64)
        .is_err();
    if !stale_rejected {
        bail!("stale gen accepted (Casimir Gap failed)");
    }

    // Compute bwd_feedback for gen+1.
    let (_d, feedback) = reversible_distill::fwd(&payload, gen + 1);

    // Broadcast feedback.
    let mut msg = b"F:".to_vec();
    msg.extend_from_slice(&feedback);
    sender.broadcast(msg.into()).await.map_err(|e| anyhow!(e.to_string()))?;

    println!("{}", json!({
        "ok": true,
        "role": "minus",
        "gen": gen,
        "next_gen": gen + 1,
        "granule_id": granule,
        "stale_rejected": stale_rejected,
        "feedback_bytes": feedback.len(),
    }));
    Ok(())
}

async fn run_plus(endpoint: &Endpoint, gossip: &iroh_gossip::Gossip, bytes: &[u8], gen: u64, key: &[u8], peer: iroh::EndpointId) -> Result<()> {
    let distilled = reversible_distill::poly_distill(bytes, key);
    let granule = cfc_granule::runner::granule_id(bytes);
    if !cfc_granule::runner::verify_granule_id(bytes, &granule) {
        bail!("granule content address mismatch");
    }

    let topic = topic_for_slot(&DIGEST, gen);
    let mut subscriber = gossip.subscribe(TopicId::from_bytes(topic), vec![peer]).await.map_err(|e| anyhow!(e.to_string()))?;
    match tokio::time::timeout(JOIN_TIMEOUT, subscriber.joined()).await {
        Ok(Ok(())) => {}
        Ok(Err(e)) => bail!("join plus: {e}"),
        Err(_) => bail!("join plus: timeout"),
    }
    let (sender, mut receiver) = subscriber.split();
    tokio::time::sleep(Duration::from_secs(2)).await;

    // Broadcast payload.
    let mut msg = b"P:".to_vec();
    msg.extend_from_slice(&distilled);
    sender.broadcast(msg.into()).await.map_err(|e| anyhow!(e.to_string()))?;

    // Wait for feedback.
    let feedback = loop {
        match tokio::time::timeout(RECV_TIMEOUT, receiver.next()).await {
            Ok(Some(Ok(iroh_gossip::Event::Received(m)))) => {
                let data = m.content.to_vec();
                if data.starts_with(b"F:") { break data[2..].to_vec(); }
            }
            Ok(Some(Ok(_))) => {}
            Ok(Some(Err(e))) => bail!("gossip recv error: {e}"),
            Ok(None) => bail!("gossip stream ended"),
            Err(_) => bail!("timeout waiting for feedback"),
        }
    };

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
