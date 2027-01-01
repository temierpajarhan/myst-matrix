#!/usr/bin/env python3
"""Tests for QuotaNavigator, Phala driver, treasury and Pre-Handoff Settle Guard."""
import io
import json
import os
import stat
import urllib.error
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "matrix"))

import quota_navigator  # noqa: E402
import treasury  # noqa: E402
import orchestrator  # noqa: E402


class TestQuotaNavigator(unittest.TestCase):
    def test_registry_has_all_quota_kinds(self):
        nav = quota_navigator.default_navigator({})
        for kind in ("akash", "oracle_free", "phala_cvm", "cloudflare_do",
                     "arweave_turbo", "icp_canister", "skale_sfuel", "p2p_swarm",
                     "golem_provider"):
            self.assertIn(kind, nav.pools)
        self.assertTrue(nav.pool("phala_cvm").meta.get("tdx_attestation"))
        self.assertEqual(nav.pool("arweave_turbo").limit, 100.0)
        self.assertEqual(nav.pool("cloudflare_do").limit, 100000.0)

    def test_cross_quota_migration_akash_phala_oracle(self):
        nav = quota_navigator.default_navigator({})
        nav.register("akash", 60, 24 * 3600, current=True)       # ~0.07 % left
        nav.register("oracle_free", 4000, 10.0 * 1024, busy_pct_7d=35)
        nav.register("phala_cvm", 20, 20, tdx_attestation=True)
        nav.set_current("akash")
        self.assertTrue(nav.should_migrate("akash", threshold=0.30))
        first = nav.migrate_plan("akash", threshold=0.30)
        self.assertTrue(first["migrate"])
        self.assertEqual(first["to"], "phala_cvm")
        self.assertEqual(first["target"], "phala:cvm")
        self.assertEqual(first["carry"], ["state-bundle.age", "cfc_state.bin", "myst.db"])
        self.assertEqual(first["transport"], ["umbral-pre", "rlnc", "iroh"])
        self.assertLess(first["quota_pressure"], 0.30)
        # Phala credits drop -> next hop is Oracle Free (or another compatible one)
        nav.update("phala_cvm", 1.0)
        nav.set_current("phala_cvm")
        second = nav.migrate_plan("phala_cvm", threshold=0.30)
        self.assertTrue(second["migrate"])
        self.assertEqual(second["from"], "phala_cvm")
        self.assertIn(second["to"], ("oracle_free", "p2p_swarm", "golem_provider"))
        self.assertGreater(second["score"], 0.0)

    def test_quota_pressure_feeds_cfc_payload(self):
        nav = quota_navigator.default_navigator({})
        nav.set_current("akash")
        payload = nav.cfc_payload()
        self.assertIn("quota_pressure", payload)
        self.assertAlmostEqual(payload["quota_pressure"], nav.headroom("akash"), places=5)
        self.assertIn("oracle_free", payload["quota_pools"])
        self.assertIn("oracle_activity_ok", payload)

    def test_oracle_idle_activity_guard(self):
        self.assertFalse(quota_navigator.oracle_activity_ok(12.0))
        self.assertTrue(quota_navigator.oracle_activity_ok(25.0))

    def test_sqlite_sync_roundtrip(self):
        nav = quota_navigator.default_navigator({})
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "meta.sqlite")
            out = nav.sync_sqlite(db)
            self.assertTrue(out["ok"])
            self.assertEqual(out["rows"], 9)
            other = quota_navigator.QuotaNavigator()
            self.assertEqual(other.load_sqlite(db), 9)
            self.assertIn("akash", other.pools)

    def test_phala_compose_mounts_dstack_sock(self):
        cfg = orchestrator.Config(dry_run=True)
        drv = orchestrator.PhalaDriver("phala:cvm", cfg)
        compose = drv.render_compose("node-02", {"STATE_KEY": "secret", "OCEAN_PRIVATE_KEY": "0xabc"})
        self.assertIn("/var/run/dstack.sock:/var/run/dstack.sock", compose)
        self.assertIn("myst-mutator:", compose)
        self.assertIn("ocean-node:", compose)
        redacted = drv.render_compose("node-02", {"STATE_KEY": "secret"}, redact=True)
        self.assertNotIn("secret", redacted)
        # deploy in dry-run writes the compose file and a record
        with tempfile.TemporaryDirectory() as tmp:
            cfg.phala_workdir = tmp
            drv = orchestrator.PhalaDriver("phala:cvm", cfg)
            path = drv.deploy("node-02", {"STATE_KEY": "s"})
            self.assertTrue(os.path.isfile(path))
            self.assertTrue(drv.is_running("node-02"))
            self.assertEqual(drv.current_record("node-02")["status"], "dry-run")
        self.assertIs(orchestrator.DRIVER_CLASSES["phala"], orchestrator.PhalaDriver)


