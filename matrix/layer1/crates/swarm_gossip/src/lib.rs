//! Serverless P2P swarm for Layer 1 over `iroh-gossip` 0.103 (shared `iroh` 1.x).
//!
//! Three parts:
//! * [`Envelope`] — the compact wire record: `node_id`, `gen`, `pcd_digest`,
//!   `prediction_error`, a Biscuit token and the 128-byte chiral message.
//!   Encoding is hand-rolled and fixed, so a peer on another runtime can read it.
//! * [`SilencePolicy`] — Proof of Silence: a healthy node keeps the topic empty.
//!   It writes only when the bifurcation valve opens or a neighbour asks.
//! * [`net`] — `Gossip::builder().spawn(endpoint)` plus a `Router` on
//!   `iroh_gossip::ALPN`; one topic per `(pcd_digest, gen)` slot.

use std::collections::BTreeSet;

/// Wire magic and version of a chiral packet.
pub const MAGIC: [u8; 4] = *b"L1G1";
/// Protocol name, used for the topic derivation.
pub const TOPIC_PROTO: &[u8] = b"layer1/swarm-gossip/1";
/// Bytes of the chiral commutator payload.
pub const CHIRAL_BYTES: usize = 128;

/// One swarm record.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Envelope {
    pub node_id: String,
    pub gen: u64,
    pub pcd_digest: [u8; 32],
    /// Prediction error in milli-units: an integer, never a raw float.
    pub prediction_error_milli: i32,
    pub biscuit: Vec<u8>,
    pub chiral: [u8; CHIRAL_BYTES],
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EnvelopeError {
    TooShort,
    BadMagic,
    BadField(&'static str),
}

impl std::fmt::Display for EnvelopeError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            EnvelopeError::TooShort => write!(f, "envelope: too short"),
            EnvelopeError::BadMagic => write!(f, "envelope: bad magic"),
            EnvelopeError::BadField(name) => write!(f, "envelope: bad field {name}"),
        }
    }
}

impl std::error::Error for EnvelopeError {}

impl Envelope {
    #[allow(clippy::too_many_arguments)]
    pub fn new(
        node_id: impl Into<String>,
        gen: u64,
        pcd_digest: [u8; 32],
        prediction_error: f32,
        biscuit: Vec<u8>,
        chiral: [u8; CHIRAL_BYTES],
    ) -> Self {
        let milli = if prediction_error.is_finite() {
            (prediction_error.clamp(-1000.0, 1000.0) * 1000.0) as i32
        } else {
            0
        };
        Self {
            node_id: node_id.into(),
            gen,
            pcd_digest,
            prediction_error_milli: milli,
            biscuit,
            chiral,
        }
    }

    pub fn prediction_error(&self) -> f32 {
        self.prediction_error_milli as f32 / 1000.0
    }

    /// `MAGIC | id_len:u8 | id | gen:u64 | digest:32 | error:i32 | tok_len:u16 | tok | chiral:128`.
    pub fn encode(&self) -> Vec<u8> {
        let mut out = Vec::with_capacity(4 + 1 + self.node_id.len() + 8 + 32 + 4 + 2 + self.biscuit.len() + CHIRAL_BYTES);
        out.extend_from_slice(&MAGIC);
        out.push(self.node_id.len().min(255) as u8);
        out.extend_from_slice(&self.node_id.as_bytes()[..self.node_id.len().min(255)]);
        out.extend_from_slice(&self.gen.to_be_bytes());
        out.extend_from_slice(&self.pcd_digest);
        out.extend_from_slice(&self.prediction_error_milli.to_be_bytes());
        let token_len = self.biscuit.len().min(u16::MAX as usize) as u16;
        out.extend_from_slice(&token_len.to_be_bytes());
        out.extend_from_slice(&self.biscuit[..token_len as usize]);
        out.extend_from_slice(&self.chiral);
        out
    }

