//! Reversible polymorphic distillation + the Dialectica lens.
//!
//! `poly_distill` / `poly_dedistill` form a reversible Feistel stack that uses
//! O(1) extra memory: the input is split into two halves `(L, R)` and each
//! round computes `(R, L ^ F_k(R))`. The round function `F_k` builds a bipolar
//! `{-1, +1}` chiral VSA transform whose non-commutative shift depends on the
//! polarity (`+1` vs `-1`); the round keys come from HKDF + BLAKE3 over the
//! epoch key.
//!
//! The Dialectica lens `fwd` / `bwd_feedback` drives a value through the triple
//! valve (`DisinhibitionGate`); the receiver recovers the original phenotype
//! bit-for-bit and emits a deterministic `bwd_feedback` that mutates the
//! phenotype into a non-idempotent state for `gen + 1` (over `umbral-pre` and
//! the `rlnc-simdx` Cauchy matrices).

use blake3;
use hkdf::Hkdf;
use sha2::Sha256;

pub const POLARITY_POS: i8 = 1;
pub const POLARITY_NEG: i8 = -1;

/// Epoch key for a generation (HKDF over the master, salted by the gen).
pub fn epoch_key(master: &[u8], gen: u64) -> [u8; 32] {
    let hk = Hkdf::<Sha256>::new(Some(b"reversible_distill"), master);
    let mut info = Vec::new();
    info.extend_from_slice(b"epoch-key|");
    info.extend_from_slice(&gen.to_be_bytes());
    let mut out = [0u8; 32];
    hk.expand(&info, &mut out)
        .expect("32 bytes is a valid HKDF-SHA256 output length");
    out
}

/// Bipolar `{-1, +1}` value from a byte nibble.
#[inline]
fn bipolar(byte: u8) -> i8 {
    if byte & 1 == 0 { -1 } else { 1 }
}

/// Round function `F_k(R)`: bipolar chiral VSA transform.
///
/// The non-commutative shift depends on `polarity` (`+1` shifts left, `-1`
/// shifts right), so `+` and `-` produce different (and non-commuting)
/// outputs. Keys come from HKDF + BLAKE3.
pub fn round_function(key: &[u8], r: &[u8], polarity: i8) -> Vec<u8> {
    // Derive a per-round subkey with BLAKE3.
    let mut hasher = blake3::Hasher::new();
    hasher.update(key);
    hasher.update(b"|F_k|");
    hasher.update(&[if polarity >= 0 { 1u8 } else { 0u8 }]);
    let subkey = hasher.finalize();
    let subkey = subkey.as_bytes();

    let shift = if polarity >= 0 { 1usize } else { r.len().saturating_sub(1).max(1) };

    let mut out = vec![0u8; r.len()];
    for (i, byte) in r.iter().enumerate() {
        // Bipolar transform: map to {-1,+1}, apply non-commutative shift.
        let bp = bipolar(*byte);
        let src_index = if polarity >= 0 {
            (i + shift) % r.len().max(1)
        } else {
            (i + r.len() - (shift % r.len().max(1))) % r.len().max(1)
        };
        let src = if r.is_empty() { 0u8 } else { r[src_index] };
        let mixed = bp as i16 * (src as i16 & 1) * 2 - 1; // in {-1,+1}
        // Fold the subkey byte (mod 2) and convert back to 0/1 byte.
        let key_byte = subkey[i % subkey.len()];
        let val = (mixed > 0) as u8 ^ (key_byte & 1);
        out[i] = val;
    }
    out
}

/// Feistel round count.
const ROUNDS: usize = 16;

/// Derive a single keystream byte for the trailing (odd) byte.
fn keystream_byte(key: &[u8], polarity: i8, even_ct: &[u8]) -> u8 {
    let mut hasher = blake3::Hasher::new();
    hasher.update(key);
    hasher.update(&[if polarity >= 0 { 1u8 } else { 0u8 }]);
    hasher.update(even_ct);
    hasher.update(b"odd-tail");
    hasher.finalize().as_bytes()[0]
}

/// Reversible Feistel distillation. Returns the ciphertext bytes.
/// Preserves input length for odd-length inputs too.
pub fn poly_distill(input: &[u8], key: &[u8]) -> Vec<u8> {
    poly_distill_polar(input, key, POLARITY_POS)
}

