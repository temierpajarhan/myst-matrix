//! Two-process P2P swarm demo over `iroh-gossip`.
//!
//! Each role is a separate OS process with its own iroh keypair and UDP socket:
//! * `--role a` — the sender. It joins a topic, then reacts to stdin commands
//!   `join <gen>` and `send <gen> valid|forged|expired|stale`.
//! * `--role b` — the receiver. It joins a topic with a bootstrap peer, checks
//!   every envelope (epoch `gen`, `pcd_digest`, Biscuit signature, chiral feed)
//!   and prints one JSON line per decision.
//!
//! Both sides rebuild the same Biscuit authority from `--authority-seed`, so
//! process B can verify tokens without any network call.
//!
//! Topic = `topic_for_slot(pcd_digest, gen)`: a rotation to `gen + 1` moves both
//! processes to a new topic, and the old topic accepts nothing.

use std::collections::BTreeMap;
use std::time::Duration;

use anyhow::{anyhow, bail, Context, Result};
use epoch_crypto::{RevocationRegistry, SlotAuthority};
use iroh::endpoint::presets;
use iroh::{Endpoint, EndpointId};
use iroh_gossip::{GossipReceiver, GossipSender, TopicId};
use qfhr_probe::{unpack, ChiralCommutator, DEFAULT_DIM};
use serde_json::{json, Value};
use swarm_gossip::{net, topic_for_slot, Envelope, SilencePolicy};
use tokio_stream::StreamExt as _;

use crate::organism::{hex32, FeedEncoder, FeedMetrics};
use crate::{arg, arg_u64};

/// Seed of the second axis `W`. The same constant in both processes.
const WEIGHTS_SEED: &str = "weights:swarm-node:v1";
const JOIN_TIMEOUT: Duration = Duration::from_secs(120);

struct Slot {
    sender: GossipSender,
    receiver: GossipReceiver,
}

struct Config {
    role: String,
    node_id: String,
    from_node: String,
    gen: u64,
    digest: [u8; 32],
    authority: SlotAuthority,
    rogue: SlotAuthority,
    now: u64,
    feed: Vec<u8>,
    peer: Option<EndpointId>,
}

impl Config {
    fn from_args(args: &[String]) -> Result<Self> {
        let role = arg(args, "--role").unwrap_or_else(|| "a".to_string());
        if role != "a" && role != "b" {
            bail!("--role must be a or b");
        }
        let digest_hex = arg(args, "--pcd-digest")
            .ok_or_else(|| anyhow!("--pcd-digest <64 hex chars> is required"))?;
        let digest =
            hex32(&digest_hex).ok_or_else(|| anyhow!("--pcd-digest must be 64 hex chars"))?;
        let seed = arg(args, "--authority-seed")
            .ok_or_else(|| anyhow!("--authority-seed <hex> is required"))?;
        let authority =
            SlotAuthority::from_root_hex(&seed).map_err(|denied| anyhow!(denied.to_string()))?;
        let feed_json = arg(args, "--feed").unwrap_or_else(|| "{}".to_string());
        let metrics = FeedMetrics::from_json(&feed_json)?;
        let feed = FeedEncoder::new().encode(&metrics).phases;
        let peer = match arg(args, "--peer") {
            Some(text) => Some(
                text.trim()
                    .parse::<EndpointId>()
                    .with_context(|| format!("parse --peer {text}"))?,
            ),
            None => None,
        };
        Ok(Self {
            node_id: arg(args, "--node-id").unwrap_or_else(|| "nodeA".to_string()),
            from_node: arg(args, "--from-node").unwrap_or_else(|| "nodeA".to_string()),
            gen: arg_u64(args, "--gen", 1),
            now: arg_u64(args, "--now", 5_000),
            role,
            digest,
            authority,
            rogue: SlotAuthority::new(),
            feed,
            peer,
        })
    }
}

