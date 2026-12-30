#!/usr/bin/env python3
"""Tests: AutoNAT v2 address matrix, EdgeDensitySwitch, GolemProvider, ν⋈ν̄ wiring."""
import json
import os
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "matrix"))

import probe  # noqa: E402
import quota_navigator  # noqa: E402
import treasury  # noqa: E402
import orchestrator  # noqa: E402


class TestAutoNatV2AddressMatrix(unittest.TestCase):
    def test_matrix_reports_all_paths(self):
        with patch("probe.stun_binding", return_value=False), \
             patch("probe.tcp_ping", return_value=True), \
             patch("probe.ipv6_direct", return_value=True), \
             patch("probe.has_kvm", return_value=False):
            m = probe.address_matrix()
        for key in ("ipv4_udp", "ipv4_tcp443", "ipv6_direct", "ws_http3_443", "has_kvm"):
            self.assertIn(key, m)
        self.assertFalse(m["ipv4_udp"])
        self.assertTrue(m["ipv4_tcp443"])
        self.assertTrue(m["has_any_control_path"])
        self.assertEqual(m["preferred_control"], "masque-ws-443")

    def test_no_udp_still_passes_via_tcp443(self):
        with patch("probe.stun_binding", return_value=False), \
             patch("probe.tcp_ping", side_effect=lambda host, port, timeout=1: port == 443), \
             patch("probe.ipv6_direct", return_value=False), \
             patch("probe.has_kvm", return_value=True):
            m = probe.address_matrix()
        self.assertFalse(m["ipv4_udp"])
        self.assertTrue(m["ws_http3_443"])
        self.assertTrue(m["has_kvm"])
        self.assertTrue(m["has_any_control_path"])

    def test_has_kvm_checks_device_access(self):
        with tempfile.NamedTemporaryFile() as fake:
            os.chmod(fake.name, stat.S_IRUSR | stat.S_IWUSR)
            with patch.dict(os.environ, {"KVM_DEVICE": fake.name}):
                self.assertTrue(probe.has_kvm())
        with patch.dict(os.environ, {"KVM_DEVICE": "/nonexistent/kvm"}):
            self.assertFalse(probe.has_kvm())

    def test_host_resources_include_kvm(self):
        with patch("probe.ip_info", return_value={}), \
             patch("probe.has_kvm", return_value=True):
            r = probe.host_resources()
        self.assertTrue(r["has_kvm"])
        self.assertTrue(r["has_dev_kvm"])

    def test_veilid_hook_optional(self):
        out = orchestrator.veilid_route(b"ping", api_url="")
        self.assertTrue(out["skipped"])
        cm = MagicMock()
        cm.__enter__.return_value.read.return_value = json.dumps({"result": "ok"}).encode()
        with patch("orchestrator.urllib.request.urlopen", return_value=cm) as urlopen:
            out = orchestrator.veilid_route(b"ping", api_url="http://veilid:5959/jsonrpc")
        self.assertTrue(out["ok"])
        self.assertTrue(urlopen.called)


