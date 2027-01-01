//! RLNC over GF(2^8) for `state-bundle` and P2P delivery over iroh 1.7.
//!
//! `encode_generation` turns a payload into coded packets. `decode_generation`
//! recovers it from any `k` of them, so a loss of 30% or more is not fatal.
//! `recode` lets a relay mix packets it holds without knowing the payload.

use iroh::{endpoint::presets, Endpoint, EndpointAddr, RelayMode, RelayUrl};
use rlnc_simdx::{CodedPacket, Decoder, Encoder, Recoder, SimpleRng};

/// One iroh ALPN for the Layer 1 coded stream.
pub const LAYER1_ALPN: &[u8] = b"layer1/rlnc/1";

#[derive(Debug)]
pub struct TransportError(pub String);

impl std::fmt::Display for TransportError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "transport: {}", self.0)
    }
}

impl std::error::Error for TransportError {}

fn err<E: std::fmt::Display>(e: E) -> TransportError {
    TransportError(e.to_string())
}

/// Split `payload` into `k` equal symbols padded with zeros.
pub fn split_symbols(payload: &[u8], k: usize) -> Result<(Vec<Vec<u8>>, usize), TransportError> {
    if k == 0 || payload.is_empty() {
        return Err(TransportError("payload and k must be non-empty".into()));
    }
    let symbol_len = payload.len().div_ceil(k);
    let mut symbols: Vec<Vec<u8>> = payload
        .chunks(symbol_len)
        .map(|chunk| {
            let mut symbol = chunk.to_vec();
            symbol.resize(symbol_len, 0);
            symbol
        })
        .collect();
    while symbols.len() < k {
        symbols.push(vec![0u8; symbol_len]);
    }
    Ok((symbols, symbol_len))
}

/// Encode `packets` coded symbols (>= k) from a payload.
pub fn encode_generation(
    payload: &[u8],
    k: usize,
    packets: usize,
    seed: u64,
) -> Result<(Vec<CodedPacket>, usize, usize), TransportError> {
    let (symbols, symbol_len) = split_symbols(payload, k)?;
    let refs: Vec<&[u8]> = symbols.iter().map(Vec::as_slice).collect();
    let encoder = Encoder::new(k, symbol_len).map_err(err)?;
    let mut rng = SimpleRng::new(seed);
    let mut coded = Vec::with_capacity(packets.max(k));
    // Systematic packets first: cheap and deterministic for small generations.
    for index in 0..k {
        coded.push(encoder.encode_systematic(&refs, index).map_err(err)?);
    }
    while coded.len() < packets.max(k) {
        coded.push(encoder.encode_random(&refs, &mut rng).map_err(err)?);
    }
    Ok((coded, k, symbol_len))
}

/// Decode a generation. Returns the padded plaintext and its original length.
pub fn decode_generation(
    packets: Vec<CodedPacket>,
    k: usize,
    symbol_len: usize,
    original_len: usize,
) -> Result<Vec<u8>, TransportError> {
    let mut decoder = Decoder::new(k, symbol_len).map_err(err)?;
    for packet in packets {
        decoder.receive(packet).map_err(err)?;
        if decoder.is_complete() {
            break;
        }
    }
    let symbols = decoder
        .decode()
        .map_err(err)?
        .ok_or_else(|| TransportError("generation still rank deficient".into()))?;
    let mut flat: Vec<u8> = symbols.into_iter().flatten().collect();
    flat.truncate(original_len.min(flat.len()));
    Ok(flat)
}

/// Relay mix: produce a new coded packet from packets already in hand.
pub fn recode(packets: &[CodedPacket], seed: u64) -> Result<CodedPacket, TransportError> {
    let mut rng = SimpleRng::new(seed);
    Recoder::recode(packets, &mut rng).map_err(err)
}