fn emit(value: Value) {
    println!("{value}");
    use std::io::Write as _;
    let _ = std::io::stdout().flush();
}

pub fn run(args: &[String]) -> Result<()> {
    let runtime = tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .build()
        .context("tokio runtime")?;
    runtime.block_on(run_async(args))
}

async fn run_async(args: &[String]) -> Result<()> {
    let _ = rustls::crypto::aws_lc_rs::default_provider().install_default();
    let cfg = Config::from_args(args)?;
    let endpoint = Endpoint::bind(presets::N0).await.context("bind iroh")?;
    let (gossip, router) = net::spawn(endpoint.clone())
        .await
        .map_err(|err| anyhow!("gossip spawn: {err}"))?;
    emit(json!({
        "event": "ready",
        "role": cfg.role,
        "node_id": cfg.node_id,
        "endpoint_id": endpoint.id().to_string(),
        "pid": std::process::id(),
    }));

    let (tx, rx) = tokio::sync::mpsc::channel::<String>(16);
    tokio::task::spawn_blocking(move || {
        use std::io::BufRead as _;
        let stdin = std::io::stdin();
        for line in stdin.lock().lines() {
            let Ok(line) = line else { break };
            let line = line.trim().to_string();
            if line.is_empty() {
                continue;
            }
            if tx.blocking_send(line).is_err() {
                break;
            }
        }
    });

    let result = if cfg.role == "a" {
        run_sender(&cfg, &gossip, rx).await
    } else {
        run_receiver(&cfg, &gossip, rx).await
    };

    let _ = gossip.shutdown().await;
    let _ = router.shutdown().await;
    result
}

async fn join_topic(
    gossip: &iroh_gossip::Gossip,
    cfg: &Config,
    gen: u64,
    peers: Vec<EndpointId>,
) -> Result<Slot> {
    let topic = topic_for_slot(&cfg.digest, gen);
    let mut topic = gossip
        .subscribe(TopicId::from_bytes(topic), peers)
        .await
        .map_err(|err| anyhow!("subscribe gen {gen}: {err}"))?;
    match tokio::time::timeout(JOIN_TIMEOUT, topic.joined()).await {
        Ok(Ok(())) => {}
        Ok(Err(err)) => bail!("join gen {gen}: {err}"),
        Err(_) => bail!("join gen {gen}: timed out after {:?}", JOIN_TIMEOUT),
    }
    let (sender, receiver) = topic.split();
    emit(json!({
        "event": "joined",
        "role": cfg.role,
        "gen": gen,
        "topic": hex(&topic_for_slot(&cfg.digest, gen)),
    }));
    Ok(Slot { sender, receiver })
}

fn hex(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push_str(&format!("{byte:02x}"));
    }
    out
}

fn build_envelope(cfg: &Config, gen: u64, kind: &str) -> Result<Envelope> {
    let commutator = ChiralCommutator::with_dim(DEFAULT_DIM, &cfg.digest);
    let qf = commutator.qfhrr();
    let k = qf.from_seed(&format!("epoch:{gen}:{}", cfg.from_node));
    let w = qf.from_seed(WEIGHTS_SEED);
    let chiral = commutator.message_128(&k, &w, &cfg.feed);
    let (token, envelope_gen) = match kind {
        // Valid at B's clock (now = 5000): issued at 4900, TTL 600.
        "valid" => (cfg.authority.issue(&cfg.from_node, gen, 600, 4_900), gen),
        // Signature from another root: B must reject it.
        "forged" => (cfg.rogue.issue(&cfg.from_node, gen, 600, 4_900), gen),
        // Expired: 1000 + 600 < 5000.
        "expired" => (cfg.authority.issue(&cfg.from_node, gen, 600, 1_000), gen),
        // A record from the previous epoch travels on the current topic.
        "stale" => {
            let old = gen.saturating_sub(1);
            (cfg.authority.issue(&cfg.from_node, old, 600, 4_900), old)
        }
        other => bail!("unknown send kind {other}"),
    };
    let token = token.map_err(|denied| anyhow!(denied.to_string()))?;
    Ok(Envelope::new(
        cfg.from_node.clone(),
        envelope_gen,
        cfg.digest,
        1.0,
        token,
        chiral,
    ))
}