class TestTreasury(unittest.TestCase):
    def _mock_rpc(self, raw_int):
        body = json.dumps({"jsonrpc": "2.0", "id": 1,
                           "result": "0x" + format(raw_int, "x")}).encode()
        cm = MagicMock()
        cm.__enter__.return_value.read.return_value = body
        cm.__enter__.return_value.status = 200
        return cm

    def test_read_polygon_balance(self):
        with patch("treasury.urllib.request.urlopen",
                   return_value=self._mock_rpc(137150320000000000)):
            out = treasury.read_polygon_balance(rpc_url="http://rpc-proxy:8545")
        self.assertTrue(out["ok"])
        self.assertAlmostEqual(out["myst"], 0.13715032, places=8)
        self.assertEqual(out["address"], "0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5")

    def test_net_profit(self):
        p = treasury.net_profit(12.5, 4.0)
        self.assertAlmostEqual(p["net_profit_usd"], 8.5)
        self.assertTrue(p["profitable"])
        p2 = treasury.net_profit(1.0, 3.0)
        self.assertFalse(p2["profitable"])

    def _mock_json(self, payload):
        body = json.dumps(payload).encode()
        cm = MagicMock()
        cm.__enter__.return_value.read.return_value = body
        cm.__enter__.return_value.status = 200
        return cm

    def test_settlement_readiness_confirmed_balance_and_claims(self):
        history = {"items": [{"tx_hash": "0x71a7439f",
                              "beneficiary": treasury.BENEFICIARY,
                              "amount": 90059314995195085,
                              "settled_at": "2026-12-30T19:45:46Z"}]}
        with patch("treasury.read_polygon_balance",
                   return_value={"ok": True, "myst": 0.9477380734384339}), \
             patch("treasury.urllib.request.urlopen", return_value=self._mock_json(history)):
            out = treasury.settlement_readiness(tequilapi_base="http://127.0.0.1:4050", env={})
        self.assertTrue(out["ok"])
        self.assertTrue(out["ready"])
        self.assertTrue(out["quota_ready"])
        self.assertTrue(out["external_slots_ready"])
        self.assertAlmostEqual(out["required_myst"], 0.1)
        self.assertAlmostEqual(out["baseline_confirmed_myst"], 0.8577)
        self.assertAlmostEqual(out["fresh_claims_myst"], 0.090059314995195, places=9)
        self.assertAlmostEqual(out["confirmed_balance_myst"], 0.947759314995195, places=6)
        self.assertEqual(out["claims"]["fresh_claims"][0]["tx_hash"], "0x71a7439f")
        self.assertEqual(out["status"], "ready")

    def test_settlement_readiness_uses_baseline_without_rpc(self):
        history = {"items": [{"tx_hash": "0x71a7439f",
                              "beneficiary": treasury.BENEFICIARY,
                              "amount": 90059314995195085,
                              "settled_at": "2026-12-30T19:45:46Z"}]}
        with patch("treasury.read_polygon_balance", side_effect=Exception("rpc down")), \
             patch("treasury.urllib.request.urlopen", return_value=self._mock_json(history)):
            out = treasury.settlement_readiness(env={})
        self.assertTrue(out["ready"])
        self.assertIsNone(out["onchain_balance_myst"])
        self.assertAlmostEqual(out["confirmed_balance_myst"], 0.947759314995195, places=6)

    def test_treasury_status_exposes_quota_readiness(self):
        history = {"items": [{"beneficiary": treasury.BENEFICIARY,
                              "amount": 90059314995195085,
                              "settled_at": "2026-12-30T19:45:46Z"}]}
        with patch("treasury.read_polygon_balance",
                   return_value={"ok": True, "myst": 0.9477380734384339}), \
             patch("treasury.urllib.request.urlopen", return_value=self._mock_json(history)):
            out = treasury.treasury_status(env={})
        self.assertTrue(out["settlement"]["external_slots_ready"])
        self.assertTrue(out["plan"]["dry_run"])

    def test_reinvest_guard_max_pct(self):
        plan = treasury.reinvest_plan(100.0, max_reinvest_pct_value=25.0,
                                      slot_cost_usd=10.0, dry_run=True)
        self.assertTrue(plan["dry_run"])
        self.assertAlmostEqual(plan["reinvest_budget_usd"], 25.0)
        self.assertAlmostEqual(plan["remaining_usd"], 75.0)
        self.assertEqual(plan["new_slots"], 2)
        # Env guard is clamped to 0..100
        env = {"MAX_REINVEST_PCT": "250"}
        plan2 = treasury.reinvest_plan(100.0, env=env)
        self.assertEqual(plan2["max_reinvest_pct"], 100.0)
        env0 = {"MAX_REINVEST_PCT": "0"}
        plan3 = treasury.reinvest_plan(100.0, env=env0)
        self.assertAlmostEqual(plan3["reinvest_budget_usd"], 0.0)
        self.assertEqual(plan3["reason"], "guard_zero")
        # Loss -> nothing reinvested
        plan4 = treasury.reinvest_plan(-5.0)
        self.assertEqual(plan4["reason"], "no_profit")
        self.assertAlmostEqual(plan4["reinvest_budget_usd"], 0.0)


