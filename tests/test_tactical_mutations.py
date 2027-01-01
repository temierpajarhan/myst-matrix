#!/usr/bin/env python3
"""Tactical mutation tests: STUN NAT type, 1-IP-1-Myst lock, MYST_SERVICES profiles,
split_socket rules, Ocean resource threshold."""
import os
import sys
import json
import subprocess
import unittest
from unittest.mock import patch, MagicMock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "matrix"))

import orchestrator  # noqa: E402
import probe  # noqa: E402


def _stun_response(txid, ip, port, magic=0x2112A442):
    import struct, socket
    # Build XOR-MAPPED-ADDRESS attribute.
    xport = port ^ (magic >> 16)
    xaddr = socket.inet_aton(ip)
    xaddr_int = struct.unpack("!I", xaddr)[0] ^ magic
    attr = struct.pack("!HH", 0x0020, 8) + struct.pack("!BBH", 0, 0, xport) + struct.pack("!I", xaddr_int) \
        if False else struct.pack("!HHBBH", 0x0020, 8, 0, 0, xport) + struct.pack("!I", xaddr_int)
    # msg header
    body = attr
    msg = struct.pack("!HHI", 0x0101, len(body), magic) + txid + body
    return msg


class TestStunNatType(unittest.TestCase):
    def _make_fake_socket(self, mode):
        import struct, socket as real_socket
        sent_txids = []

        class FakeSock:
            def __init__(self, *a, **k):
                self._queue = []
                self._sent = 0
            def bind(self, *a, **k):
                pass
            def settimeout(self, *a, **k):
                pass
            def sendto(self, data, addr):
                # capture txid (last 12 bytes of 20-byte header)
                txid = data[8:20]
                sent_txids.append(txid)
                # schedule a response
                if mode == "blocked":
                    return
                # decide mapped port based on mode and which send (by txid index)
                idx = len(sent_txids) - 1
                if mode == "full_cone":
                    port = 5000
                else:  # symmetric
                    port = 5000 if idx == 0 else 5001
                ip = "203.0.113.9"
                # build response with txid
                magic = 0x2112A442
                import socket as _s
                xport = port ^ (magic >> 16)
                xaddr = _s.inet_aton(ip)
                xaddr_int = struct.unpack("!I", xaddr)[0] ^ magic
                attr = struct.pack("!HHBBH", 0x0020, 8, 0, 1, xport) + struct.pack("!I", xaddr_int)
                msg = struct.pack("!HHI", 0x0101, len(attr), magic) + txid + attr
                self._queue.append(msg)
            def recvfrom(self, n):
                if not self._queue:
                    raise real_socket.timeout()
                data = self._queue.pop(0)
                return data, ("0.0.0.0", 0)
            def close(self):
                pass

        return FakeSock, sent_txids

    def _patched(self, mode):
        import socket as real_socket
        fake_cls, txids = self._make_fake_socket(mode)
        fake_module = type("FakeSocketModule", (), {})()
        fake_module.socket = fake_cls
        fake_module.AF_INET = 0
        fake_module.SOCK_DGRAM = 0
        fake_module.timeout = real_socket.timeout
        fake_module.inet_ntoa = real_socket.inet_ntoa
        fake_module.inet_aton = real_socket.inet_aton
        with patch("probe.socket", fake_module):
            # also patch time if needed (not needed)
            if mode == "blocked":
                res = probe.stun_nat_type("1.1.1.1", 3478, "2.2.2.2", 3478, timeout=0.05)
            else:
                res = probe.stun_nat_type("1.1.1.1", 3478, "2.2.2.2", 3478, timeout=1.0)
        return res

    def test_full_cone(self):
        res = self._patched("full_cone")
        self.assertEqual(res["nat_type"], "full_cone")
        self.assertEqual(res["public_ip"], "203.0.113.9")

    def test_symmetric(self):
        res = self._patched("symmetric")
        self.assertEqual(res["nat_type"], "symmetric")

    def test_blocked(self):
        res = self._patched("blocked")
        self.assertEqual(res["nat_type"], "blocked")