async fn run_sender(
    cfg: &Config,
    gossip: &iroh_gossip::Gossip,
    mut rx: tokio::sync::mpsc::Receiver<String>,
) -> Result<()> {
    let mut slots: BTreeMap<u64, Slot> = BTreeMap::new();
    while let Some(line) = rx.recv().await {
        let mut parts = line.split_whitespace();
        match parts.next() {
            Some("join") => {
                let gen: u64 = parts
                    .next()
                    .ok_or_else(|| anyhow!("join needs a generation"))?
                    .parse()
                    .context("join gen")?;
                // No bootstrap on the first join: the receiver dials us. After a
                // rotation the receiver is already on the new topic, so its
                // endpoint is passed as the bootstrap for `gen + 1`.
                let peers: Vec<EndpointId> = match parts.next() {
                    Some(text) => vec![text
                        .parse::<EndpointId>()
                        .with_context(|| format!("parse join peer {text}"))?],
                    None => Vec::new(),
                };
                let slot = join_topic(gossip, cfg, gen, peers).await?;
                slots.insert(gen, slot);
            }
            Some("send") => {
                let gen: u64 = parts
                    .next()
                    .ok_or_else(|| anyhow!("send needs a generation"))?
                    .parse()
                    .context("send gen")?;
                let kind = parts.next().unwrap_or("valid");
                let envelope = build_envelope(cfg, gen, kind)?;
                let slot = slots
                    .get_mut(&gen)
                    .ok_or_else(|| anyhow!("send on a topic that is not joined: gen {gen}"))?;
                let wire = envelope.encode();
                slot.sender
                    .broadcast(wire.clone().into())
                    .await
                    .map_err(|err| anyhow!("broadcast gen {gen}: {err}"))?;
                emit(json!({
                    "event": "sent",
                    "role": cfg.role,
                    "kind": kind,
                    "gen": gen,
                    "envelope_bytes": wire.len(),
                }));
            }
            Some("quit") | None => break,
            Some(other) => emit(json!({"event": "ignored", "command": other})),
        }
    }
    Ok(())
}

/// One `Received` message, checked by process B.
struct Verdict {
    accepted: bool,
    reason: &'static str,
    feed_match: bool,
}

fn judge(cfg: &Config, envelope: &Envelope, expected_gen: u64, registry: &RevocationRegistry) -> Verdict {
    if envelope.gen != expected_gen {
        return Verdict {
            accepted: false,
            reason: "stale_gen",
            feed_match: false,
        };
    }
    if envelope.pcd_digest != cfg.digest {
        return Verdict {
            accepted: false,
            reason: "casimir_digest",
            feed_match: false,
        };
    }
    if registry.is_revoked(envelope.gen) {
        return Verdict {
            accepted: false,
            reason: "revoked",
            feed_match: false,
        };
    }
    if envelope.node_id != cfg.from_node {
        return Verdict {
            accepted: false,
            reason: "foreign_node",
            feed_match: false,
        };
    }
    if cfg
        .authority
        .verify(
            &envelope.biscuit,
            &envelope.node_id,
            envelope.gen,
            cfg.now,
            registry,
        )
        .is_err()
    {
        return Verdict {
            accepted: false,
            reason: "biscuit",
            feed_match: false,
        };
    }
    // The 128-byte message still carries the feed axis `F`.
    let commutator = ChiralCommutator::with_dim(DEFAULT_DIM, &cfg.digest);
    let qf = commutator.qfhrr();
    let k = qf.from_seed(&format!("epoch:{}:{}", envelope.gen, cfg.from_node));
    let w = qf.from_seed(WEIGHTS_SEED);
    let state = unpack(&envelope.chiral, DEFAULT_DIM);
    let extracted = commutator.extract_axis2(&state, &k, &w);
    let feed_match = extracted == cfg.feed;
    if !feed_match {
        return Verdict {
            accepted: false,
            reason: "chiral_feed",
            feed_match: false,
        };
    }
    Verdict {
        accepted: true,
        reason: "ok",
        feed_match,
    }
}