class TestPreHandoffSettleGuard(unittest.TestCase):
    def _mock_tequilapi(self, payload, status=200):
        body = json.dumps(payload).encode()
        cm = MagicMock()
        cm.__enter__.return_value.read.return_value = body
        cm.__enter__.return_value.status = status
        return cm

    def _live_side_effect(self, calls, requests, earnings_wei=270720429085822222):
        def fake_urlopen(req, timeout=5):
            url = getattr(req, "full_url", str(req))
            calls.append(url)
            requests.append((url, getattr(req, "data", b"")))
            if "/transactor/settle/history" in url:
                body = {"items": [{"tx_hash": "0x71a7439f",
                                   "beneficiary": "0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5",
                                   "amount": 90059314995195085,
                                   "settled_at": "2026-12-30T19:45:46Z"}]}
            elif url.endswith("/identities"):
                body = {"identities": [{"id": "0x6b26f9ed814d678f00cb4d62155978e04c538820"}]}
            elif "/identities/0x6b26" in url:
                body = {"id": "0x6b26f9ed814d678f00cb4d62155978e04c538820",
                        "hermes_id": "0x80Ed28d84792d8b153bf2F25F0C4B7a1381dE4ab",
                        "earnings": earnings_wei,
                        "earnings_tokens": {"wei": str(earnings_wei),
                                           "ether": str(earnings_wei / 1e18),
                                           "human": "0.27072"}}
            else:
                body = {}
            cm = MagicMock()
            cm.__enter__.return_value.read.return_value = json.dumps(body).encode()
            cm.__enter__.return_value.status = 202 if "/settle/async" in url else 200
            return cm
        return fake_urlopen

    def test_default_minimum_is_point_one_myst(self):
        self.assertAlmostEqual(orchestrator.DEFAULT_SETTLE_MIN_MYST, 0.1)
        self.assertAlmostEqual(orchestrator.DEFAULT_SETTLE_THRESHOLD_MYST, 0.1)
        self.assertAlmostEqual(orchestrator._settle_min_myst({}), 0.1)
        self.assertAlmostEqual(orchestrator._settle_min_myst({"SETTLE_MIN_MYST": "0.25"}), 0.25)
        self.assertAlmostEqual(orchestrator._settle_min_myst({"SETTLE_THRESHOLD_MYST": "0.2"}), 0.2)

    def test_periodic_threshold_is_one_myst_and_interval_12h(self):
        self.assertAlmostEqual(orchestrator.DEFAULT_PERIODIC_SETTLE_MIN_MYST, 1.0)
        self.assertEqual(orchestrator.DEFAULT_SETTLE_INTERVAL, 43200)
        self.assertAlmostEqual(orchestrator._periodic_settle_min_myst({}), 1.0)
        self.assertAlmostEqual(
            orchestrator._periodic_settle_min_myst({"PERIODIC_SETTLE_MIN_MYST": "2.5"}), 2.5)
        # Manual / Pre-Handoff threshold stays at 0.1 MYST.
        self.assertAlmostEqual(orchestrator._settle_min_myst({}), 0.1)

    def test_below_threshold_packs_myst_db(self):
        payload = {"history": [{"amount": 0.5, "status": "settled"}], "unsettled": 0.05}
        with patch("orchestrator.urllib.request.urlopen",
                   return_value=self._mock_tequilapi(payload)):
            out = orchestrator.pre_handoff_settle_guard(trigger=True)
        self.assertTrue(out["ok"])
        self.assertAlmostEqual(out["threshold"], 0.1)
        self.assertFalse(out["need_settle"])
        self.assertFalse(out["triggered"])
        self.assertTrue(out["pack_bundle"])
        self.assertEqual(out["action"], "pack_myst_db_below_threshold")

    def test_threshold_triggers_settle_before_handoff(self):
        calls, requests = [], []
        with patch("orchestrator.urllib.request.urlopen",
                   side_effect=self._live_side_effect(calls, requests)):
            out = orchestrator.pre_handoff_settle_guard(trigger=True)
        self.assertTrue(out["ok"])
        self.assertTrue(out["need_settle"])
        self.assertTrue(out["triggered"])
        self.assertAlmostEqual(out["unsettled"], 0.2707204290858222, places=9)
        self.assertAlmostEqual(out["threshold"], 0.1)
        self.assertEqual(out["source"], "identities.earnings")
        self.assertEqual(out["action"], "settle_then_pack")
        self.assertEqual(out["provider_id"], "0x6b26f9ed814d678f00cb4d62155978e04c538820")
        self.assertEqual(out["hermes_id"], "0x80Ed28d84792d8b153bf2F25F0C4B7a1381dE4ab")
        self.assertTrue(any("/transactor/settle/history" in url for url in calls))
        settle = [r for r in requests if r[0].endswith("/transactor/settle/async")]
        self.assertEqual(len(settle), 1)
        body = json.loads(settle[0][1].decode("utf-8"))
        self.assertEqual(body["provider_id"], "0x6b26f9ed814d678f00cb4d62155978e04c538820")
        # myst 1.43.10 SettleRequest: hermes_ids is an array; scalar is deprecated.
        self.assertEqual(body["hermes_ids"], ["0x80Ed28d84792d8b153bf2F25F0C4B7a1381dE4ab"])
        self.assertNotIn("hermes_id", body)
        self.assertEqual(out["post_status"], 202)

    def test_sync_check_surfaces_transactor_error(self):
        calls, requests = [], []
        base = self._live_side_effect(calls, requests)

        def with_sync_error(req, timeout=5):
            url = getattr(req, "full_url", str(req))
            if url.endswith("/transactor/settle/sync"):
                raise urllib.error.HTTPError(
                    url, 500, "Internal Server Error", {},
                    io.BytesIO(b'{"message":"could not estimate gas: arithmetic underflow or overflow"}'))
            return base(req, timeout=timeout)

        with patch("orchestrator.urllib.request.urlopen", side_effect=with_sync_error):
            out = orchestrator.pre_handoff_settle_guard(trigger=True, sync_check=True)
        # --settle-now uses only the sync endpoint: no async + sync double post.
        settle_posts = [r for r in requests if r[0].endswith("/transactor/settle/async")]
        self.assertEqual(settle_posts, [])
        self.assertEqual(out["settle_endpoint"], "/transactor/settle/sync")
        self.assertFalse(out["triggered"])
        self.assertEqual(out["post_status"], 500)
        self.assertTrue(out["sync_checked"])
        self.assertFalse(out["sync_ok"])
        self.assertEqual(out["sync_status"], 500)
        self.assertIn("arithmetic underflow", out["sync_body"])

    def test_loop_rotates_logs_and_runs_swarm_tick(self):
        with open(os.path.join(ROOT, "loop", "infinite-loop.mjs"), encoding="utf-8") as fh:
            src = fh.read()
        for token in ("MAX_LOG_BYTES", "rotateLoopLogs", "swarm-tick",
                      "PERIODIC_SETTLE_MIN_MYST", "43200"):
            self.assertIn(token, src)

    def test_env_min_threshold_blocks_small_claim(self):
        calls, requests = [], []
        with patch.dict(os.environ, {"SETTLE_MIN_MYST": "0.5"}, clear=False), \
             patch("orchestrator.urllib.request.urlopen",
                   side_effect=self._live_side_effect(calls, requests)):
            out = orchestrator.pre_handoff_settle_guard(trigger=True)
        self.assertAlmostEqual(out["threshold"], 0.5)
        self.assertFalse(out["need_settle"])
        self.assertFalse(out["triggered"])
        self.assertFalse(any(url.endswith("/transactor/settle/async") for url in calls))

    def test_unreachable_is_non_fatal(self):
        with patch("orchestrator.urllib.request.urlopen", side_effect=Exception("down")):
            out = orchestrator.pre_handoff_settle_guard(trigger=True)
        self.assertFalse(out["ok"])
        self.assertTrue(out["pack_bundle"])