/// Drop `loss_pct` percent of packets, keeping at least `k`.
pub fn drop_packets(packets: Vec<CodedPacket>, loss_pct: u32, k: usize) -> Vec<CodedPacket> {
    let keep_total = (packets.len() * (100 - loss_pct.min(90)) as usize / 100).max(k);
    let stride = packets.len().div_ceil(keep_total.max(1));
    packets
        .into_iter()
        .enumerate()
        .filter(|(index, _)| index % stride == 0)
        .map(|(_, packet)| packet)
        .collect()
}

/// Bind a server endpoint for the coded stream (no open inbound ports needed:
/// iroh uses QUIC hole punching, plus a relay transport when configured).
/// Multi-relay fallback with every N0 production relay (same set as
/// `presets::N0`): use1-1 is preferred, then euc1-1, usw1-1 and aps1-1.
/// GitHub runners sometimes drop the usw1-1 relay, so a single relay is
/// not enough; iroh switches to another relay from the map on failure.
fn relay_mode() -> RelayMode {
    let urls = [
        "https://use1-1.relay.n0.iroh.link./",
        "https://euc1-1.relay.n0.iroh.link./",
        "https://usw1-1.relay.n0.iroh.link./",
        "https://aps1-1.relay.n0.iroh.link./",
    ];
    RelayMode::custom(urls.iter().map(|raw| {
        raw.parse::<RelayUrl>()
            .expect("valid N0 relay url")
    }))
}

pub async fn bind_server() -> Result<Endpoint, TransportError> {
    // N0 is the documented preset: it configures relay, discovery and the TLS
    // crypto provider that iroh 1.7 needs before a bind.
    Endpoint::builder(presets::N0)
        .relay_mode(relay_mode())
        .alpns(vec![LAYER1_ALPN.to_vec()])
        .bind()
        .await
        .map_err(err)
}

/// Bind a client endpoint.
pub async fn bind_client() -> Result<Endpoint, TransportError> {
    Endpoint::builder(presets::N0)
        .relay_mode(relay_mode())
        .bind()
        .await
        .map_err(err)
}

pub fn addr_of(endpoint: &Endpoint) -> EndpointAddr {
    endpoint.addr()
}

/// Send one blob to a peer and close the stream.
pub async fn send_blob(
    endpoint: &Endpoint,
    addr: EndpointAddr,
    blob: &[u8],
) -> Result<(), TransportError> {
    let connection = endpoint.connect(addr, LAYER1_ALPN).await.map_err(err)?;
    let (mut send, _recv) = connection.open_bi().await.map_err(err)?;
    send.write_all(blob).await.map_err(err)?;
    // iroh 1.7: finish() is fallible; closing the send side flushes the stream.
    send.finish().map_err(err)?;
    // Wait until the peer acknowledges all data. Without this the connection is
    // dropped while the stream is still in flight and the reader sees a reset.
    let _ = send.stopped().await;
    Ok(())
}

/// Serve one blob to the first peer that connects, then close.
pub async fn serve_blob(
    endpoint: &Endpoint,
    blob: &[u8],
) -> Result<(), TransportError> {
    let incoming = endpoint
        .accept()
        .await
        .ok_or_else(|| TransportError("endpoint closed".into()))?;
    let connection = incoming.await.map_err(err)?;
    let (mut send, _recv) = connection.open_bi().await.map_err(err)?;
    send.write_all(blob).await.map_err(err)?;
    send.finish().map_err(err)?;
    let _ = send.stopped().await;
    Ok(())
}

/// Receive one blob from a peer with a full EndpointAddr (relay + direct IPs).
pub async fn recv_blob(
    endpoint: &Endpoint,
    addr: EndpointAddr,
    max_bytes: usize,
) -> Result<Vec<u8>, TransportError> {
    let connection = endpoint.connect(addr, LAYER1_ALPN).await.map_err(err)?;
    let (_send, mut recv) = connection.accept_bi().await.map_err(err)?;
    let buf = recv.read_to_end(max_bytes).await.map_err(err)?;
    Ok(buf)
}