async fn next_event(slot: &mut Option<Slot>) -> Option<iroh_gossip::Event> {
    match slot {
        Some(slot) => match slot.receiver.next().await {
            Some(Ok(event)) => Some(event),
            _ => None,
        },
        None => std::future::pending().await,
    }
}

async fn run_receiver(
    cfg: &Config,
    gossip: &iroh_gossip::Gossip,
    mut rx: tokio::sync::mpsc::Receiver<String>,
) -> Result<()> {
    let mut slot: Option<Slot> = None;
    let mut expected_gen = cfg.gen;
    let mut registry = RevocationRegistry::new();
    let mut policy = SilencePolicy::new();

    // Join the first generation right away, so the sender can reach us.
    let peers: Vec<EndpointId> = cfg.peer.iter().cloned().collect();
    slot = Some(join_topic(gossip, cfg, expected_gen, peers).await?);

    loop {
        tokio::select! {
            line = rx.recv() => {
                let Some(line) = line else { break };
                let mut parts = line.split_whitespace();
                match parts.next() {
                    Some("join") => {
                        let gen: u64 = parts
                            .next()
                            .ok_or_else(|| anyhow!("join needs a generation"))?
                            .parse()
                            .context("join gen")?;
                        // Dropping both halves leaves the old topic: no replay
                        // from `gen` can reach this process any more.
                        drop(slot.take());
                        let peers: Vec<EndpointId> = cfg.peer.iter().cloned().collect();
                        slot = Some(join_topic(gossip, cfg, gen, peers).await?);
                        if gen > expected_gen {
                            registry.revoke(expected_gen);
                        }
                        expected_gen = gen;
                        emit(json!({"event": "rotated", "gen": gen, "revoked": gen.saturating_sub(1)}));
                    }
                    Some("quit") | None => break,
                    Some(other) => emit(json!({"event": "ignored", "command": other})),
                }
            }
            event = next_event(&mut slot) => {
                let Some(event) = event else {
                    slot = None;
                    continue;
                };
                match event {
                    iroh_gossip::Event::Received(message) => {
                        match Envelope::decode(&message.content) {
                            Ok(envelope) => {
                                let verdict = judge(cfg, &envelope, expected_gen, &registry);
                                let admitted = policy.admit(&envelope, expected_gen);
                                emit(json!({
                                    "event": "received",
                                    "role": cfg.role,
                                    "from": envelope.node_id,
                                    "gen": envelope.gen,
                                    "expected_gen": expected_gen,
                                    "accepted": verdict.accepted,
                                    "reason": verdict.reason,
                                    "feed_match": verdict.feed_match,
                                    "chiral_bytes": envelope.chiral.len(),
                                    "biscuit_bytes": envelope.biscuit.len(),
                                    "admitted": admitted,
                                }));
                            }
                            Err(err) => emit(json!({
                                "event": "received",
                                "role": cfg.role,
                                "accepted": false,
                                "reason": format!("decode: {err}"),
                            })),
                        }
                    }
                    iroh_gossip::Event::NeighborUp(peer) => emit(json!({
                        "event": "neighbor_up", "peer": peer.to_string(),
                    })),
                    iroh_gossip::Event::NeighborDown(peer) => emit(json!({
                        "event": "neighbor_down", "peer": peer.to_string(),
                    })),
                    _ => {}
                }
            }
        }
    }
    Ok(())
}
