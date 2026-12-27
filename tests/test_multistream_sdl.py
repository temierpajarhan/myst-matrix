#!/usr/bin/env python3
"""Structural checks for the multi-stream Layer-0 SDL render (no akt binary needed).

`akt sdl validate` stays the final gate in CI; these checks fail fast on the
rules from the spec: 0 published ports for urnetwork/bitping, no NET_ADMIN,
512Mi-1Gi memory, and a valid YAML document after rendering.
"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "matrix"))

import orchestrator  # noqa: E402

try:
    import yaml
except Exception:  # pragma: no cover - CI installs PyYAML for this test
    yaml = None


def make_cfg(**env):
    old = dict(os.environ)
    os.environ.update(env)
    try:
        return orchestrator.Config(dry_run=True)
    finally:
        os.environ.clear()
        os.environ.update(old)


class MultiStreamSdlTest(unittest.TestCase):
    def render(self, **env):
        cfg = make_cfg(STATE_KEY="test-state-key-0123456789abcdef0123456789", **env)
        cfg.sdk_image = "ghcr.io/example/myst-sdk-client:test"
        cfg.sdk_token = "sdk-token"
        drv = orchestrator.AkashConsoleDriver("akash-console:zero", cfg)
        return cfg, drv.render_sdl("node-01", {"STATE_URL": "", "STATE_PUSH_URL": ""})

    @unittest.skipIf(yaml is None, "PyYAML is not installed")
    def test_all_three_streams_render_valid_yaml(self):
        _cfg, text = self.render(UR_JWT_B64="jwt-base64", BITPING_EMAIL="a@b.c",
                                 BITPING_PASSWORD="pw")
        doc = yaml.safe_load(text)
        self.assertEqual(set(doc["services"]),
                         {"myst-sdk-client", "urnetwork", "bitping"})
        for name in ("urnetwork", "bitping"):
            service = doc["services"][name]
            self.assertNotIn("expose", service)
            self.assertNotIn("NET_ADMIN", str(doc))
            self.assertNotIn("cap", service)
            memory = service["resources"]["memory"]["size"]
            self.assertRegex(str(memory), r"^(512|768|1024)Mi$")
            self.assertEqual(doc["deployment"][name]["akash"]["count"], 1)
            self.assertIn(name, doc["profiles"]["compute"])
            self.assertIn(name, doc["profiles"]["placement"]["akash"]["pricing"])
        self.assertNotIn("{{", text)

    @unittest.skipIf(yaml is None, "PyYAML is not installed")
    def test_streams_are_optional(self):
        _cfg, text = self.render()
        doc = yaml.safe_load(text)
        self.assertEqual(set(doc["services"]), {"myst-sdk-client"})
        self.assertNotIn("urnetwork", doc["deployment"])
        self.assertNotIn("{{", text)

    @unittest.skipIf(yaml is None, "PyYAML is not installed")
    def test_secrets_are_redacted_in_dry_run_preview(self):
        cfg = make_cfg(STATE_KEY="test-state-key-0123456789abcdef0123456789",
                       UR_JWT_B64="very-secret-jwt")
        cfg.sdk_image = "ghcr.io/example/myst-sdk-client:test"
        drv = orchestrator.AkashConsoleDriver("akash-console:zero", cfg)
        text = drv.render_sdl("node-01", {}, redact=True)
        self.assertNotIn("very-secret-jwt", text)
        self.assertIn("REDACTED", text)
        self.assertEqual(orchestrator._sdl_stream_blocks(cfg)["BITPING_SERVICE"], "")

    def test_active_streams_follow_env(self):
        cfg = make_cfg(STATE_KEY="test-state-key-0123456789abcdef0123456789")
        orch = orchestrator.Orchestrator(cfg)
        self.assertEqual(orch.active_streams(), ["myst"])
        cfg.ur_jwt_b64 = "x"
        self.assertEqual(orch.active_streams(), ["myst", "urnetwork"])
        cfg.bitping_email = "a@b.c"
        cfg.bitping_password = "pw"
        self.assertEqual(orch.active_streams(), ["myst", "urnetwork", "bitping"])

    def test_cloud_init_keeps_net_admin_only_on_myst(self):
        with open(os.path.join(ROOT, "matrix", "cloud-init.yaml.tpl"), encoding="utf-8") as fh:
            text = fh.read()
        myst_block = text.split("docker run -d --name myst-mutator")[1].split("docker run -d --name urnetwork")[0]
        self.assertIn("NET_ADMIN", myst_block)
        ur_block = text.split("docker run -d --name urnetwork")[1].split("docker run -d --name bitpingd")[0]
        bitping_block = text.split("docker run -d --name bitpingd")[1]
        for block in (ur_block, bitping_block):
            self.assertNotIn("NET_ADMIN", block)
            self.assertIn("--cap-drop ALL", block)
            self.assertNotIn("-p ", block)
        self.assertIn("/run/myst-tmpfs/urnetwork/jwt", text)
        self.assertIn("base64 -d", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