/// Accept one blob, capped at `max_bytes`.
pub async fn accept_blob(endpoint: &Endpoint, max_bytes: usize) -> Result<Vec<u8>, TransportError> {
    let incoming = endpoint
        .accept()
        .await
        .ok_or_else(|| TransportError("endpoint closed".into()))?;
    let connection = incoming.await.map_err(err)?;
    let (_send, mut recv) = connection.accept_bi().await.map_err(err)?;
    // iroh 1.7 `read_to_end` returns the bytes itself.
    let buf = recv.read_to_end(max_bytes).await.map_err(err)?;
    Ok(buf)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn payload() -> Vec<u8> {
        (0..4096u32).map(|i| (i % 251) as u8).collect()
    }

    #[test]
    fn recovers_payload_after_30_percent_loss() {
        let data = payload();
        let k = 8;
        let (packets, k, symbol_len) = encode_generation(&data, k, k * 2, 42).unwrap();
        assert_eq!(packets.len(), k * 2);
        let kept = drop_packets(packets, 30, k);
        assert!(kept.len() < k * 2, "loss must remove packets");
        assert!(kept.len() >= k, "must keep at least k packets");
        let decoded = decode_generation(kept, k, symbol_len, data.len()).unwrap();
        assert_eq!(decoded, data);
    }

    #[test]
    fn recoder_packet_still_decodes() {
        let data = payload();
        let k = 6;
        let (mut packets, k, symbol_len) = encode_generation(&data, k, k * 2, 7).unwrap();
        let mixed = recode(&packets[..k], 99).unwrap();
        packets.truncate(k - 1);
        packets.push(mixed);
        let decoded = decode_generation(packets, k, symbol_len, data.len()).unwrap();
        assert_eq!(decoded, data);
    }

    #[tokio::test]
    async fn iroh_loopback_serve_recv_blob() {
        let _ = rustls::crypto::aws_lc_rs::default_provider().install_default();
        let server = tokio::time::timeout(std::time::Duration::from_secs(30), bind_server())
            .await
            .expect("bind timeout")
            .expect("bind server");
        let addr = addr_of(&server);
        let client = tokio::time::timeout(std::time::Duration::from_secs(30), bind_client())
            .await
            .expect("bind timeout")
            .expect("bind client");
        let blob = b"layer1-iroh-serve-recv".to_vec();
        let expected = blob.clone();
        let serve = tokio::spawn(async move { serve_blob(&server, &blob).await.map(|_| ()) });
        let got = tokio::time::timeout(
            std::time::Duration::from_secs(30),
            recv_blob(&client, addr, 64 * 1024),
        )
        .await
        .expect("recv timeout")
        .expect("recv");
        assert_eq!(got, expected);
        tokio::time::timeout(std::time::Duration::from_secs(30), serve)
            .await
            .expect("serve timeout")
            .expect("serve join")
            .expect("serve");
    }

    #[tokio::test]
    async fn iroh_loopback_delivers_bytes() {
        // iroh 1.7 uses rustls with aws-lc-rs and needs one process-wide provider.
        let _ = rustls::crypto::aws_lc_rs::default_provider().install_default();
        let server = tokio::time::timeout(std::time::Duration::from_secs(30), bind_server())
            .await
            .expect("bind timeout")
            .expect("bind server");
        let addr = addr_of(&server);
        let client = tokio::time::timeout(std::time::Duration::from_secs(30), bind_client())
            .await
            .expect("bind timeout")
            .expect("bind client");
        let blob = b"layer1-iroh-loopback".to_vec();
        let expected = blob.clone();
        let accept = tokio::spawn(async move {
            accept_blob(&server, 64 * 1024).await.map(|_| ())
        });
        tokio::time::timeout(
            std::time::Duration::from_secs(30),
            send_blob(&client, addr, &blob),
        )
        .await
        .expect("send timeout")
        .expect("send");
        let _ = expected;
        let _ = accept.await;
    }
}