class TestEdgeDensitySwitch(unittest.TestCase):
    def test_allocation_by_cleanliness_and_capacity(self):
        sw = orchestrator.EdgeDensitySwitch()
        a = sw.register("fullcone", "1.2.3.4", quality=1.0,
                        cleanliness=1.0, capacity_mbps=100.0,
                        protocol="wireguard")
        b = sw.register("split-mtu1280", "1.2.3.5", quality=1.0, cleanliness=0.5,
                        capacity_mbps=100.0, mtu="1280", protocol="vless")
        c = sw.register("dirty", "1.2.3.6", quality=0.0, cleanliness=0.1,
                        capacity_mbps=100.0, protocol="wireguard")
        self.assertEqual(a["weight"], 100.0)
        self.assertEqual(b["weight"], 50.0)
        self.assertEqual(c["weight"], 0.0)
        plan = sw.allocate(150.0)
        self.assertFalse(plan["core_bound_to_ip"])
        self.assertEqual(plan["active_sockets"], 2)
        top = plan["allocations"][0]
        self.assertEqual(top["name"], "fullcone")
        self.assertAlmostEqual(top["share"], 2.0 / 3.0, places=4)
        self.assertAlmostEqual(top["density_mbps"], 100.0, places=3)
        second = plan["allocations"][1]
        self.assertEqual(second["name"], "split-mtu1280")
        self.assertAlmostEqual(second["density_mbps"], 50.0, places=3)
        # Socket id is opaque: the core routes by id, not by an IP literal.
        self.assertEqual(len(a["socket_id"]), 16)
        self.assertNotIn("1.2.3.4", a["socket_id"])

    def test_from_profiles_uses_shadow_cleanliness(self):
        profiles = {
            "node-02": {"nat_mode": "full_cone", "myst_services": "scraping,data_transfer,monitoring",
                        "split_socket": False, "myst_wireguard_mtu": ""},
            "node-03": {"nat_mode": "symmetric", "myst_services": "scraping,data_transfer,monitoring",
                        "split_socket": True, "myst_wireguard_mtu": "1280"},
        }
        sw = orchestrator.EdgeDensitySwitch().from_profiles(
            profiles, clean={"node-02": 1.0, "node-03": 0.5},
            capacities={"node-02": 100.0, "node-03": 80.0})
        plan = sw.allocate(180.0)
        self.assertEqual(plan["allocations"][0]["name"], "node-02")
        self.assertEqual(plan["allocations"][1]["mtu"], "1280")

    def test_split_socket_prints_edge_density_and_veilid(self):
        import subprocess
        env = dict(os.environ)
        env["TUNNEL_REMOTE_IP"] = "203.0.113.5"
        out = subprocess.run(["bash", os.path.join(ROOT, "matrix", "split_socket.sh")],
                             capture_output=True, text=True, env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("EdgeDensitySwitch", out.stdout)
        self.assertIn("VEILID_API_URL", out.stdout)
        self.assertIn("core never bound to an IP", out.stdout)


class TestGolemProvider(unittest.TestCase):
    def test_runtime_selection(self):
        self.assertEqual(orchestrator.select_golem_runtime(False), "wasmtime")
        self.assertEqual(orchestrator.select_golem_runtime(True), "vm")

    def test_driver_wasmtime_without_kvm_and_payout(self):
        cfg = orchestrator.Config(dry_run=True)
        with tempfile.TemporaryDirectory() as tmp:
            cfg.golem_workdir = tmp
            drv = orchestrator.GolemProviderDriver("golem:provider", cfg)
            with patch.dict(os.environ, {"GOLEM_HAS_KVM": "0"}):
                config = drv.render_config("node-05", {"STATE_KEY": "s"})
                self.assertEqual(config["runtime"], "wasmtime")
                self.assertEqual(config["payment_address"],
                                 "0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5")
                self.assertFalse(config["collateral_required"])
                path = drv.deploy("node-05", {"STATE_KEY": "s"})
            self.assertTrue(os.path.isfile(path))
            self.assertTrue(drv.is_running("node-05"))
            self.assertIs(orchestrator.DRIVER_CLASSES["golem"],
                          orchestrator.GolemProviderDriver)

    def test_driver_vm_with_kvm(self):
        cfg = orchestrator.Config(dry_run=True)
        drv = orchestrator.GolemProviderDriver("golem:provider", cfg)
        with patch.dict(os.environ, {"GOLEM_HAS_KVM": "1"}):
            config = drv.render_config("node-06", {})
            self.assertEqual(config["runtime"], "vm")
            self.assertEqual(drv.probe("node-06")["golem_runtime"], "vm")
            self.assertEqual(config["golemsp"]["payment_network"], "polygon")

    def test_quota_navigator_hands_quota_to_golem(self):
        nav = quota_navigator.default_navigator({})
        self.assertIn("golem_provider", nav.pools)
        # No unique IP, no NET_ADMIN, spare CPU/RAM -> GolemProvider wasmtime
        out = nav.quota_for_golem(False, False, cpu_free_cores=2.0, ram_free_mb=4096.0,
                                  has_kvm=False)
        self.assertEqual(out["provider"], "GolemProvider")
        self.assertEqual(out["runtime"], "wasmtime")
        self.assertFalse(out["collateral"])
        self.assertEqual(out["payout"],
                         "0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5")
        # With KVM -> VM runtime
        out_vm = nav.quota_for_golem(False, False, cpu_free_cores=2.0, ram_free_mb=4096.0,
                                     has_kvm=True)
        self.assertEqual(out_vm["runtime"], "vm")
        # Unique IP + NET_ADMIN + plenty free -> OceanPhase2
        out_ocean = nav.quota_for_golem(True, True, cpu_free_cores=2.0, ram_free_mb=4096.0)
        self.assertEqual(out_ocean["provider"], "OceanPhase2")
        # No spare capacity -> none
        out_none = nav.quota_for_golem(False, False, cpu_free_cores=0.0, ram_free_mb=1024.0)
        self.assertIsNone(out_none["provider"])

    def test_profile_exposes_golem(self):
        prof = orchestrator.swarm_profile_for_env(
            {"NAT_MODE": "symmetric", "HAS_NET_ADMIN": "0", "UNIQUE_IP": "0",
             "CPU_CORES": "4", "RAM_MB": "4096", "HAS_KVM": "0"})
        self.assertEqual(prof["golem_runtime"], "wasmtime")
        self.assertEqual(prof["golem_provider"], "GolemProvider")
        self.assertEqual(prof["golem_payout"],
                         "0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5")

    def test_treasury_counts_glm_income(self):
        p = treasury.net_profit(10.0, 4.0, glm_usd=1.5)
        self.assertAlmostEqual(p["net_profit_usd"], 7.5)
        self.assertAlmostEqual(p["golem_glm_usd"], 1.5)
        plan = treasury.reinvest_plan(p["net_profit_usd"], max_reinvest_pct_value=50.0)
        self.assertAlmostEqual(plan["reinvest_budget_usd"], 3.75)

    def test_split_socket_seed_and_rust_wiring_source(self):
        with open(os.path.join(ROOT, "matrix", "layer1", "crates", "qfhr_probe",
                               "src", "lib.rs"), encoding="utf-8") as fh:
            probe_src = fh.read()
        self.assertIn("pub fn interfere", probe_src)
        self.assertIn("PROOF_OF_SILENCE", probe_src)
        self.assertIn("nu_polarity", open(os.path.join(
            ROOT, "matrix", "layer1", "crates", "bridge_cli", "src",
            "organism.rs"), encoding="utf-8").read())
        self.assertIn("GolemProvider", probe_src)
        with open(os.path.join(ROOT, "matrix", "orchestrator.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("class EdgeDensitySwitch", src)
        self.assertIn("class GolemProviderDriver", src)
        self.assertIn("veilid_route", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
