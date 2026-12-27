#!/usr/bin/env python3
"""The state bundle must carry the URnetwork JWT (/root/.urnetwork -> TMPFS_DIR/urnetwork)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "matrix"))

import bundle  # noqa: E402

HAS_ZSTD = shutil.which("zstd") is not None and shutil.which("tar") is not None


@unittest.skipUnless(HAS_ZSTD, "tar/zstd are required")
class BundleUrnetworkTest(unittest.TestCase):
    def test_urnetwork_jwt_is_packed_into_bundle(self):
        tmpfs = tempfile.mkdtemp(prefix="tmpfs-")
        out = tempfile.mkdtemp(prefix="bundle-out-")
        self.addCleanup(shutil.rmtree, tmpfs, True)
        self.addCleanup(shutil.rmtree, out, True)
        os.makedirs(os.path.join(tmpfs, "urnetwork"))
        os.makedirs(os.path.join(tmpfs, "keystore"))
        with open(os.path.join(tmpfs, "urnetwork", "jwt"), "w") as fh:
            fh.write("jwt-token-value")
        with open(os.path.join(tmpfs, "keystore", "node.dat"), "w") as fh:
            fh.write("keystore")

        captured = {}

        def fake_upload(path, url):
            captured["path"] = path
            captured["url"] = url
            shutil.copyfile(path, os.path.join(out, "pushed.bin"))
            return url

        with mock.patch.object(bundle, "TMPFS_DIR", tmpfs), \
                mock.patch.object(bundle, "STATE_PUSH_URL", "arweave://"), \
                mock.patch.dict(os.environ, {"STATE_KEY": "test-state-key-0123456789abcdef"}), \
                mock.patch.object(bundle.storage, "encrypt",
                                  side_effect=lambda src, dst, identity: shutil.copyfile(src, dst)), \
                mock.patch.object(bundle.storage, "upload", side_effect=fake_upload):
            self.assertEqual(bundle.push(), 0)

        self.assertEqual(captured["url"], "arweave://")
        tar_zst = os.path.join(out, "pushed.bin")
        unpacked = subprocess.run(["zstd", "-d", "-c", tar_zst], capture_output=True)
        listing = subprocess.run(["tar", "-tf", "-"], input=unpacked.stdout,
                                 capture_output=True)
        names = listing.stdout.decode("utf-8", "replace")
        self.assertIn("./urnetwork/jwt", names)
        self.assertIn("./keystore/node.dat", names)
        self.assertNotIn("./logs", names)


if __name__ == "__main__":
    unittest.main(verbosity=2)