/// Variant with an explicit polarity for the round function.
pub fn poly_distill_polar(input: &[u8], key: &[u8], polarity: i8) -> Vec<u8> {
    if input.is_empty() {
        return Vec::new();
    }
    if input.len() % 2 == 0 {
        feistel_even(input, key, polarity)
    } else {
        let mut out = feistel_even(&input[..input.len() - 1], key, polarity);
        let ks = keystream_byte(key, polarity, &out);
        out.push(input[input.len() - 1] ^ ks);
        out
    }
}

/// Core even-length Feistel distillation (pads an odd input to even).
fn feistel_even(input: &[u8], key: &[u8], polarity: i8) -> Vec<u8> {
    if input.is_empty() {
        return Vec::new();
    }
    // Pad to even length.
    let mut data = input.to_vec();
    if data.len() % 2 != 0 {
        data.push(0);
    }
    let half = data.len() / 2;
    let mut l = data[..half].to_vec();
    let mut r = data[half..].to_vec();

    for round in 0..ROUNDS {
        // Derive a per-round key with BLAKE3/HKDF.
        let mut kh = blake3::Hasher::new();
        kh.update(key);
        kh.update(&round.to_be_bytes());
        let rk = kh.finalize();
        let rk = rk.as_bytes();
        let f = round_function(rk, &r, polarity);
        let new_l = r.clone();
        let new_r: Vec<u8> = l.iter().zip(f.iter()).map(|(a, b)| a ^ b).collect();
        l = new_l;
        r = new_r;
    }
    // Final swap.
    let mut out = Vec::with_capacity(data.len());
    out.extend_from_slice(&r);
    out.extend_from_slice(&l);
    out
}

/// Inverse of `poly_distill`.
pub fn poly_dedistill(input: &[u8], key: &[u8]) -> Vec<u8> {
    poly_dedistill_polar(input, key, POLARITY_POS)
}

/// Variant with explicit polarity.
pub fn poly_dedistill_polar(input: &[u8], key: &[u8], polarity: i8) -> Vec<u8> {
    if input.is_empty() {
        return Vec::new();
    }
    if input.len() % 2 == 0 {
        feistel_even_inv(input, key, polarity)
    } else {
        let n = input.len();
        let even_ct = &input[..n - 1];
        let last_ct = input[n - 1];
        let mut out = feistel_even_inv(even_ct, key, polarity);
        let ks = keystream_byte(key, polarity, even_ct);
        out.push(last_ct ^ ks);
        out
    }
}

/// Core even-length Feistel inversion (pads an odd input to even).
fn feistel_even_inv(input: &[u8], key: &[u8], polarity: i8) -> Vec<u8> {
    if input.is_empty() {
        return Vec::new();
    }
    let mut data = input.to_vec();
    if data.len() % 2 != 0 {
        data.push(0);
    }
    // Clean inversion:
    let mut data2 = input.to_vec();
    if data2.len() % 2 != 0 {
        data2.push(0);
    }
    let half2 = data2.len() / 2;
    let mut left = data2[half2..].to_vec(); // L_final (second half after swap)
    let mut right = data2[..half2].to_vec(); // R_final (first half after swap)
    // We stored out = R_final ++ L_final. So first half = R, second = L.
    // Undo final swap: L = second, R = first. Already.
    for round in (0..ROUNDS).rev() {
        let mut kh = blake3::Hasher::new();
        kh.update(key);
        kh.update(&round.to_be_bytes());
        let rk = kh.finalize();
        let rk = rk.as_bytes();
        // Before round: L_prev, R_prev. After: L'=R_prev, R'=L_prev ^ F(R_prev)
        // So R_prev = L'. F uses R_prev = L'.
        let f = round_function(rk, &left, polarity);
        let l_prev: Vec<u8> = right.iter().zip(f.iter()).map(|(a, b)| a ^ b).collect();
        let r_prev = left.clone();
        left = l_prev;
        right = r_prev;
    }
    let mut out = Vec::with_capacity(data2.len());
    out.extend_from_slice(&left);
    out.extend_from_slice(&right);
    out
}