    pub fn decode(bytes: &[u8]) -> Result<Self, EnvelopeError> {
        let mut at = 0usize;
        let take = |at: &mut usize, count: usize| -> Result<&[u8], EnvelopeError> {
            let end = at.checked_add(count).ok_or(EnvelopeError::TooShort)?;
            let slice = bytes.get(*at..end).ok_or(EnvelopeError::TooShort)?;
            *at = end;
            Ok(slice)
        };
        if take(&mut at, 4)? != MAGIC {
            return Err(EnvelopeError::BadMagic);
        }
        let id_len = take(&mut at, 1)?[0] as usize;
        let node_id = String::from_utf8(take(&mut at, id_len)?.to_vec())
            .map_err(|_| EnvelopeError::BadField("node_id"))?;
        let mut gen_bytes = [0u8; 8];
        gen_bytes.copy_from_slice(take(&mut at, 8)?);
        let gen = u64::from_be_bytes(gen_bytes);
        let mut pcd_digest = [0u8; 32];
        pcd_digest.copy_from_slice(take(&mut at, 32)?);
        let mut error_bytes = [0u8; 4];
        error_bytes.copy_from_slice(take(&mut at, 4)?);
        let prediction_error_milli = i32::from_be_bytes(error_bytes);
        let mut token_len_bytes = [0u8; 2];
        token_len_bytes.copy_from_slice(take(&mut at, 2)?);
        let token_len = u16::from_be_bytes(token_len_bytes) as usize;
        let biscuit = take(&mut at, token_len)?.to_vec();
        let mut chiral = [0u8; CHIRAL_BYTES];
        chiral.copy_from_slice(take(&mut at, CHIRAL_BYTES)?);
        if at != bytes.len() {
            return Err(EnvelopeError::BadField("trailing bytes"));
        }
        Ok(Self {
            node_id,
            gen,
            pcd_digest,
            prediction_error_milli,
            biscuit,
            chiral,
        })
    }

    /// A record from an older generation belongs to a rotated phase space.
    pub fn is_stale(&self, current_gen: u64) -> bool {
        self.gen < current_gen
    }
}

/// One topic per slot. `gen -> gen+1` gives a new topic, so a replay lands in
/// a room nobody listens to.
pub fn topic_for_slot(pcd_digest: &[u8; 32], gen: u64) -> [u8; 32] {
    let mut hasher = blake3::Hasher::new();
    hasher.update(TOPIC_PROTO);
    hasher.update(pcd_digest);
    hasher.update(&gen.to_be_bytes());
    *hasher.finalize().as_bytes()
}

/// What the swarm should do on this tick.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Emit {
    /// Proof of Silence: write nothing to the topic.
    StaySilent,
    /// The bifurcation valve opened: publish the envelope.
    Bifurcation,
    /// A neighbour asked: answer, even without a bifurcation.
    NeighborReply,
}

/// Silence rule plus replay filter.
#[derive(Debug, Clone, Default)]
pub struct SilencePolicy {
    seen: BTreeSet<(String, u64)>,
}

impl SilencePolicy {
    pub fn new() -> Self {
        Self::default()
    }

    /// Healthy and unasked -> silent. A mismatch alone is not enough to talk.
    pub fn decide(&self, feed_mismatch: bool, bifurcation: bool, neighbor_request: bool) -> Emit {
        if bifurcation && feed_mismatch {
            Emit::Bifurcation
        } else if neighbor_request {
            Emit::NeighborReply
        } else {
            Emit::StaySilent
        }
    }

    /// Accept a record once: not stale, not seen before.
    pub fn admit(&mut self, envelope: &Envelope, current_gen: u64) -> bool {
        if envelope.is_stale(current_gen) {
            return false;
        }
        self.seen.insert((envelope.node_id.clone(), envelope.gen))
    }

    pub fn seen_count(&self) -> usize {
        self.seen.len()
    }
}

/// iroh-gossip wiring over iroh 1.x.
pub mod net {
    use iroh::protocol::Router;
    use iroh::{Endpoint, EndpointId};
    use iroh_gossip::{Gossip, GossipReceiver, GossipSender, TopicId};

    /// Spawn the gossip actor and its router on one endpoint.
    pub async fn spawn(endpoint: Endpoint) -> Result<(Gossip, Router), String> {
        let gossip = Gossip::builder().spawn(endpoint.clone());
        let router = Router::builder(endpoint)
            .accept(iroh_gossip::ALPN, gossip.clone())
            .spawn();
        Ok((gossip, router))
    }

