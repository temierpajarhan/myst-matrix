#!/usr/bin/env python3
"""Structural checks for the crypto-only SDL render (no akt binary needed).

`akt sdl validate` stays the final gate in CI; these checks fail fast on the
rules from the spec: pure crypto-only profile (ocean + layer1), no NET_ADMIN,
no Web2 tokens, 2Gi memory / 2.0 cpu for ocean, public P2P ports 9000/9001 and
HTTP API 8000, and a valid YAML document after rendering.
"""
import hashlib
import hmac
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "matrix"))

import orchestrator  # noqa: E402

try:
    import yaml
except Exception:  # pragma: no cover - CI installs PyYAML for this test
    yaml = None

STATE_KEY = "test-state-key-0123456789abcdef0123456789"


def make_cfg(**env):
    old = dict(os.environ)
    for name in ("CRYPTO_ONLY", "OCEAN_IMAGE", "LAYER1_IMAGE", "OCEAN_PRIVATE_KEY",
                 "ALLOWED_ADMINS", "RPCS", "CAPSULE_BUS", "MYST_SDK_TOKEN", "UR_JWT_B64",
                 "BITPING_EMAIL", "BITPING_PASSWORD", "IMAGE"):
        os.environ.pop(name, None)
    os.environ.update(env)
    try:
        return orchestrator.Config(dry_run=True)
    finally:
        os.environ.clear()
        os.environ.update(old)