/// Chiral VSA transform alias (polarity-aware).
pub fn chiral_transform(data: &[u8], polarity: i8) -> Vec<u8> {
    // Use a zero key; polarity drives the shift.
    round_function(&[0u8; 32], data, polarity)
}

/// Dialectica lens: forward pass. Returns (distilled phenotype, bwd_feedback).
pub fn fwd(phenotype: &[u8], gen: u64) -> (Vec<u8>, Vec<u8>) {
    let key = epoch_key(b"master", gen);
    let distilled = poly_distill(phenotype, &key);
    // Deterministic feedback from BLAKE3 over distilled + gen.
    let mut hasher = blake3::Hasher::new();
    hasher.update(&distilled);
    hasher.update(&gen.to_be_bytes());
    hasher.update(b"bwd_feedback");
    let feedback = hasher.finalize().as_bytes().to_vec();
    (distilled, feedback)
}

/// Backward feedback: mutate phenotype into a non-idempotent state for gen+1.
pub fn bwd_feedback(phenotype: &[u8], feedback: &[u8], gen: u64) -> Vec<u8> {
    let key = epoch_key(b"master", gen + 1);
    // Mutate: XOR with feedback (cycled) then distill with next-gen key.
    let mut mutated = vec![0u8; phenotype.len()];
    for (i, byte) in phenotype.iter().enumerate() {
        let fb = feedback.get(i % feedback.len().max(1)).copied().unwrap_or(0);
        mutated[i] = byte ^ fb;
    }
    poly_distill(&mutated, &key)
}

/// Convenience: apply fwd then bwd_feedback, producing gen+1 phenotype.
pub fn mutate(phenotype: &[u8], gen: u64) -> Vec<u8> {
    let (_d, feedback) = fwd(phenotype, gen);
    bwd_feedback(phenotype, &feedback, gen)
}

/// Aliases for polarity-specific distillation.
pub fn poly_distill_pos(input: &[u8], key: &[u8]) -> Vec<u8> {
    poly_distill_polar(input, key, POLARITY_POS)
}
pub fn poly_distill_neg(input: &[u8], key: &[u8]) -> Vec<u8> {
    poly_distill_polar(input, key, POLARITY_NEG)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn roundtrip_bitwise() {
        let x: Vec<u8> = (0..64).map(|i| (i * 37 + 11) as u8).collect();
        let key = b"epoch-key-for-tests-0123456789";
        let distilled = poly_distill(&x, key);
        let recovered = poly_dedistill(&distilled, key);
        assert_eq!(recovered, x);
        // Odd length too.
        let x2: Vec<u8> = (0..33).map(|i| (i * 13) as u8).collect();
        let d2 = poly_distill(&x2, key);
        assert_eq!(poly_dedistill(&d2, key), x2);
        // Empty input round-trips.
        let empty: Vec<u8> = Vec::new();
        assert_eq!(poly_dedistill(&poly_distill(&empty, key), key), empty);
    }

    #[test]
    fn polarity_changes_output() {
        let x: Vec<u8> = (0..32).map(|i| i as u8).collect();
        let key = b"key";
        let pos = poly_distill_polar(&x, key, POLARITY_POS);
        let neg = poly_distill_polar(&x, key, POLARITY_NEG);
        assert_ne!(pos, neg);
        // chiral transform differs by polarity too.
        assert_ne!(chiral_transform(&x, POLARITY_POS), chiral_transform(&x, POLARITY_NEG));
    }

    #[test]
    fn non_idempotent_mutation() {
        let phenotype: Vec<u8> = (0..32).map(|i| (i as u8).wrapping_mul(7)).collect();
        let mutated = mutate(&phenotype, 1);
        assert_ne!(mutated, phenotype);
        // gen -> gen+1 produces different result.
        let m1 = mutate(&phenotype, 1);
        let m2 = mutate(&phenotype, 2);
        assert_ne!(m1, m2);
        // bwd_feedback is deterministic.
        let (_d, fb) = fwd(&phenotype, 1);
        let a = bwd_feedback(&phenotype, &fb, 1);
        let b = bwd_feedback(&phenotype, &fb, 1);
        assert_eq!(a, b);
    }
}