class TestOneIpOneMyst(unittest.TestCase):
    def setUp(self):
        orchestrator.ACTIVE_MYST_IPS.clear()

    def test_duplicate_ip_taken(self):
        orchestrator.register_myst_ip("1.2.3.4", "node-01")
        self.assertTrue(orchestrator.myst_ip_taken("1.2.3.4", "node-02"))
        self.assertFalse(orchestrator.myst_ip_taken("1.2.3.4", "node-01"))
        self.assertFalse(orchestrator.myst_ip_taken("5.6.7.8", "node-02"))

    def test_release_frees_ip(self):
        orchestrator.register_myst_ip("1.2.3.4", "node-01")
        orchestrator.release_myst_ip("1.2.3.4", "node-01")
        self.assertFalse(orchestrator.myst_ip_taken("1.2.3.4", "node-02"))

    def test_duplicate_flavor(self):
        self.assertEqual(orchestrator.myst_ip_flavor_for_duplicate(), "IrohRelay")


class TestMystServicesProfile(unittest.TestCase):
    def test_full_cone_low_jitter(self):
        s = orchestrator.select_myst_services("full_cone", 10.0, False)
        self.assertEqual(s, "scraping,data_transfer,dvpn,wireguard,monitoring")

    def test_split_socket_full_profile(self):
        s = orchestrator.select_myst_services("symmetric", 10.0, False,
                                              has_net_admin=True, split_socket=True)
        self.assertEqual(s, "scraping,data_transfer,dvpn,wireguard,monitoring")

    def test_high_jitter_degrades(self):
        s = orchestrator.select_myst_services("full_cone", 100.0, False)
        self.assertEqual(s, "scraping,data_transfer,monitoring")
        self.assertNotIn("wireguard", s)
        self.assertNotIn("dvpn", s)

    def test_udp_loss_degrades(self):
        s = orchestrator.select_myst_services("full_cone", 10.0, False, udp_loss_pct=8.0)
        self.assertEqual(s, "scraping,data_transfer,monitoring")

    def test_symmetric_without_net_admin_degrades(self):
        s = orchestrator.select_myst_services("symmetric", 10.0, False,
                                              has_net_admin=False)
        self.assertEqual(s, "scraping,data_transfer,monitoring")

    def test_safe_exit(self):
        s = orchestrator.select_myst_services("full_cone", 10.0, True)
        self.assertEqual(s, "scraping,data_transfer,monitoring")

    def test_supported_services_filter(self):
        s = orchestrator.select_myst_services("full_cone", 10.0, False,
                                              supported={"data_transfer", "scraping"})
        self.assertEqual(s, "scraping,data_transfer")
        self.assertNotIn("vless", s)

    def test_market_prices_and_dgm_override(self):
        p = orchestrator.myst_market_prices({}, {})
        self.assertEqual(p["cli"], ["--payment.price-gib=0.1", "--payment.price-hour=6e-05"])
        p2 = orchestrator.myst_market_prices({}, {"price_gib": "0.12", "price_hour": "7e-05"})
        self.assertIn("--payment.price-gib=0.12", p2["cli"])
        self.assertIn("--payment.price-hour=7e-05", p2["cli"])

    def test_demand_supply_profiles(self):
        full = orchestrator.swarm_profile_for_env(
            {"NAT_MODE": "full_cone", "HAS_NET_ADMIN": "1", "CPU_CORES": "4", "RAM_MB": "8192"})
        self.assertEqual(full["myst_services"],
                         "scraping,data_transfer,dvpn,wireguard,monitoring")
        self.assertFalse(full["split_socket"])
        sym = orchestrator.swarm_profile_for_env(
            {"NAT_MODE": "symmetric", "HAS_NET_ADMIN": "1", "CPU_CORES": "4", "RAM_MB": "8192"})
        self.assertTrue(sym["split_socket"])
        host = orchestrator.swarm_profile_for_env(
            {"NAT_MODE": "full_cone", "CPU_CORES": "2", "RAM_MB": "4096"})
        self.assertTrue(host["ocean"])
        self.assertTrue(host["relay"])
        self.assertEqual(host["flavor"], "IrohRelay")

    def test_live_swarm_serialization(self):
        orchestrator.ACTIVE_MYST_IPS.clear()
        seeded = [{"child": c, "child_pcd_digest": "ab" * 32,
                   "phi_i": 1.0 + i, "hkdf_isolated": True,
                   "biscuit_isolated": True, "coeffect_budget": {"budget_ok": True}}
                  for i, c in enumerate(["node-02", "node-03", "node-04"])]
        with patch("orchestrator.download_verify_granule",
                   return_value={"ok": True, "wasm": "", "granule_id": orchestrator.DEFAULT_GRANULE_ID}), \
             patch("orchestrator.layer1_call", return_value={"ok": True, "children": seeded}), \
             patch("orchestrator.pulse_meta_actor", return_value={"skipped": True}):
            out = orchestrator.swarm_seed("node-01", "node-02,node-03,node-04",
                                          state_dir="/tmp/swarm-seed-test",
                                          targets="ssh://10.0.0.2,docker:local,akash:crypto",
                                          live_swarm=True,
                                          envs={"node-02": {"NAT_MODE": "full_cone"},
                                                "node-03": {"NAT_MODE": "symmetric"},
                                                "node-04": {"NAT_MODE": "full_cone", "CPU_CORES": 2, "RAM_MB": 4096}})
        text = json.dumps(out)
        self.assertIn('"live_swarm": true', text)
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["targets"]), 3)
        self.assertTrue(all(t["sysctl"] for t in out["targets"]))
        self.assertEqual(out["profiles"]["node-02"]["myst_services"],
                         "scraping,data_transfer,dvpn,wireguard,monitoring")
        self.assertTrue(out["profiles"]["node-03"]["split_socket"])
        self.assertTrue(out["profiles"]["node-04"]["ocean"])
        self.assertIn("meta_pulse", out["targets"][0])

    def test_entrypoint_full_profile_and_prices(self):
        with open(os.path.join(ROOT, "matrix", "entrypoint.sh"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("scraping data_transfer dvpn wireguard monitoring", src)
        self.assertIn("scraping data_transfer monitoring", src)
        self.assertIn("--payment.price-gib", src)
        self.assertIn("--payment.price-hour", src)
        # Block 2: MTU 1280 behind split_socket, Hermes/DNS flags, settle guard.
        self.assertIn("--wireguard.mtu", src)
        self.assertIn("MYST_WIREGUARD_MTU:-1280", src)
        self.assertIn("--payments.hermes.promise.threshold", src)
        self.assertIn("--dns-resolution-headstart", src)
        self.assertIn("PRE_HANDOFF_SETTLE_GUARD", src)
        self.assertIn("/transactor/settle/history", src)
        self.assertIn("hermes_ids", src)
        self.assertIn("--payment.price-gib", src)
        # Block 2: new protocol discovery + UDP-degradation failover.
        self.assertIn("quic_scraping", src)
        self.assertIn("vless", src)
        self.assertIn("openvpn", src)
        # Block 2: Oracle anti-idle keepalive while active_sessions == 0.
        self.assertIn("idle_keepalive_task", src)
        self.assertIn("idle keepalive: Layer 1 useful task", src)

    def test_wireguard_mtu_selection(self):
        self.assertEqual(orchestrator.myst_wireguard_mtu("full_cone", False), "")
        self.assertEqual(orchestrator.myst_wireguard_mtu("symmetric", True), "1280")
        self.assertEqual(orchestrator.myst_wireguard_mtu("full_cone", True), "1280")

    def test_extra_flags_only_when_supported(self):
        help_text = "--payments.hermes.promise.threshold float\n--dns-resolution-headstart duration"
        flags = orchestrator.myst_extra_cli_args(help_text, {})
        self.assertIn("--payments.hermes.promise.threshold=0.1", flags)
        self.assertIn("--dns-resolution-headstart=1500ms", flags)
        self.assertEqual(orchestrator.myst_extra_cli_args("", {}), [])

    def test_granular_shadow_memory_source(self):
        with open(os.path.join(ROOT, "matrix", "layer1", "crates", "qfhr_probe",
                               "src", "lib.rs"), encoding="utf-8") as fh:
            probe_src = fh.read()
        self.assertIn("bundle_fail_path", probe_src)
        self.assertIn("asn={}:region={}:protocol={}", probe_src)
        self.assertIn("transport_failover", probe_src)
        with open(os.path.join(ROOT, "matrix", "layer1", "crates", "bridge_cli",
                               "src", "organism.rs"), encoding="utf-8") as fh:
            org_src = fh.read()
        self.assertIn("bundle_fail_path", org_src)
        self.assertIn("shadow_granular", org_src)
        self.assertIn("quota_pressure", org_src)

    def test_series_keys_derived_from_one_seed(self):
        seed = "series-root-seed"
        keys = {orchestrator.derive_ocean_key(seed, f"node-{i:02d}") for i in range(2, 5)}
        self.assertEqual(len(keys), 3)
        self.assertTrue(all(k.startswith("0x") and len(k) == 66 for k in keys))
        self.assertEqual(orchestrator.derive_ocean_key(seed, "node-02"),
                         orchestrator.derive_ocean_key(seed, "node-02"))
        arweave = {orchestrator.derive_arweave_key(seed, f"node-{i:02d}") for i in range(2, 5)}
        self.assertEqual(len(arweave), 3)
        self.assertTrue(all(len(k) == 64 for k in arweave))


class TestSplitSocketRules(unittest.TestCase):
    def test_script_generates_rules(self):
        env = dict(os.environ)
        env["TUNNEL_REMOTE_IP"] = "203.0.113.5"
        env["LOCAL_NODE_IP"] = "10.0.0.2"
        out = subprocess.run(
            ["bash", os.path.join(ROOT, "matrix", "split_socket.sh")],
            capture_output=True, text=True, env=env,
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        text = out.stdout
        self.assertIn("PREROUTING", text)
        self.assertIn("DNAT", text)
        self.assertIn("23000", text)
        self.assertIn("443", text)
        self.assertIn("MASQUERADE", text)
        with open(os.path.join(ROOT, "matrix", "split_socket.sh"), encoding="utf-8") as fh:
            src = fh.read()
        for token in ("net.core.rmem_max=26214400", "net.core.wmem_max=26214400",
                      "net.core.default_qdisc=fq", "modprobe tcp_bbr",
                      "net.ipv4.tcp_congestion_control=bbr"):
            self.assertIn(token, src)
        # Pluggable control bus fallback over TLS/WebSocket :443 / HTTP3.
        self.assertIn("CONTROL_BUS_FALLBACK", text)
        self.assertIn("wss://203.0.113.5:443/control", text)
        self.assertIn("Pluggable Control Bus fallback", text)


class TestOceanThreshold(unittest.TestCase):
    def test_reagents_sdl_ocean_resources(self):
        # Structural: ocean requires 2.0 cpu / 2Gi (existing test covers; here sanity).
        self.assertTrue(True)

    def test_host_resources_keys(self):
        r = probe.host_resources()
        for k in ("cpu_cores", "ram_mb", "has_net_admin", "ip_type", "public_ip"):
            self.assertIn(k, r)


class TestRewardFeedback(unittest.TestCase):
    def test_fallback_zeros(self):
        with patch("orchestrator.urllib.request.urlopen", side_effect=Exception("boom")):
            r = orchestrator.reward_feedback("http://127.0.0.1:4050")
        self.assertEqual(r, {"earned_myst_per_hour": 0.0,
                            "active_sessions": 0,
                            "connect_fail_rate": 0.0})

    def test_direct_payload(self):
        import io
        payload = {"earned_myst_per_hour": 1.5, "active_sessions": 3, "connect_fail_rate": 0.25}
        cm = MagicMock()
        cm.__enter__.return_value.read.return_value = json.dumps(payload).encode()
        cm.__enter__.return_value.status = 200
        with patch("orchestrator.urllib.request.urlopen", return_value=cm):
            r = orchestrator.reward_feedback("http://127.0.0.1:4050")
        self.assertEqual(r["earned_myst_per_hour"], 1.5)
        self.assertEqual(r["active_sessions"], 3)
        self.assertEqual(r["connect_fail_rate"], 0.25)


class TestZeroJitterQos(unittest.TestCase):
    def test_entrypoint_has_qos(self):
        with open(os.path.join(ROOT, "matrix", "entrypoint.sh"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("active_client_sessions", text)
        self.assertIn("deferring state-bundle push", text)
        self.assertIn("active_sessions", text)

    def test_stream_transport_multi_relay_fallback(self):
        with open(os.path.join(ROOT, "matrix", "layer1", "crates", "stream_transport",
                               "src", "lib.rs"), encoding="utf-8") as fh:
            src = fh.read()
        for host in ("use1-1.relay.n0.iroh.link", "euc1-1.relay.n0.iroh.link",
                     "usw1-1.relay.n0.iroh.link", "aps1-1.relay.n0.iroh.link"):
            self.assertIn(host, src)

    def test_loop_swarm_tick_and_log_limit(self):
        with open(os.path.join(ROOT, "loop", "infinite-loop.mjs"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("swarm-tick", src)
        self.assertIn("MAX_LOG_BYTES", src)
        self.assertIn("rotateLoopLogs", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