class CryptoOnlySdlTest(unittest.TestCase):
    def render(self, **env):
        env.setdefault("STATE_KEY", STATE_KEY)
        cfg = make_cfg(**env)
        cfg.ocean_image = env.get("OCEAN_IMAGE", "oceanprotocol/ocean-node:6.2.0")
        cfg.layer1_image = env.get("LAYER1_IMAGE", "ghcr.io/example/myst-mutator:test")
        drv = orchestrator.AkashConsoleDriver("akash-console:zero", cfg)
        return cfg, drv.render_sdl("node-01", {"STATE_URL": "", "STATE_PUSH_URL": ""})

    @unittest.skipIf(yaml is None, "PyYAML is not installed")
    def test_crypto_profile_has_ocean_and_layer1(self):
        cfg, text = self.render()
        doc = yaml.safe_load(text)
        self.assertEqual(set(doc["services"]), {"ocean", "layer1"})
        ocean = doc["services"]["ocean"]
        self.assertEqual(ocean["image"], "oceanprotocol/ocean-node:6.2.0")
        env = "\n".join(ocean["env"])
        expected_key = "0x" + hmac.new(STATE_KEY.encode(), b"ocean:node-01",
                                       hashlib.sha256).hexdigest()
        self.assertIn("PRIVATE_KEY=" + expected_key, env)
        self.assertEqual(expected_key, cfg.ocean_key("node-01"))
        self.assertIn("DB_TYPE=sqlite", env)
        self.assertIn("DB_PATH=/usr/src/app/databases", env)
        self.assertIn('ALLOWED_ADMINS=["0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5"]', env)
        self.assertIn("HTTP_API_PORT=8000", env)
        self.assertIn("P2P_ipV4BindTcpPort=9000", env)
        self.assertIn("P2P_ipV4BindWsPort=9001", env)
        self.assertIn("PAYMENT_NETWORK=base", env)
        self.assertIn('RPCS={"8453"', env)
        ports = {item["port"] for item in ocean["expose"]}
        self.assertEqual(ports, {8000, 9000, 9001})
        for item in ocean["expose"]:
            self.assertEqual(item["to"], [{"global": True}])
        res = ocean["resources"]
        self.assertEqual(res["cpu"]["units"], 2.0)
        self.assertEqual(res["memory"]["size"], "2Gi")
        self.assertEqual(res["storage"]["size"], "2Gi")
        layer1 = doc["services"]["layer1"]
        self.assertEqual(layer1["image"], "ghcr.io/example/myst-mutator:test")
        joined = " ".join(layer1["args"]) + "\n" + "\n".join(layer1["env"])
        self.assertIn("/layer1-bridge", joined)
        self.assertIn("swarm-tick", joined)
        self.assertIn("cfc_granule.wasm", joined)
        self.assertIn("cfc_state.bin", joined)
        self.assertIn("OCEAN_HEALTH_URL=http://ocean:8000,http://127.0.0.1:8000", joined)
        self.assertIn("tr ',' ' '", joined)
        self.assertIn("'version'", orchestrator.OCEAN_HEALTH_PY)
        self.assertIn("split(',')", orchestrator.OCEAN_HEALTH_PY)
        self.assertEqual(doc["deployment"]["ocean"]["akash"]["count"], 1)
        self.assertEqual(doc["deployment"]["layer1"]["akash"]["count"], 1)
        pricing = doc["profiles"]["placement"]["akash"]["pricing"]
        self.assertEqual(pricing["ocean"]["denom"], "uact")
        self.assertEqual(pricing["layer1"]["denom"], "uact")
        self.assertNotIn("NET_ADMIN", text)
        self.assertNotIn(":latest", text)
        self.assertNotIn("{{", text)
        for web2 in ("MYST_SDK_TOKEN", "BITPING", "UR_JWT", "UR_AUTH", "AKASH_API_KEY",
                     "CLOUDFLARE", "GEMINI"):
            self.assertNotIn(web2, text)

    @unittest.skipIf(yaml is None, "PyYAML is not installed")
    def test_secrets_are_redacted_in_dry_run_preview(self):
        cfg = make_cfg(STATE_KEY=STATE_KEY, OCEAN_PRIVATE_KEY="0x" + "ab" * 32)
        drv = orchestrator.AkashConsoleDriver("akash-console:zero", cfg)
        text = drv.render_sdl("node-01", {}, redact=True)
        self.assertNotIn("ab" * 32, text)
        self.assertNotIn(STATE_KEY, text)
        self.assertIn("REDACTED", text)
        self.assertNotIn("{{", text)

    def test_ocean_key_env_override(self):
        cfg = make_cfg(STATE_KEY=STATE_KEY, OCEAN_PRIVATE_KEY="cd" * 32)
        self.assertEqual(cfg.ocean_key("node-01"), "0x" + "cd" * 32)

    def test_active_streams_include_ocean_in_crypto_only(self):
        cfg = make_cfg(STATE_KEY=STATE_KEY)
        orch = orchestrator.Orchestrator(cfg)
        self.assertEqual(orch.active_streams(), ["myst", "ocean"])
        cfg.ur_jwt_b64 = "x"
        self.assertEqual(orch.active_streams(), ["myst", "ocean", "urnetwork"])
        cfg.bitping_email = "a@b.c"
        cfg.bitping_password = "pw"
        self.assertEqual(orch.active_streams(), ["myst", "ocean", "urnetwork", "bitping"])

    def test_defaults_capsule_bus_and_rpcs(self):
        cfg = make_cfg(STATE_KEY=STATE_KEY)
        self.assertTrue(cfg.crypto_only)
        self.assertEqual(cfg.capsule_bus.split(","),
                         ["iroh-gossip", "nostr://", "arweave://", "skale://CommitAnchor"])
        self.assertIn("8453", cfg.rpcs)
        self.assertIn("DA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5", cfg.allowed_admins)
        self.assertEqual(cfg.ocean_health_url, "http://127.0.0.1:8000")

    def test_cloud_init_runs_ocean_node_with_myst(self):
        with open(os.path.join(ROOT, "matrix", "cloud-init.yaml.tpl"), encoding="utf-8") as fh:
            text = fh.read()
        myst_block = text.split("docker run -d --name myst-mutator")[1].split("docker run -d --name ocean-node")[0]
        self.assertIn("NET_ADMIN", myst_block)
        ocean_block = text.split("docker run -d --name ocean-node")[1].split("docker run -d --name urnetwork")[0]
        self.assertNotIn("NET_ADMIN", ocean_block)
        self.assertIn("--cap-drop ALL", ocean_block)
        self.assertIn("--user node --entrypoint /usr/bin/dumb-init", ocean_block)
        self.assertNotIn("-p ", ocean_block)
        self.assertIn("/run/myst-tmpfs/ocean-db,destination=/usr/src/app/databases", ocean_block)
        self.assertIn("mode=0700,exec", text)
        self.assertIn("chmod 1777 /run/myst-tmpfs/ocean-db", text)
        # Explicit separation: myst-mutator tmpfs carries exec; ocean-db is 1777.
        myst_tmpfs_line = [ln for ln in text.splitlines()
                           if "mount -t tmpfs" in ln][0]
        self.assertIn("mode=0700,exec", myst_tmpfs_line)
        self.assertNotIn("mode=1777", myst_tmpfs_line)
        ocean_chmod_line = [ln for ln in text.splitlines()
                            if "chmod 1777 /run/myst-tmpfs/ocean-db" in ln][0]
        self.assertIn("chmod 1777", ocean_chmod_line)
        # tmpfs root itself is 0700 (no world access), ocean-db is the only 1777 dir.
        self.assertIn("chmod 700 /run/myst-tmpfs /run/myst-tmpfs/urnetwork", text)
        self.assertIn("/opt/ocean.env", text)
        self.assertIn("PRIVATE_KEY=${ocean_private_key}", text)
        for token in ("net.core.rmem_max=26214400", "net.core.wmem_max=26214400",
                      "net.core.default_qdisc=fq", "modprobe tcp_bbr",
                      "net.ipv4.tcp_congestion_control=bbr"):
            self.assertIn(token, text)
        self.assertIn("DB_TYPE=sqlite", text)
        self.assertIn("P2P_ipV4BindTcpPort=9000", text)
        self.assertIn("P2P_ipV4BindWsPort=9001", text)
        self.assertIn("HTTP_API_PORT=8000", text)
        self.assertIn("iptables -I INPUT 1 -p tcp --dport 9000:9001 -j ACCEPT", text)
        self.assertIn("iptables -I INPUT 1 -p tcp --dport 8000 -j ACCEPT", text)
        self.assertLess(text.index("iptables -I INPUT 1 -p tcp --dport 9000:9001"),
                        text.index("netfilter-persistent save"))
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