    /// Join a slot topic with bootstrap peers.
    pub async fn join(
        gossip: &Gossip,
        topic: [u8; 32],
        peers: Vec<EndpointId>,
    ) -> Result<(GossipSender, GossipReceiver), String> {
        let subscriber = gossip
            .subscribe(TopicId::from_bytes(topic), peers)
            .await
            .map_err(|err| format!("subscribe: {err}"))?;
        Ok(subscriber.split())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn envelope(gen: u64) -> Envelope {
        let mut chiral = [0u8; CHIRAL_BYTES];
        for (index, byte) in chiral.iter_mut().enumerate() {
            *byte = (index as u8).wrapping_mul(7) ^ gen as u8;
        }
        Envelope::new("node-01", gen, [9u8; 32], 0.75, vec![1, 2, 3, 4], chiral)
    }

    #[test]
    fn envelope_roundtrips_and_rejects_junk() {
        let original = envelope(4);
        let bytes = original.encode();
        assert_eq!(Envelope::decode(&bytes).unwrap(), original);
        assert_eq!(Envelope::decode(&bytes).unwrap().prediction_error(), 0.75);
        assert_eq!(Envelope::decode(b"L1G1").unwrap_err(), EnvelopeError::TooShort);
        assert_eq!(Envelope::decode(b"XXXX").unwrap_err(), EnvelopeError::BadMagic);
        let mut truncated = bytes.clone();
        truncated.truncate(bytes.len() - 1);
        assert!(Envelope::decode(&truncated).is_err());
    }

    #[test]
    fn proof_of_silence_keeps_a_healthy_node_quiet() {
        let policy = SilencePolicy::new();
        assert_eq!(policy.decide(false, false, false), Emit::StaySilent);
        // A mismatch without an opened valve is still silence.
        assert_eq!(policy.decide(true, false, false), Emit::StaySilent);
        assert_eq!(policy.decide(true, true, false), Emit::Bifurcation);
        assert_eq!(policy.decide(false, false, true), Emit::NeighborReply);
    }

    #[test]
    fn topic_rotates_per_generation_and_replays_are_dropped() {
        let digest = [3u8; 32];
        assert_ne!(topic_for_slot(&digest, 1), topic_for_slot(&digest, 2));
        assert_eq!(topic_for_slot(&digest, 2), topic_for_slot(&digest, 2));

        let mut policy = SilencePolicy::new();
        assert!(policy.admit(&envelope(2), 2));
        assert!(!policy.admit(&envelope(2), 2), "duplicate must be dropped");
        assert!(!policy.admit(&envelope(1), 2), "stale generation must be dropped");
        assert!(policy.admit(&envelope(3), 2));
        assert_eq!(policy.seen_count(), 2);
    }

    #[tokio::test]
    async fn gossip_loopback_carries_one_envelope() {
        use iroh::endpoint::presets;
        use iroh::Endpoint;
        use tokio_stream::StreamExt as _;

        let _ = rustls::crypto::aws_lc_rs::default_provider().install_default();
        let timeout = std::time::Duration::from_secs(60);
        let endpoint_a = Endpoint::bind(presets::N0).await.expect("bind a");
        let endpoint_b = Endpoint::bind(presets::N0).await.expect("bind b");
        let (gossip_a, router_a) = net::spawn(endpoint_a.clone()).await.expect("spawn a");
        let (gossip_b, router_b) = net::spawn(endpoint_b.clone()).await.expect("spawn b");

        let topic = topic_for_slot(&[5u8; 32], 2);
        let (sender_a, mut receiver_a) = net::join(&gossip_a, topic, vec![endpoint_b.id()])
            .await
            .expect("join a");
        let (_sender_b, mut receiver_b) = net::join(&gossip_b, topic, vec![endpoint_a.id()])
            .await
            .expect("join b");

        let _ = tokio::time::timeout(timeout, receiver_a.joined()).await;
        let _ = tokio::time::timeout(timeout, receiver_b.joined()).await;

        let sent = envelope(2);
        let expected = sent.clone();
        sender_a
            .broadcast(sent.encode().into())
            .await
            .expect("broadcast");

        let event = tokio::time::timeout(timeout, receiver_b.next())
            .await
            .expect("receive timeout")
            .expect("stream ended")
            .expect("event error");
        match event {
            iroh_gossip::Event::Received(message) => {
                let decoded = Envelope::decode(&message.content).expect("decode");
                assert_eq!(decoded, expected);
            }
            other => panic!("unexpected gossip event: {other:?}"),
        }

        let _ = router_a.shutdown().await;
        let _ = router_b.shutdown().await;
    }
}
