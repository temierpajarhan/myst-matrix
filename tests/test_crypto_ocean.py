#!/usr/bin/env python3
"""Crypto-only contour tests: ocean-node KDF, ocean-db in the state bundle, dispatch."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "matrix"))

import bundle  # noqa: E402
import nodecfg  # noqa: E402

STATE_KEY = "unit-test-state-key-0123456789-abcdefghijklmnopqrstuvwxyz"


class OceanKdfTest(unittest.TestCase):
    def setUp(self):
        self._env = dict(os.environ)
        os.environ["STATE_KEY"] = STATE_KEY
        os.environ["NODE_ID"] = "node-03"
        os.environ.pop("OCEAN_PRIVATE_KEY", None)
        os.environ.pop("ARWEAVE_ED25519_KEY", None)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)

    def test_ocean_key_is_kdf_from_state_key(self):
        import hashlib
        import hmac
        key = nodecfg.ocean_key()
        expected = "0x" + hmac.new(STATE_KEY.encode(), b"ocean:node-03",
                                   hashlib.sha256).hexdigest()
        self.assertEqual(key, expected)
        self.assertEqual(len(key), 66)
        self.assertTrue(key.startswith("0x"))

    def test_ocean_key_env_override(self):
        os.environ["OCEAN_PRIVATE_KEY"] = "ab" * 32
        self.assertEqual(nodecfg.ocean_key(), "0x" + "ab" * 32)

    def test_arweave_key_kdf(self):
        key = nodecfg.arweave_key()
        self.assertEqual(len(key), 64)
        self.assertNotEqual(key, nodecfg.ocean_key()[2:])


class OceanBundleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ocean-bundle-test-")
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self._saved = {name: getattr(bundle, name) for name in (
            "TMPFS_DIR", "LAYER1_STATE_DIR", "STATE_URL", "STATE_PUSH_URL")}
        self._saved_funcs = {name: getattr(bundle, name) for name in (
            "_tar_zstd_pack", "_tar_zstd_unpack", "storage")}

    def tearDown(self):
        for name, value in self._saved.items():
            setattr(bundle, name, value)
        for name, value in self._saved_funcs.items():
            setattr(bundle, name, value)

    def test_push_packs_ocean_db_and_layer1_artifacts(self):
        tmpfs = os.path.join(self.tmp, "tmpfs")
        os.makedirs(os.path.join(tmpfs, "ocean-db"))
        with open(os.path.join(tmpfs, "ocean-db", "ocean.sqlite"), "wb") as fh:
            fh.write(b"sqlite-ocean-db")
        os.makedirs(os.path.join(tmpfs, "keystore"))
        with open(os.path.join(tmpfs, "keystore", "key.json"), "wb") as fh:
            fh.write(b"{}")
        layer1_dir = os.path.join(self.tmp, "layer1")
        os.makedirs(layer1_dir)
        with open(os.path.join(layer1_dir, "cfc_state-node-03.bin"), "wb") as fh:
            fh.write(b"memory")
        bin_src = os.path.join(self.tmp, "layer1-bridge")
        with open(bin_src, "wb") as fh:
            fh.write(b"#!/bin/sh\n")
        wasm_src = os.path.join(self.tmp, "cfc_granule.wasm")
        with open(wasm_src, "wb") as fh:
            fh.write(b"\0asm")

        bundle.TMPFS_DIR = tmpfs
        bundle.LAYER1_STATE_DIR = layer1_dir
        bundle.STATE_PUSH_URL = "http://example.invalid/bundle.age"
        bundle.LAYER1_ARTIFACTS = ((bin_src, "layer1-bridge", 0o755),
                                   (wasm_src, "cfc_granule.wasm", 0o644))

        packed = {}

        def fake_pack(src_dir, dst):
            packed["src"] = src_dir
            for base, _dirs, files in os.walk(src_dir):
                for name in files:
                    packed.setdefault("files", set()).add(
                        os.path.relpath(os.path.join(base, name), src_dir))
            with open(dst, "wb") as fh:
                fh.write(b"fake-tar-zstd")

        class FakeStorage:
            @staticmethod
            def resolve_identity():
                return "AGE-SECRET-KEY-1PLACEHOLDER"

            @staticmethod
            def encrypt(src, dst, identity):
                with open(dst, "wb") as fh:
                    fh.write(b"age-encryption.org/v1\n")

            @staticmethod
            def upload(path, url):
                return url

        bundle._tar_zstd_pack = fake_pack
        bundle.storage = FakeStorage
        self.assertEqual(bundle.push(), 0)
        self.assertIn(os.path.join("ocean-db", "ocean.sqlite"), packed["files"])
        self.assertIn(os.path.join("keystore", "key.json"), packed["files"])
        self.assertIn(os.path.join(".layer1-state", "cfc_state-node-03.bin"), packed["files"])
        self.assertIn(os.path.join(".layer1-state", "cfc_granule.wasm"), packed["files"])

    def test_pull_restores_ocean_db_and_layer1_artifacts(self):
        tmpfs = os.path.join(self.tmp, "tmpfs-pull")
        layer1_dir = os.path.join(self.tmp, "layer1-pull")
        bundle.TMPFS_DIR = tmpfs
        bundle.LAYER1_STATE_DIR = layer1_dir
        bundle.STATE_URL = "http://example.invalid/bundle.age"
        bundle.LAYER1_ARTIFACTS = (("/opt/layer1/layer1-bridge", "layer1-bridge", 0o755),
                                   ("/opt/layer1/cfc_granule.wasm", "cfc_granule.wasm", 0o644))

        def fake_unpack(src, dst):
            os.makedirs(os.path.join(dst, "ocean-db"), exist_ok=True)
            with open(os.path.join(dst, "ocean-db", "ocean.sqlite"), "wb") as fh:
                fh.write(b"restored-db")
            os.makedirs(os.path.join(dst, ".layer1-state"), exist_ok=True)
            with open(os.path.join(dst, ".layer1-state", "cfc_state-node-03.bin"), "wb") as fh:
                fh.write(b"memory")
            with open(os.path.join(dst, ".layer1-state", "layer1-bridge"), "wb") as fh:
                fh.write(b"#!/bin/sh\n")
            with open(os.path.join(dst, ".layer1-state", "cfc_granule.wasm"), "wb") as fh:
                fh.write(b"\0asm")

        class FakeStorage:
            @staticmethod
            def resolve_identity():
                return "AGE-SECRET-KEY-1PLACEHOLDER"

            @staticmethod
            def download(url, dest):
                with open(dest, "wb") as fh:
                    fh.write(b"age-encryption.org/v1\n")

            @staticmethod
            def decrypt(src, dst, identity):
                with open(dst, "wb") as fh:
                    fh.write(b"fake")

        bundle._tar_zstd_unpack = fake_unpack
        bundle.storage = FakeStorage
        self.assertEqual(bundle.pull(), 0)
        self.assertTrue(os.path.isfile(os.path.join(tmpfs, "ocean-db", "ocean.sqlite")))
        self.assertTrue(os.path.isfile(os.path.join(layer1_dir, "cfc_state-node-03.bin")))
        self.assertTrue(os.access(os.path.join(layer1_dir, "layer1-bridge"), os.X_OK))
        self.assertTrue(os.path.isfile(os.path.join(layer1_dir, "cfc_granule.wasm")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
