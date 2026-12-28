//! Two-process networked dialectica handshake over a direct iroh QUIC stream
//! (ALPN = `layer1/dialectica/1`). Each role is a separate OS process.
//!
//! `minus` prints its full `EndpointAddr` (id + direct socket addrs + relay
//! url) so `plus` connects directly without DNS/relay discovery.

use std::collections::BTreeSet;
use std::net::SocketAddr;
use std::str::FromStr;
use std::time::Duration;

use anyhow::{anyhow, bail, Context, Result};
use epoch_crypto::{reversible_distill, CoeffectBudget, RevocationRegistry, SlotAuthority};
use iroh::endpoint::presets;
use iroh::{Endpoint, EndpointAddr, EndpointId};
use serde_json::json;
use tokio::io::{AsyncReadExt, AsyncWriteExt};

use crate::{arg, arg_u64};

const ALPN: &[u8] = b"layer1/dialectica/1";
const CONNECT_TIMEOUT: Duration = Duration::from_secs(15);
const IO_TIMEOUT: Duration = Duration::from_secs(15);
const RETRIES: usize = 6;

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

    let endpoint = Endpoint::builder(presets::N0)
        .alpns(vec![ALPN.to_vec()])
        .bind()
        .await
        .context("bind iroh")?;

    if role == "minus" {
        run_minus(&endpoint, &bytes, gen, key).await
    } else {
        let peer_id_text = arg(args, "--peer-id").ok_or_else(|| anyhow!("--peer-id required"))?;
        let peer_id: EndpointId = peer_id_text.trim().parse().with_context(|| format!("parse peer-id {peer_id_text}"))?;
        let peer_addrs: Vec<SocketAddr> = arg(args, "--peer-addr")
            .unwrap_or_default()
            .split(',')
            .filter(|s| !s.trim().is_empty())
            .map(|s| s.trim().parse())
            .collect::<Result<Vec<_>, _>>()
            .context("parse peer-addr")?;
        let peer_relay = arg(args, "--peer-relay").filter(|s| !s.trim().is_empty());
        let peer = EndpointAddr {
            id: peer_id,
            addrs: peer_addrs.into_iter().collect(),
            relay_url: peer_relay.and_then(|s| s.trim().parse().ok()),
        };
        run_plus(&endpoint, &bytes, gen, key, peer).await
    }
}

async fn run_minus(endpoint: &Endpoint, _bytes: &[u8], gen: u64, key: &[u8]) -> Result<()> {
    let addr = endpoint.addr();
    let addrs: Vec<String> = addr.addrs.iter().map(|a| a.to_string()).collect();
    let relay = addr.relay_url.as_ref().map(|r| r.to_string());
    println!("{}", json!({
        "event": "ready",
        "role": "minus",
        "endpoint_id": endpoint.id().to_string(),
        "addrs": addrs,
        "relay_url": relay,
        "pid": std::process::id(),
    }));
    use std::io::Write as _;
    let _ = std::io::stdout().flush();

    // Accept one connection.
    let incoming = tokio::time::timeout(CONNECT_TIMEOUT * 4, endpoint.accept())
        .await
        .context("accept timeout")?
        .ok_or_else(|| anyhow!("no incoming connection"))?;
    let conn = tokio::time::timeout(CONNECT_TIMEOUT, incoming)
        .await
        .context("incoming timeout")?
        .context("incoming accept")?;
    let (mut send, mut recv) = tokio::time::timeout(IO_TIMEOUT, conn.accept_bi())
        .await
        .context("accept_bi timeout")?
        .context("accept_bi")?;

    // Read payload (length-prefixed).
    let mut len_buf = [0u8; 4];
    tokio::time::timeout(IO_TIMEOUT, recv.read_exact(&mut len_buf))
        .await
        .context("read len timeout")??;
    let n = u32::from_be_bytes(len_buf) as usize;
    let mut payload = vec![0u8; n];
    tokio::time::timeout(IO_TIMEOUT, recv.read_exact(&mut payload))
        .await
        .context("read payload timeout")??;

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

    // Send feedback (length-prefixed).
    let flen = (feedback.len() as u32).to_be_bytes();
    tokio::time::timeout(IO_TIMEOUT, send.write_all(&flen)).await.context("write flen timeout")??;
    tokio::time::timeout(IO_TIMEOUT, send.write_all(&feedback)).await.context("write feedback timeout")??;
    let _ = send.finish();

    println!("{}", json!({
        "ok": true,
        "role": "minus",
        "gen": gen,
        "next_gen": gen + 1,
        "granule_id": granule,
        "stale_rejected": stale_rejected,
        "feedback_bytes": feedback.len(),
    }));
    use std::io::Write as _;
    let _ = std::io::stdout().flush();
    tokio::time::sleep(Duration::from_secs(1)).await;
    Ok(())
}

async fn run_plus(endpoint: &Endpoint, bytes: &[u8], gen: u64, key: &[u8], peer: EndpointAddr) -> Result<()> {
    let distilled = reversible_distill::poly_distill(bytes, key);
    let granule = cfc_granule::runner::granule_id(bytes);
    if !cfc_granule::runner::verify_granule_id(bytes, &granule) {
        bail!("granule content address mismatch");
    }

    // Connect with retries.
    let mut conn = None;
    let mut last_err = String::new();
    for attempt in 0..RETRIES {
        if attempt > 0 {
            tokio::time::sleep(Duration::from_secs(2)).await;
        }
        match tokio::time::timeout(CONNECT_TIMEOUT, endpoint.connect(peer.clone(), ALPN)).await {
            Ok(Ok(c)) => { conn = Some(c); break; }
            Ok(Err(e)) => { last_err = e.to_string(); eprintln!("connect attempt {attempt}: {e}"); }
            Err(_) => { last_err = "connect timeout".to_string(); eprintln!("connect attempt {attempt}: timeout"); }
        }
    }
    let conn = conn.ok_or_else(|| anyhow!("connect failed: {last_err}"))?;

    let (mut send, mut recv) = tokio::time::timeout(IO_TIMEOUT, conn.open_bi())
        .await
        .context("open_bi timeout")?
        .context("open_bi")?;

    // Send payload (length-prefixed).
    let plen = (distilled.len() as u32).to_be_bytes();
    tokio::time::timeout(IO_TIMEOUT, send.write_all(&plen)).await.context("write plen timeout")??;
    tokio::time::timeout(IO_TIMEOUT, send.write_all(&distilled)).await.context("write payload timeout")??;
    let _ = send.finish();

    // Read feedback (length-prefixed).
    let mut flen_buf = [0u8; 4];
    tokio::time::timeout(IO_TIMEOUT, recv.read_exact(&mut flen_buf))
        .await
        .context("read flen timeout")??;
    let fn_ = u32::from_be_bytes(flen_buf) as usize;
    let mut feedback = vec![0u8; fn_];
    tokio::time::timeout(IO_TIMEOUT, recv.read_exact(&mut feedback))
        .await
        .context("read feedback timeout")??;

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
        "peer": peer.id.to_string(),
    }));
    use std::io::Write as _;
    let _ = std::io::stdout().flush();
    Ok(())
}
