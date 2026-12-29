#!/usr/bin/env python3
"""Encrypted state-bundle storage backends (no external HTTP libs required).

Drivers:
  * WebDAV  (http/https) via urllib: PUT + MOVE for atomic writes, GET for reads
  * S3 / Cloudflare R2  via boto3: temp key + server-side copy for atomic writes
  * IPFS    (ipfs://CID) via local IPFS API /api/v0/add + /api/v0/cat, gateway fallback
  * Arweave (arweave://tx_id or arweave://) via the free ArDrive Turbo upload service;
            payload is capped at 100 KiB and must be age-encrypted or a meta-capsule header
  * file    (file:///path) atomic copy

Bundles are encrypted/decrypted with age. STATE_KEY may be an age identity
(AGE-SECRET-KEY-1...) or any passphrase >= 32 chars: passphrases are converted
deterministically to an X25519 age identity with PBKDF2-HMAC-SHA256 + bech32.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from urllib.parse import urlparse, unquote, quote

try:
    import boto3
    from botocore.config import Config as BotoConfig
except Exception:  # boto3 is required only for s3:// / r2:// URLs
    boto3 = None
    BotoConfig = None


# --------------------------------------------------------------------------
# state key / age identity
# --------------------------------------------------------------------------
def resolve_identity(identity: str = "") -> str:
    """Resolve STATE_KEY from argument, env, STATE_KEY_FILE or STATE_KEY_B64."""
    key = identity or os.environ.get("STATE_KEY", "")
    if not key and os.environ.get("STATE_KEY_FILE"):
        path = os.environ["STATE_KEY_FILE"]
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as fh:
                key = fh.read().strip()
    if not key and os.environ.get("STATE_KEY_B64"):
        key = base64.b64decode(os.environ["STATE_KEY_B64"]).decode("utf-8").strip()
    if not key:
        raise RuntimeError("STATE_KEY is required")
    return key


_BECH32_CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def _bech32_polymod(values):
    generator = (0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)
    chk = 1
    for value in values:
        top = chk >> 25
        chk = ((chk & 0x1FFFFFF) << 5) ^ value
        for i in range(5):
            if (top >> i) & 1:
                chk ^= generator[i]
    return chk


def _bech32_hrp_expand(hrp):
    return [ord(x) >> 5 for x in hrp] + [0] + [ord(x) & 31 for x in hrp]


def _convertbits(data, frombits, tobits, pad=True):
    acc = 0
    bits = 0
    ret = []
    maxv = (1 << tobits) - 1
    for value in data:
        if value < 0 or (value >> frombits):
            return None
        acc = (acc << frombits) | value
        bits += frombits
        while bits >= tobits:
            bits -= tobits
            ret.append((acc >> bits) & maxv)
    if pad and bits:
        ret.append((acc << (tobits - bits)) & maxv)
    return ret


def _bech32_encode(hrp: str, data: list) -> str:
    values = _bech32_hrp_expand(hrp) + data
    polymod = _bech32_polymod(values + [0, 0, 0, 0, 0, 0]) ^ 1
    checksum = [(polymod >> 5 * (5 - i)) & 31 for i in range(6)]
    return (hrp + "1" + "".join(_BECH32_CHARSET[d] for d in data + checksum)).upper()


def derive_age_identity(secret: str) -> str:
    """Return a valid AGE-SECRET-KEY-1... identity for an arbitrary STATE_KEY."""
    secret = secret.strip()
    if secret.upper().startswith("AGE-SECRET-KEY-1"):
        return secret.upper()
    raw = hashlib.pbkdf2_hmac(
        "sha256", secret.encode("utf-8"), b"myst-matrix-state-v1", 200_000, dklen=32
    )
    words = _convertbits(raw, 8, 5)
    # bech32 expands the lowercase HRP; the final identity is uppercase.
    return _bech32_encode("age-secret-key-", words)


def derive_recipient(identity: str) -> str:
    age_identity = derive_age_identity(identity)
    proc = subprocess.run(
        ["age-keygen", "-y"], input=age_identity + "\n", capture_output=True, text=True
    )
    if proc.returncode != 0:
        raise RuntimeError(f"age-keygen -y failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def encrypt(src: str, dst: str, identity: str) -> None:
    recipient = derive_recipient(identity)
    proc = subprocess.run(
        ["age", "-e", "-r", recipient, "-o", dst, src], capture_output=True, text=True
    )
    if proc.returncode != 0:
        raise RuntimeError(f"age encrypt failed: {proc.stderr.strip()}")


def decrypt(src: str, dst: str, identity: str) -> None:
    age_identity = derive_age_identity(identity) + "\n"
    fd, id_path = tempfile.mkstemp(prefix="age-id-")
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(age_identity)
    try:
        proc = subprocess.run(
            ["age", "-d", "-i", id_path, "-o", dst, src], capture_output=True, text=True
        )
        if proc.returncode != 0:
            raise RuntimeError(f"age decrypt failed: {proc.stderr.strip()}")
    finally:
        try:
            os.remove(id_path)
        except FileNotFoundError:
            pass


# --------------------------------------------------------------------------
# WebDAV
# --------------------------------------------------------------------------
def _strip_userinfo(url: str):
    u = urlparse(url)
    if u.username is None:
        return url, "", ""
    netloc = u.hostname or ""
    if u.port:
        netloc += f":{u.port}"
    clean = u._replace(netloc=netloc).geturl()
    return clean, unquote(u.username), unquote(u.password or "")


def _webdav_auth_header(url_user="", url_pass=""):
    user = os.environ.get("WEBDAV_USER") or url_user
    pw = os.environ.get("WEBDAV_PASS") or url_pass
    if not user:
        return {}
    token = base64.b64encode(f"{user}:{pw}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {token}"}


def _http_request(url: str, method: str, data=None, extra_headers=None, timeout=120,
                  auth_headers=None, content_type=None):
    headers = dict(auth_headers or {})
    if extra_headers:
        headers.update(extra_headers)
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    return urllib.request.urlopen(req, timeout=timeout)


def _webdav_upload(path: str, url: str) -> str:
    clean, u_user, u_pass = _strip_userinfo(url)
    auth = _webdav_auth_header(u_user, u_pass)
    with open(path, "rb") as fh:
        payload = fh.read()
    # Atomic write: PUT to .tmp then MOVE over the final name.
    tmp_url = clean + ".tmp"
    try:
        try:
            with _http_request(tmp_url, "PUT", data=payload, auth_headers=auth,
                               content_type="application/octet-stream") as resp:
                if resp.status not in (200, 201, 204):
                    raise RuntimeError(f"WebDAV PUT tmp HTTP {resp.status}")
            moved = False
            try:
                with _http_request(
                    tmp_url, "MOVE",
                    extra_headers={"Destination": clean, "Overwrite": "T"},
                    auth_headers=auth,
                ) as resp:
                    moved = resp.status in (200, 201, 204)
            except Exception:
                moved = False
            if moved:
                return url
            # Server does not support MOVE: write the final path directly.
            with _http_request(clean, "PUT", data=payload, auth_headers=auth,
                               content_type="application/octet-stream") as resp:
                if resp.status not in (200, 201, 204):
                    raise RuntimeError(f"WebDAV PUT HTTP {resp.status}")
            return url
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 409):  # parent collection missing -> create + retry
                parent = clean.rsplit("/", 1)[0]
                try:
                    with _http_request(parent + "/", "MKCOL", auth_headers=auth) as _:
                        pass
                except Exception:
                    pass
                with _http_request(clean, "PUT", data=payload, auth_headers=auth,
                                   content_type="application/octet-stream") as resp:
                    if resp.status not in (200, 201, 204):
                        raise RuntimeError(f"WebDAV PUT HTTP {resp.status}")
                return url
            body = exc.read()[:200].decode("utf-8", "replace")
            raise RuntimeError(f"WebDAV PUT failed: HTTP {exc.code} {body}")
    except urllib.error.URLError as exc:
        raise RuntimeError(f"WebDAV PUT network error: {exc}")


def _webdav_download(url: str, path: str) -> bool:
    clean, u_user, u_pass = _strip_userinfo(url)
    auth = _webdav_auth_header(u_user, u_pass)
    try:
        with _http_request(clean, "GET", auth_headers=auth) as resp, open(path, "wb") as out:
            shutil.copyfileobj(resp, out, 64 * 1024)
        return True
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"WebDAV GET failed: HTTP {exc.code}")
    except urllib.error.URLError as exc:
        raise RuntimeError(f"WebDAV GET network error: {exc}")


# --------------------------------------------------------------------------
# S3 / R2
# --------------------------------------------------------------------------
def _s3_client():
    if boto3 is None:
        raise RuntimeError("boto3 is required for s3:// and r2:// URLs (pip install boto3)")
    endpoint = os.environ.get("S3_ENDPOINT") or os.environ.get("R2_ENDPOINT")
    kwargs = {}
    if endpoint:
        kwargs["endpoint_url"] = endpoint
    access = (os.environ.get("S3_ACCESS_KEY") or os.environ.get("R2_ACCESS_KEY")
              or os.environ.get("AWS_ACCESS_KEY_ID"))
    secret = (os.environ.get("S3_SECRET_KEY") or os.environ.get("R2_SECRET_KEY")
              or os.environ.get("AWS_SECRET_ACCESS_KEY"))
    if access and secret:
        kwargs["aws_access_key_id"] = access
        kwargs["aws_secret_access_key"] = secret
    session_token = os.environ.get("AWS_SESSION_TOKEN")
    if session_token:
        kwargs["aws_session_token"] = session_token
    region = os.environ.get("S3_REGION") or os.environ.get("R2_REGION") or "auto"
    cfg = None
    if BotoConfig is not None:
        cfg = BotoConfig(signature_version="s3v4", retries={"max_attempts": 3})
    try:
        return boto3.client("s3", region_name=region, config=cfg, **kwargs)
    except TypeError:
        return boto3.client("s3", region_name=region, **kwargs)


def _s3_upload(path: str, url: str) -> str:
    u = urlparse(url)
    bucket = u.netloc
    key = u.path.lstrip("/")
    if not bucket or not key:
        raise RuntimeError(f"invalid S3 URL: {url}")
    client = _s3_client()
    tmp_key = key + ".tmp"
    try:
        client.upload_file(path, bucket, tmp_key)
        client.copy_object(Bucket=bucket, Key=key,
                           CopySource={"Bucket": bucket, "Key": tmp_key})
        client.delete_object(Bucket=bucket, Key=tmp_key)
    except Exception:
        # Server-side copy unsupported: upload directly (single PUT is atomic).
        try:
            client.delete_object(Bucket=bucket, Key=tmp_key)
        except Exception:
            pass
        client.upload_file(path, bucket, key)
    return url


def _s3_download(url: str, path: str) -> bool:
    u = urlparse(url)
    bucket = u.netloc
    key = u.path.lstrip("/")
    if not bucket or not key:
        raise RuntimeError(f"invalid S3 URL: {url}")
    _s3_client().download_file(bucket, key, path)
    return True


# --------------------------------------------------------------------------
# IPFS
# --------------------------------------------------------------------------
def _ipfs_api() -> str:
    return os.environ.get("IPFS_API", "http://127.0.0.1:5001").rstrip("/")


def _ipfs_add(path: str) -> str:
    boundary = "----mystmatrix" + os.urandom(8).hex()
    filename = os.path.basename(path)
    with open(path, "rb") as fh:
        content = fh.read()
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + content + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        _ipfs_api() + "/api/v0/add",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            raw = resp.read().decode("utf-8", "replace").strip()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"IPFS add HTTP {exc.code}: {exc.read()[:200]!r}")
    except urllib.error.URLError as exc:
        raise RuntimeError(f"IPFS add network error: {exc}")
    cid = None
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if obj.get("Hash"):
            cid = obj["Hash"]
    if not cid:
        raise RuntimeError(f"IPFS add returned no Hash: {raw[:200]}")
    return cid


def _ipfs_cat(cid: str, path: str) -> bool:
    errors = []
    # 1) Local IPFS daemon API
    try:
        req = urllib.request.Request(
            f"{_ipfs_api()}/api/v0/cat?arg={quote(cid)}", data=b"", method="POST"
        )
        with urllib.request.urlopen(req, timeout=180) as resp, open(path, "wb") as out:
            shutil.copyfileobj(resp, out, 64 * 1024)
        return True
    except Exception as exc:
        errors.append(f"local api: {exc}")
    # 2) Public gateways
    gateways = os.environ.get("IPFS_GATEWAYS", "https://ipfs.io/ipfs/{cid},https://dweb.link/ipfs/{cid}")
    for gw in [g.strip() for g in gateways.split(",") if g.strip()]:
        try:
            url = gw.replace("{cid}", quote(cid))
            with urllib.request.urlopen(url, timeout=180) as resp, open(path, "wb") as out:
                shutil.copyfileobj(resp, out, 64 * 1024)
            return True
        except Exception as exc:
            errors.append(f"{gw}: {exc}")
    raise RuntimeError("IPFS cat failed: " + "; ".join(errors))


# --------------------------------------------------------------------------
# Meta-actor (Cloudflare Durable Object) backend
# --------------------------------------------------------------------------
def _meta_actor_base(url: str) -> str:
    u = urlparse(url)
    if u.netloc:
        base = "https://" + u.netloc + (u.path or "")
    else:
        base = u.path or ""
    base = base.strip().rstrip("/")
    if not base:
        raise ValueError("meta-actor URL missing host")
    if "://" not in base:
        base = "https://" + base.lstrip("/")
    return base.rstrip("/")


def _meta_actor_token() -> str:
    return (os.environ.get("ACTOR_AUTH_TOKEN")
            or os.environ.get("META_ACTOR_TOKEN")
            or "")


def _meta_actor_request(base: str, method: str, path: str, data=None, timeout=120):
    url = base + path
    req = urllib.request.Request(url, data=data, method=method)
    token = _meta_actor_token()
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    return urllib.request.urlopen(req, timeout=timeout)


def _meta_actor_upload(path: str, url: str) -> str:
    base = _meta_actor_base(url)
    with open(path, "rb") as fh:
        blob = base64.b64encode(fh.read()).decode("ascii")
    gen = 0
    try:
        with _meta_actor_request(base, "GET", "/capsule") as resp:
            info = json.loads(resp.read().decode("utf-8"))
            gen = int((info or {}).get("gen") or 0)
    except urllib.error.HTTPError as exc:
        if exc.code not in (404,):
            body = exc.read()[:200].decode("utf-8", "replace")
            raise RuntimeError(f"meta-actor GET failed: HTTP {exc.code} {body}")
    except Exception:
        pass
    payload = {"gen": gen + 1, "capsule": {"blob": blob}}
    data = json.dumps(payload).encode("utf-8")
    for attempt in range(2):
        try:
            with _meta_actor_request(base, "POST", "/capsule", data=data) as resp:
                if resp.status not in (200, 201, 204):
                    raise RuntimeError(f"meta-actor POST HTTP {resp.status}")
            return url
        except urllib.error.HTTPError as exc:
            if exc.code == 409 and attempt == 0:
                try:
                    with _meta_actor_request(base, "GET", "/capsule") as resp:
                        info = json.loads(resp.read().decode("utf-8"))
                        gen = int((info or {}).get("gen") or 0)
                except Exception:
                    pass
                payload["gen"] = gen + 1
                data = json.dumps(payload).encode("utf-8")
                continue
            body = exc.read()[:200].decode("utf-8", "replace")
            raise RuntimeError(f"meta-actor push failed: HTTP {exc.code} {body}")
    raise RuntimeError("meta-actor push failed")


def _meta_actor_download(url: str, path: str) -> bool:
    base = _meta_actor_base(url)
    try:
        with _meta_actor_request(base, "GET", "/capsule") as resp:
            info = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return False
        body = exc.read()[:200].decode("utf-8", "replace")
        raise RuntimeError(f"meta-actor GET failed: HTTP {exc.code} {body}")
    capsule = (info or {}).get("capsule")
    blob = capsule.get("blob") if isinstance(capsule, dict) else None
    if not blob:
        return False
    with open(path, "wb") as out:
        out.write(base64.b64decode(blob))
    return True


# --------------------------------------------------------------------------
ARWEAVE_MAX_FREE = 102_400            # 100 KiB free upload limit
ARWEAVE_HEADER_MAX = 10_240           # compact meta-capsule header limit
ARWEAVE_AGE_MAGIC = b"age-encryption.org"
_SIG_NAMES = {1: "arweave", 2: "ed25519", 3: "ethereum", 4: "solana"}


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


_B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _b58decode(text: str) -> bytes:
    num = 0
    for char in text:
        idx = _B58_ALPHABET.find(char)
        if idx < 0:
            raise ValueError(f"invalid base58 character {char!r}")
        num = num * 58 + idx
    raw = num.to_bytes((num.bit_length() + 7) // 8, "big") if num else b""
    pad = len(text) - len(text.lstrip("1"))
    return b"\x00" * pad + raw


# --- pure-python Ed25519 (RFC 8032) ---------------------------------------
_P = 2 ** 255 - 19
_D = -121665 * pow(121666, _P - 2, _P) % _P
_Q = 2 ** 252 + 27742317777372353535851937790883648493


def _inv(x: int) -> int:
    return pow(x, _P - 2, _P)


def _recover_x(y: int, sign: int):
    xx = (y * y - 1) * _inv(_D * y * y + 1) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P:
        x = x * pow(2, (_P - 1) // 4, _P) % _P
    if (x * x - xx) % _P:
        return None
    if x & 1 != sign:
        x = _P - x
    return x


def _edwards_add(p, q):
    x1, y1 = p
    x2, y2 = q
    k = _D * x1 * x2 * y1 * y2 % _P
    x3 = (x1 * y2 + x2 * y1) * _inv(1 + k) % _P
    y3 = (y1 * y2 + x1 * x2) * _inv(1 - k) % _P
    return (x3, y3)


def _scalarmult(p, e: int):
    if e == 0:
        return (0, 1)
    q = _scalarmult(p, e // 2)
    q = _edwards_add(q, q)
    return _edwards_add(q, p) if e & 1 else q


_BY = 4 * _inv(5) % _P
_B = (_recover_x(_BY, 0), _BY)


def _encode_point(p) -> bytes:
    x, y = p
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _decode_point(raw: bytes):
    if len(raw) != 32:
        return None
    y = int.from_bytes(raw, "little") & ((1 << 255) - 1)
    sign = raw[31] >> 7
    x = _recover_x(y, sign)
    if x is None:
        return None
    return (x, y)


def _ed25519_secret(seed: bytes) -> int:
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a


def ed25519_public(seed: bytes) -> bytes:
    return _encode_point(_scalarmult(_B, _ed25519_secret(seed)))


def ed25519_sign(seed: bytes, message: bytes) -> bytes:
    h = hashlib.sha512(seed).digest()
    a = _ed25519_secret(seed)
    prefix = h[32:]
    public = _encode_point(_scalarmult(_B, a))
    r = int.from_bytes(hashlib.sha512(prefix + message).digest(), "little") % _Q
    r_enc = _encode_point(_scalarmult(_B, r))
    k = int.from_bytes(hashlib.sha512(r_enc + public + message).digest(), "little") % _Q
    s = (r + k * a) % _Q
    return r_enc + s.to_bytes(32, "little")


def ed25519_verify(public: bytes, message: bytes, signature: bytes) -> bool:
    if len(public) != 32 or len(signature) != 64:
        return False
    r_point = _decode_point(signature[:32])
    a_point = _decode_point(public)
    s = int.from_bytes(signature[32:], "little")
    if r_point is None or a_point is None or s >= _Q:
        return False
    k = int.from_bytes(hashlib.sha512(signature[:32] + public + message).digest(), "little") % _Q
    left = _scalarmult(_B, s)
    right = _edwards_add(r_point, _scalarmult(a_point, k))
    return _encode_point(left) == _encode_point(right)


# --- ANS-104 data items ---------------------------------------------------
def _deep_hash(item) -> bytes:
    if isinstance(item, list):
        acc = hashlib.sha384(("list" + str(len(item))).encode("ascii")).digest()
        for chunk in item:
            acc = hashlib.sha384(acc + _deep_hash(chunk)).digest()
        return acc
    tag = ("blob" + str(len(item))).encode("ascii")
    return hashlib.sha384(hashlib.sha384(tag).digest() + hashlib.sha384(item).digest()).digest()


def _write_varlong(out: bytearray, n: int) -> None:
    m = n * 2 if n >= 0 else -n * 2 - 1
    while True:
        b = m & 0x7F
        m >>= 7
        if m:
            out.append(b | 0x80)
        else:
            out.append(b)
            return


def _read_varlong(data: bytes, pos: int):
    n = 0
    k = 0
    while True:
        if pos >= len(data):
            raise ValueError("varint ran off the end of the buffer")
        b = data[pos]
        pos += 1
        n += (b & 0x7F) << k
        if not (b & 0x80):
            break
        k += 7
    value = (n >> 1) ^ -(n & 1)
    return value, pos


def _encode_tags(tags) -> bytes:
    if not tags:
        return b""
    out = bytearray()
    _write_varlong(out, len(tags))
    for name, value in tags:
        n = name.encode("utf-8") if isinstance(name, str) else name
        v = value.encode("utf-8") if isinstance(value, str) else value
        _write_varlong(out, len(n))
        out.extend(n)
        _write_varlong(out, len(v))
        out.extend(v)
    _write_varlong(out, 0)
    return bytes(out)


def _signing_message(sig_type: int, owner: bytes, tags_bytes: bytes, data: bytes) -> bytes:
    if sig_type not in _SIG_NAMES:
        raise ValueError(f"unsupported ANS-104 signature type {sig_type}")
    raw = _deep_hash([b"dataitem", b"1", str(sig_type).encode("ascii"),
                      owner, b"", b"", tags_bytes, data])
    # Turbo/Solana (sig type 4) signs the hex encoding of the deep hash, not
    # the raw bytes. See @ardrive/turbo-upload: type 4 signs hex.
    if sig_type == 4:
        return raw.hex().encode("ascii")
    return raw


def _pack_item(sig_type: int, signature: bytes, owner: bytes, tags_bytes: bytes,
               tag_count: int, data: bytes) -> bytes:
    return (sig_type.to_bytes(2, "little") + signature + owner +
            b"\x00" + b"\x00" + tag_count.to_bytes(8, "little") +
            len(tags_bytes).to_bytes(8, "little") + tags_bytes + data)


def ans104_ed25519(data: bytes, tags=(), seed: bytes = b"", sig_type: int = 4) -> dict:
    """Build a signed Ed25519 ANS-104 data item (type 4 = Solana, 2 = Ed25519Core)."""
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be 32 bytes")
    if sig_type not in (2, 4):
        raise ValueError("Ed25519 data items use signature type 2 or 4")
    owner = ed25519_public(seed)
    tags_bytes = _encode_tags(tags)
    message = _signing_message(sig_type, owner, tags_bytes, data)
    signature = ed25519_sign(seed, message)
    raw = _pack_item(sig_type, signature, owner, tags_bytes, len(tags), data)
    return {"raw": raw, "id": _b64url_encode(hashlib.sha256(signature).digest()),
            "owner": owner, "signature": signature, "signing_message": message}


def parse_ans104(raw: bytes) -> dict:
    """Parse an ANS-104 data item back into its fields (used by tests)."""
    if len(raw) < 2 + 64 + 32 + 2 + 16:
        raise ValueError("data item too short")
    sig_type = int.from_bytes(raw[0:2], "little")
    if sig_type not in _SIG_NAMES:
        raise ValueError(f"unsupported signature type {sig_type}")
    sig_len = {1: 512, 2: 64, 3: 65, 4: 64}[sig_type]
    signature = raw[2:2 + sig_len]
    pos = 2 + sig_len
    if sig_type == 1:
        owner = raw[pos:pos + 515]
        pos += 515
    else:
        owner_len = 32 if sig_type in (2, 4) else 65
        owner = raw[pos:pos + owner_len]
        pos += owner_len
    target = b""
    if raw[pos] == 1:
        target = raw[pos + 1:pos + 33]
        pos += 33
    pos += 1
    anchor = b""
    if raw[pos] == 1:
        anchor = raw[pos + 1:pos + 33]
        pos += 33
    pos += 1
    tag_count = int.from_bytes(raw[pos:pos + 8], "little")
    pos += 8
    tags_len = int.from_bytes(raw[pos:pos + 8], "little")
    pos += 8
    tags_bytes = raw[pos:pos + tags_len]
    pos += tags_len
    tags = []
    walk = 0
    if tags_bytes:
        count, walk = _read_varlong(tags_bytes, walk)
        for _ in range(count):
            n_len, walk = _read_varlong(tags_bytes, walk)
            name = tags_bytes[walk:walk + n_len].decode("utf-8")
            walk += n_len
            v_len, walk = _read_varlong(tags_bytes, walk)
            value = tags_bytes[walk:walk + v_len].decode("utf-8")
            walk += v_len
            tags.append((name, value))
        # terminating zero
        if walk < len(tags_bytes):
            _term, walk = _read_varlong(tags_bytes, walk)
    return {"sig_type": sig_type, "signature": signature, "owner": owner, "target": target,
            "anchor": anchor, "tags": tags, "tags_bytes": tags_bytes,
            "data": raw[pos:], "id": _b64url_encode(hashlib.sha256(signature).digest())}


def ans104_rsa(data: bytes, tags=(), jwk=None) -> dict:
    """Build a signed RSA-PSS (Arweave JWK) ANS-104 item. Needs `cryptography`."""
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import rsa, padding
    except Exception as exc:  # pragma: no cover - depends on the host
        raise RuntimeError("RSA ANS-104 signing needs the `cryptography` package; "
                           "set ARWEAVE_ED25519_KEY instead of ARWEAVE_JWK_JSON") from exc
    if not isinstance(jwk, dict):
        raise ValueError("ARWEAVE_JWK_JSON must be a JWK object")
    n = _b64url_decode(jwk["n"])
    e = _b64url_decode(jwk["e"])
    key = rsa.RSAPrivateNumbers(
        p=int.from_bytes(_b64url_decode(jwk["p"]), "big"),
        q=int.from_bytes(_b64url_decode(jwk["q"]), "big"),
        d=int.from_bytes(_b64url_decode(jwk["d"]), "big"),
        dmp1=int.from_bytes(_b64url_decode(jwk["dp"]), "big"),
        dmq1=int.from_bytes(_b64url_decode(jwk["dq"]), "big"),
        iqmp=int.from_bytes(_b64url_decode(jwk["qi"]), "big"),
        public_numbers=rsa.RSAPublicNumbers(e=int.from_bytes(e, "big"), n=int.from_bytes(n, "big")),
    ).private_key()
    owner = n + e
    tags_bytes = _encode_tags(tags)
    message = _signing_message(1, owner, tags_bytes, data)
    signature = key.sign(message, padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                                             salt_length=32), hashes.SHA256())
    raw = _pack_item(1, signature, owner, tags_bytes, len(tags), data)
    return {"raw": raw, "id": _b64url_encode(hashlib.sha256(signature).digest()),
            "owner": owner, "signature": signature, "signing_message": message}


def _arweave_ed25519_seed():
    raw = (os.environ.get("ARWEAVE_ED25519_KEY") or "").strip()
    if not raw:
        return None
    if raw.startswith("["):
        data = bytes(json.loads(raw))
    elif raw.startswith("{"):
        data = _b58decode(str((json.loads(raw) or {}).get("secretKey", "")))
    elif len(raw) == 64 and all(c in "0123456789abcdefABCDEF" for c in raw):
        data = bytes.fromhex(raw)
    else:
        data = _b58decode(raw)
    if len(data) == 64:
        data = data[:32]  # Solana keypair JSON is seed || public key
    if len(data) != 32:
        raise RuntimeError(f"ARWEAVE_ED25519_KEY must decode to 32 bytes, got {len(data)}")
    return data


def _arweave_jwk():
    raw = (os.environ.get("ARWEAVE_JWK_JSON") or "").strip()
    if not raw:
        return None
    if not raw.startswith("{") and os.path.exists(os.path.expanduser(raw)):
        with open(os.path.expanduser(raw), "r", encoding="utf-8") as fh:
            raw = fh.read()
    return json.loads(raw)


def _arweave_guard(path: str) -> bytes:
    size = os.path.getsize(path)
    if size > ARWEAVE_MAX_FREE:
        raise RuntimeError(f"arweave:// payload is {size} bytes > {ARWEAVE_MAX_FREE} (100 KiB free limit); "
                           "push the heavy body to telegram://, webdav:// or rlnc and keep only the "
                           "meta-capsule header in arweave://")
    with open(path, "rb") as fh:
        blob = fh.read()
    _ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
    if not (blob.startswith(ARWEAVE_AGE_MAGIC) or blob.lstrip().startswith(b"{")
            or blob.startswith(_ZSTD_MAGIC)):
        raise RuntimeError("refusing to upload plaintext secrets to arweave://: the payload must be an "
                           "age-encrypted state-bundle or a meta-capsule/v1 JSON header")
    return blob


def _arweave_upload(path: str, url: str) -> str:
    blob = _arweave_guard(path)
    base = os.environ.get("ARWEAVE_UPLOAD_URL", "https://upload.ardrive.io/v1/tx").rstrip("/")
    solana = os.environ.get("ARWEAVE_UPLOAD_URL_SOLANA",
                            "https://upload.ardrive.io/v1/tx/solana").rstrip("/")
    tags = [("Content-Type", "application/octet-stream"), ("App-Name", "myst-matrix"),
            ("App-Version", "meta-capsule/v1"), ("Unix-Time", str(int(os.path.getmtime(path))))]
    jwk = _arweave_jwk()
    seed = _arweave_ed25519_seed()
    if jwk is not None:
        item = ans104_rsa(blob, tags, jwk)
        endpoint = base
    elif seed is not None:
        item = ans104_ed25519(blob, tags, seed)
        endpoint = solana
    else:
        raise RuntimeError("arweave:// needs ARWEAVE_JWK_JSON or ARWEAVE_ED25519_KEY")
    req = urllib.request.Request(
        endpoint, data=item["raw"], method="POST",
        headers={"Content-Type": "application/octet-stream",
                 "Content-Length": str(len(item["raw"]))})
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            raw = resp.read().decode("utf-8", "replace").strip()
    except urllib.error.HTTPError as exc:
        body = exc.read()[:300].decode("utf-8", "replace")
        raise RuntimeError(f"Turbo upload failed: HTTP {exc.code} {body}")
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Turbo upload network error: {exc}")
    tx_id = ""
    try:
        tx_id = str((json.loads(raw) if raw else {}).get("id", ""))
    except Exception:
        tx_id = raw.strip().strip('"')
    if not tx_id:
        raise RuntimeError(f"Turbo upload returned no id: {raw[:200]}")
    if urlparse(url).netloc:
        return url  # caller pinned an explicit tx id
    return f"arweave://{tx_id}"


def _arweave_download(url: str, path: str) -> bool:
    u = urlparse(url)
    tx_id = (u.netloc or u.path.lstrip("/")).strip().strip("/")
    if not tx_id:
        raise ValueError(f"invalid arweave URL: {url}")
    gateway = os.environ.get("ARWEAVE_GATEWAY", "https://arweave.net").rstrip("/")
    try:
        with urllib.request.urlopen(f"{gateway}/{quote(tx_id)}", timeout=180) as resp, \
                open(path, "wb") as out:
            shutil.copyfileobj(resp, out, 64 * 1024)
        return True
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Arweave GET failed: HTTP {exc.code}")
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Arweave GET network error: {exc}")


# Only opaque identifiers may live in an unencrypted Arweave header. A URL with
# user:pass, a bot token or any signed link is a permanent leak: Arweave data
# cannot be deleted and mirrors keep it forever.
META_CAPSULE_POINTERS = ("telegram_file_id", "nostr_event_id", "ipfs_cid", "arweave_tx_id")
_UNSAFE_POINTER_RE = re.compile(
    r"(://|@|\btoken=|\bsecret|\bpassword|\bpasswd|\bbot\d+:\b|\d{6,}:[A-Za-z0-9_-]{20,})",
    re.IGNORECASE,
)


def _clean_pointer(name: str, value) -> str:
    text = str(value).strip()
    if not text:
        raise ValueError(f"meta-capsule pointer {name!r} is empty")
    if len(text) > 256:
        raise ValueError(f"meta-capsule pointer {name!r} is longer than 256 chars")
    if _UNSAFE_POINTER_RE.search(text) or any(ch in text for ch in "\n\r\t ?"):
        raise ValueError(
            f"meta-capsule pointer {name!r} looks like a URL/token with credentials; "
            "store only an opaque id (telegram_file_id, nostr_event_id, ipfs_cid, arweave_tx_id) "
            "or encrypt the whole capsule")
    return text


def meta_capsule(gen: int, pcd_digest: str, bus_pointers=None, extra=None) -> bytes:
    """Compact header for arweave:// (< 10 KiB): gen, pcd_digest, bus_pointers.

    Pointers are strictly whitelisted opaque ids; anything that looks like a
    credential-bearing URL or a bot token raises ValueError instead of being
    written to permanent storage.
    """
    pointers = {}
    for name, value in dict(bus_pointers or {}).items():
        if name not in META_CAPSULE_POINTERS:
            continue  # unknown keys are dropped, never published
        pointers[name] = _clean_pointer(name, value)
    digest = str(pcd_digest).strip()
    if not digest or len(digest) > 256 or "@" in digest or "://" in digest:
        raise ValueError("pcd_digest must be a plain hash, not a link or credential")
    doc = {
        "schema": "meta-capsule/v1",
        "gen": int(gen),
        "pcd_digest": digest,
        "bus_pointers": pointers,
    }
    if extra:
        doc.update(extra)
    blob = json.dumps(doc, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(blob) > ARWEAVE_HEADER_MAX:
        raise RuntimeError(f"meta-capsule header is {len(blob)} bytes > {ARWEAVE_HEADER_MAX}")
    return blob


# public API
# --------------------------------------------------------------------------
def upload(path: str, url: str) -> str:
    u = urlparse(url)
    scheme = u.scheme.lower()
    if scheme in ("s3", "r2"):
        return _s3_upload(path, url)
    if scheme in ("http", "https"):
        return _webdav_upload(path, url)
    if scheme == "ipfs":
        return f"ipfs://{_ipfs_add(path)}"
    if scheme == "meta-actor":
        return _meta_actor_upload(path, url)
    if scheme == "arweave":
        return _arweave_upload(path, url)
    if scheme == "file":
        dest = unquote(u.path)
        os.makedirs(os.path.dirname(os.path.abspath(dest)) or ".", exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(dest)),
                                   prefix=".upload-", suffix=".tmp")
        os.close(fd)
        try:
            shutil.copyfile(path, tmp)
            os.replace(tmp, dest)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return url
    raise ValueError(f"unsupported storage scheme: {scheme}")


def download(url: str, path: str) -> bool:
    u = urlparse(url)
    scheme = u.scheme.lower()
    if scheme in ("s3", "r2"):
        return _s3_download(url, path)
    if scheme in ("http", "https"):
        return _webdav_download(url, path)
    if scheme == "ipfs":
        cid = u.netloc or u.path.lstrip("/")
        if not cid:
            raise ValueError(f"invalid ipfs URL: {url}")
        return _ipfs_cat(cid, path)
    if scheme == "meta-actor":
        return _meta_actor_download(url, path)
    if scheme == "arweave":
        return _arweave_download(url, path)
    if scheme == "file":
        src = unquote(u.path)
        if not os.path.exists(src):
            raise FileNotFoundError(src)
        shutil.copyfile(src, path)
        return True
    raise ValueError(f"unsupported storage scheme: {scheme}")


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Encrypted state-bundle storage")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("push")
    p.add_argument("local")
    p.add_argument("url")
    g = sub.add_parser("pull")
    g.add_argument("url")
    g.add_argument("local")
    d = sub.add_parser("recipient")
    args = ap.parse_args()
    if args.cmd == "push":
        print(upload(args.local, args.url))
    elif args.cmd == "pull":
        download(args.url, args.local)
        print("ok")
    elif args.cmd == "recipient":
        print(derive_recipient(resolve_identity()))