class TestControlBusAndIdle(unittest.TestCase):
    def test_control_bus_endpoints(self):
        eps = orchestrator.control_bus_endpoints({"CONTROL_BUS_FALLBACK": "wss://relay:443/control"})
        self.assertEqual(eps[0], "iroh-gossip")
        self.assertIn("wss://relay:443/control", eps)

    def test_control_bus_fallback_sends_over_https(self):
        cm = MagicMock()
        cm.__enter__.return_value.status = 200
        with patch("orchestrator.urllib.request.urlopen", return_value=cm) as urlopen:
            out = orchestrator.send_control_bus(b"{}", urls=["https://gw:443/control"])
        self.assertTrue(out["ok"])
        self.assertTrue(urlopen.called)

    def test_layer1_profile_has_mtu_and_quota(self):
        prof = orchestrator.swarm_profile_for_env(
            {"NAT_MODE": "symmetric", "HAS_NET_ADMIN": "1", "CPU_CORES": "4", "RAM_MB": "8192"})
        self.assertEqual(prof["myst_wireguard_mtu"], "1280")
        self.assertIn("quota_pressure", prof)
        full = orchestrator.swarm_profile_for_env(
            {"NAT_MODE": "full_cone", "HAS_NET_ADMIN": "1", "CPU_CORES": "4", "RAM_MB": "8192"})
        self.assertEqual(full["myst_wireguard_mtu"], "")

    def test_udp_degradation_prefers_new_protocols(self):
        services = orchestrator.select_myst_services(
            "full_cone", 10.0, False,
            supported={"scraping", "data_transfer", "monitoring", "quic_scraping", "vless"},
            udp_loss_pct=8.0)
        self.assertEqual(services, "scraping,data_transfer,monitoring,quic_scraping,vless")

    def test_idle_keepalive_switch(self):
        busy = orchestrator.idle_keepalive_plan(2)
        self.assertTrue(busy["proof_of_silence"])
        self.assertFalse(busy["run_layer1_useful"])
        idle = orchestrator.idle_keepalive_plan(0)
        self.assertFalse(idle["proof_of_silence"])
        self.assertTrue(idle["run_layer1_useful"])
        self.assertIn("rlnc_recode", idle["tasks"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
