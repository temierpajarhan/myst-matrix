#!/usr/bin/env python3
"""Tests for the arweave:// driver (ArDrive Turbo, free <= 100 KiB).

No network: a local HTTP server mimics `POST /v1/tx/solana`.
"""
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "matrix"))

import storage  # noqa: E402

# RFC 8032 test vector 1
RFC_SEED = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
RFC_PUB = "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
RFC_SIG = ("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
           "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
TEST_SEED = bytes(range(32))


class TurboState:
    def __init__(self):
        self.requests = []
        self.reply_id = "TEST_TX_ID_0001"


class Handler(BaseHTTPRequestHandler):
    state = None

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        Handler.state.requests.append({"path": self.path,
                                       "content_type": self.headers.get("Content-Type"),
                                       "body": body})
        payload = json.dumps({"id": Handler.state.reply_id, "winc": "0"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args):
        pass


class ArweaveStorageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state = TurboState()
        Handler.state = cls.state
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls._env = dict(os.environ)
        os.environ["ARWEAVE_UPLOAD_URL_SOLANA"] = cls.base + "/v1/tx/solana"
        os.environ["ARWEAVE_UPLOAD_URL"] = cls.base + "/v1/tx"
        os.environ["ARWEAVE_ED25519_KEY"] = TEST_SEED.hex()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        os.environ.clear()
        os.environ.update(cls._env)

    def _tmp(self, content: bytes) -> str:
        fd, path = tempfile.mkstemp(prefix="arweave-test-")
        with os.fdopen(fd, "wb") as fh:
            fh.write(content)
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        return path

    # --- Ed25519 ---
    def test_rfc8032_vector(self):
        self.assertEqual(storage.ed25519_public(RFC_SEED).hex(), RFC_PUB)
        self.assertEqual(storage.ed25519_sign(RFC_SEED, b"").hex(), RFC_SIG)
        self.assertTrue(storage.ed25519_verify(bytes.fromhex(RFC_PUB), b"", bytes.fromhex(RFC_SIG)))

    # --- ANS-104 ---
    def test_data_item_roundtrip_and_signature(self):
        data = b"age-encryption.org/v1\n---payload---"
        item = storage.ans104_ed25519(data, [("App-Name", "myst-matrix")], TEST_SEED)
        parsed = storage.parse_ans104(item["raw"])
        self.assertEqual(parsed["sig_type"], 4)
        self.assertEqual(parsed["data"], data)
        self.assertEqual(parsed["tags"], [("App-Name", "myst-matrix")])
        self.assertEqual(parsed["owner"], item["owner"])
        self.assertTrue(storage.ed25519_verify(parsed["owner"], item["signing_message"],
                                              parsed["signature"]))
        self.assertEqual(parsed["id"], item["id"])

    def test_data_item_is_tamper_evident(self):
        item = storage.ans104_ed25519(b"blob", [("a", "b")], TEST_SEED)
        self.assertFalse(storage.ed25519_verify(
            item["owner"], item["signing_message"] + b"x", item["signature"]))

    # --- guards ---
    def test_size_guard(self):
        path = self._tmp(b"age-encryption.org/v1\n" + b"0" * storage.ARWEAVE_MAX_FREE)
        with self.assertRaises(RuntimeError) as ctx:
            storage.upload(path, "arweave://")
        self.assertIn("100 KiB", str(ctx.exception))

    def test_plaintext_guard(self):
        path = self._tmp(b"seed phrase: private key here")
        with self.assertRaises(RuntimeError) as ctx:
            storage.upload(path, "arweave://")
        self.assertIn("plaintext", str(ctx.exception))

    def test_missing_key(self):
        os.environ.pop("ARWEAVE_ED25519_KEY", None)
        path = self._tmp(b"age-encryption.org/v1\nx")
        try:
            with self.assertRaises(RuntimeError) as ctx:
                storage.upload(path, "arweave://")
            self.assertIn("ARWEAVE_ED25519_KEY", str(ctx.exception))
        finally:
            os.environ["ARWEAVE_ED25519_KEY"] = TEST_SEED.hex()

    # --- upload path ---
    def test_upload_posts_signed_item_to_turbo(self):
        path = self._tmp(b"age-encryption.org/v1\nstate")
        result = storage.upload(path, "arweave://")
        self.assertEqual(result, f"arweave://{self.state.reply_id}")
        last = self.state.requests[-1]
        self.assertEqual(last["path"], "/v1/tx/solana")
        self.assertEqual(last["content_type"], "application/octet-stream")
        parsed = storage.parse_ans104(last["body"])
        self.assertEqual(parsed["sig_type"], 4)
        self.assertEqual(parsed["data"], b"age-encryption.org/v1\nstate")
        # The item id is sha256(signature); the service echoes its own id.
        self.assertEqual(parsed["id"], storage._b64url_encode(
            __import__("hashlib").sha256(parsed["signature"]).digest()))
        self.assertTrue(storage.ed25519_verify(
            parsed["owner"],
            storage._signing_message(4, parsed["owner"], parsed["tags_bytes"], parsed["data"]),
            parsed["signature"]))
        tags = dict(parsed["tags"])
        self.assertEqual(tags["App-Name"], "myst-matrix")
        self.assertEqual(tags["App-Version"], "meta-capsule/v1")

    def test_pinned_tx_id_is_kept(self):
        path = self._tmp(b"age-encryption.org/v1\nstate")
        result = storage.upload(path, "arweave://PINNED_ID")
        self.assertEqual(result, "arweave://PINNED_ID")

    def test_download_rejects_empty_id(self):
        with self.assertRaises(ValueError):
            storage.download("arweave://", self._tmp(b""))

    # --- meta-capsule header ---
    def test_meta_capsule_header(self):
        blob = storage.meta_capsule(17, "sha256:abc", {"telegram_file_id": "f1",
                                                       "nostr_event_id": "n1",
                                                       "arweave_tx_id": "a1"})
        doc = json.loads(blob)
        self.assertEqual(doc["schema"], "meta-capsule/v1")
        self.assertEqual(doc["gen"], 17)
        self.assertEqual(doc["pcd_digest"], "sha256:abc")
        self.assertEqual(doc["bus_pointers"]["arweave_tx_id"], "a1")
        self.assertLess(len(blob), storage.ARWEAVE_HEADER_MAX)

    def test_meta_capsule_rejects_credential_urls(self):
        cases = [
            {"telegram_file_id": "https://api.telegram.org/file/bot123456:AAHfakeTokenValue1234567890/x"},
            {"ipfs_cid": "https://user:pass@gateway.example/x"},
            {"nostr_event_id": "bot123456:AAHfakeTokenValue1234567890"},
            {"arweave_tx_id": "https://arweave.net/x?token=abc"},
        ]
        for pointers in cases:
            with self.subTest(pointers=pointers), self.assertRaises(ValueError):
                storage.meta_capsule(1, "sha256:abc", pointers)

    def test_meta_capsule_rejects_link_as_digest(self):
        with self.assertRaises(ValueError):
            storage.meta_capsule(1, "https://user:pass@host/digest")

    def test_meta_capsule_drops_unknown_pointers(self):
        doc = json.loads(storage.meta_capsule(
            2, "sha256:abc",
            {"telegram_file_id": "f1", "webdav_url": "https://u:p@host/x"}))
        self.assertEqual(doc["bus_pointers"], {"telegram_file_id": "f1"})

    def test_meta_capsule_rejects_oversize_digest(self):
        # Allowed ids are capped at 256 chars, so a huge header cannot be built
        # from sanitized pointers; an oversize digest is rejected outright.
        with self.assertRaises(ValueError):
            storage.meta_capsule(1, "d" * (storage.ARWEAVE_HEADER_MAX + 1))

    def test_meta_capsule_is_uploadable(self):
        path = self._tmp(storage.meta_capsule(3, "sha256:def", {"arweave_tx_id": "prev"}))
        self.assertEqual(storage.upload(path, "arweave://"),
                         f"arweave://{self.state.reply_id}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
