#!/usr/bin/env python3
"""Contract tests for the Akash Console API v1 driver (matrix/orchestrator.py).

A local mock HTTP server reproduces the live Console API v1 contract
(https://console-api.akash.network/v1/doc):
  * POST /v1/deployments  -> {"data": {"dseq", "manifest", "signTx"}}
  * GET  /v1/bids?dseq=   -> {"data": [{"bid": {...}, "escrow_account": {...}}]}
  * POST /v1/leases       -> {"leases": [{dseq, gseq, oseq, provider}]} (no manifest)
  * GET  /v1/deployments/{dseq}
  * DELETE /v1/deployments/{dseq}
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "matrix"))

import orchestrator  # noqa: E402

OWNER = "akash1owner0000000000000000000000000000000000"
DEFAULT_PROVIDER = "akash1provider000000000000000000000000000000"


def error_body(code, message):
    return {"error": message, "message": message, "code": code, "type": "provider"}


class MockConsoleState:
    def __init__(self):
        self.lock = threading.RLock()
        self.requests = []
        self.next_dseq = 100001
        self.bid_templates = [
            {"provider": DEFAULT_PROVIDER, "gseq": 1, "oseq": 1, "state": "open",
             "price": {"denom": "uact", "amount": "500"}},
        ]
        # Ordered (status, body) responses for POST /v1/leases; default = success.
        self.lease_responses = []
        self.deployments = {}
        self.deleted = []
        # States returned by GET /v1/deployments/{dseq} after DELETE.
        self.get_after_delete = ["closed"]

    def new_deployment(self):
        with self.lock:
            dseq = str(self.next_dseq)
            self.next_dseq += 1
            self.deployments[dseq] = {
                "state": "active",
                "leases": [],
                "after_delete": [],
            }
            return dseq

    def bids_for(self, dseq):
        items = []
        for tpl in self.bid_templates:
            bid = {
                "id": {
                    "owner": OWNER,
                    "dseq": str(dseq),
                    "gseq": tpl.get("gseq", 1),
                    "oseq": tpl.get("oseq", 0),
                    "provider": tpl["provider"],
                    "bseq": tpl.get("bseq", 1),
                },
                "state": tpl.get("state", "open"),
                "price": dict(tpl.get("price", {"denom": "uact", "amount": "500"})),
                "created_at": "2026-01-01T00:00:00Z",
                "resources_offer": [],
            }
            items.append({"bid": bid, "escrow_account": {}})
        return items

    def apply_lease_from_req(self, lease_req):
        dseq = str(lease_req["dseq"])
        dep = self.deployments[dseq]
        dep["leases"] = [{
            "id": {
                "owner": OWNER,
                "dseq": dseq,
                "gseq": lease_req.get("gseq", 1),
                "oseq": lease_req.get("oseq", 0),
                "provider": lease_req.get("provider", ""),
                "bseq": 1,
            },
            "state": "active",
            "price": {"denom": "uact", "amount": "300"},
            "created_at": "2026-01-01T00:00:00Z",
            "closed_on": "",
            "status": "active",
        }]

    def get_deployment(self, dseq):
        with self.lock:
            dep = self.deployments.get(dseq)
            if dep is None:
                return 404, error_body("not_found", "deployment not found")
            if dseq in self.deleted:
                queue = dep["after_delete"]
                if len(queue) > 1:
                    next_state = queue.pop(0)
                elif queue:
                    next_state = queue[0]
                else:
                    next_state = "closed"
                if next_state == "not_found":
                    return 404, error_body("not_found", "deployment not found")
                if next_state == "closed":
                    dep["state"] = "closed"
                    for lease in dep["leases"]:
                        lease["state"] = "closed"
                else:
                    dep["state"] = next_state
            return 200, {"data": {
                "deployment": {
                    "id": {"owner": OWNER, "dseq": str(dseq)},
                    "state": dep["state"],
                    "hash": "mock-hash",
                    "created_at": "2026-01-01T00:00:00Z",
                },
                "leases": dep["leases"],
                "escrow_account": {},
                "name": "myst-node-01",
                "consoleSettings": None,
            }}

    def delete_deployment(self, dseq):
        with self.lock:
            if dseq not in self.deployments:
                return 404, error_body("not_found", "deployment not found")
            self.deleted.append(dseq)
            self.deployments[dseq]["after_delete"] = list(self.get_after_delete)
            return 200, {"data": {"success": True}}


class MockHandler(BaseHTTPRequestHandler):
    server_version = "MockAkashConsole/1.0"

    def log_message(self, fmt, *args):
        return

    def _send(self, status, obj):
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            return json.loads(raw) if raw else None
        except Exception:
            return {"_raw": raw.decode("utf-8", "replace")}

    def _record(self, method):
        parsed = urllib.parse.urlparse(self.path)
        with self.server.mock.lock:
            self.server.mock.requests.append({
                "method": method,
                "path": parsed.path,
                "query": parsed.query,
                "headers": {k.lower(): v for k, v in self.headers.items()},
                "body": self._body() if method in ("POST", "PUT", "PATCH") else None,
            })
        return parsed

    def do_POST(self):
        parsed = self._record("POST")
        mock = self.server.mock
        body = mock.requests[-1]["body"]
        if parsed.path == "/v1/deployments":
            dseq = mock.new_deployment()
            self._send(201, {"data": {
                "dseq": dseq,
                "manifest": "mock-manifest",
                "signTx": {"code": 0, "transactionHash": "0xmock", "rawLog": ""},
            }})
            return
        if parsed.path == "/v1/leases":
            with mock.lock:
                if mock.lease_responses:
                    status, resp = mock.lease_responses.pop(0)
                    if status in (200, 201):
                        mock.apply_lease_from_req(body["leases"][0])
                    self._send(status, resp)
                    return
                lease_req = body["leases"][0]
                mock.apply_lease_from_req(lease_req)
                dseq = str(lease_req["dseq"])
                dep = mock.deployments[dseq]
                self._send(200, {"data": {
                    "deployment": {"id": {"owner": OWNER, "dseq": dseq},
                                   "state": dep["state"], "hash": "mock-hash",
                                   "created_at": "2026-01-01T00:00:00Z"},
                    "leases": dep["leases"],
                }})
            return
        self._send(404, error_body("not_found", "unknown path"))

    def do_GET(self):
        parsed = self._record("GET")
        mock = self.server.mock
        if parsed.path == "/v1/bids":
            query = urllib.parse.parse_qs(parsed.query)
            dseq = (query.get("dseq") or [""])[0]
            self._send(200, {"data": mock.bids_for(dseq)})
            return
        if parsed.path.startswith("/v1/deployments/"):
            dseq = parsed.path.rsplit("/", 1)[-1]
            status, payload = mock.get_deployment(dseq)
            self._send(status, payload)
            return
        self._send(404, error_body("not_found", "unknown path"))

    def do_DELETE(self):
        parsed = self._record("DELETE")
        mock = self.server.mock
        if parsed.path.startswith("/v1/deployments/"):
            dseq = parsed.path.rsplit("/", 1)[-1]
            status, payload = mock.delete_deployment(dseq)
            self._send(status, payload)
            return
        self._send(404, error_body("not_found", "unknown path"))


class AkashConsoleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="akash-console-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.mock = MockConsoleState()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
        self.server.mock = self.mock
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self._old_env = {k: os.environ.get(k) for k in (
            "STATE_KEY", "BENEFICIARY", "AKASH_API_KEY", "MYST_SDK_TOKEN",
            "GITHUB_REPOSITORY_OWNER", "ALLOW_FREE_REG_FALLBACK")}
        os.environ["STATE_KEY"] = "unit-test-state-key-0123456789-abcdefghijklmnopqrstuvwxyz"
        os.environ["BENEFICIARY"] = "0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5"
        os.environ.pop("AKASH_API_KEY", None)
        os.environ.pop("MYST_SDK_TOKEN", None)
        os.environ.pop("GITHUB_REPOSITORY_OWNER", None)

    def tearDown(self):
        for key, value in self._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def make_cfg(self):
        cfg = orchestrator.Config()
        cfg.akash_console_url = self.url
        cfg.akash_api_key = "test-akash-api-key"
        cfg.akash_organization_id = "org-test-123"
        cfg.sdk_image = "ghcr.io/test-owner/myst-sdk-client:1.43.8-matrix"
        cfg.sdk_token = "sdk-token-0123456789abcdefghijklmnopqrstuvwxyz0123456789"
        cfg.akash_bid_timeout = 2
        cfg.akash_bid_poll = 0.02
        cfg.akash_lease_retries = 3
        cfg.akash_retry_delay = 0.01
        cfg.akash_close_timeout = 2
        cfg.akash_close_poll = 0.02
        cfg.ready_timeout = 3
        cfg.akash_workdir = self.tmp
        cfg.lock_dir = os.path.join(self.tmp, "locks")
        cfg.state_file = os.path.join(self.tmp, "state.json")
        cfg.targets = ["akash-console:zero"]
        cfg.state_url_template = ""
        cfg.state_push_url_template = ""
        cfg.zero_flight = True
        cfg.handoff_lead = 90
        cfg.handoff_lead_seconds = 1800
        cfg.trial_ttl = 79200
        return cfg

    def deploy(self, cfg):
        drv = orchestrator.AkashConsoleDriver("akash-console:zero", cfg)
        env = {
            "STATE_URL": "https://dav.example/state-bundle-node-01.age",
            "STATE_PUSH_URL": "https://dav.example/state-bundle-node-01.age",
        }
        result = drv.deploy("node-01", env)
        return drv, env, result

    def reqs(self, method, path):
        return [r for r in self.mock.requests if r["method"] == method and r["path"] == path]

    # ----- 1. live contract -----
    def test_full_cycle_uses_live_contract_without_deposit_or_manifest(self):
        self.mock.bid_templates = [
            {"provider": "akash1closedcheap", "oseq": 0, "state": "closed",
             "price": {"denom": "uact", "amount": "100"}},
            {"provider": "akash1expensive", "oseq": 1, "state": "open",
             "price": {"denom": "uact", "amount": "800"}},
            {"provider": "akash1cheapest", "oseq": 2, "state": "open",
             "price": {"denom": "uact", "amount": "300"}},
        ]
        cfg = self.make_cfg()
        drv, env, result = self.deploy(cfg)

        creates = self.reqs("POST", "/v1/deployments")
        self.assertEqual(len(creates), 1)
        create = creates[0]
        self.assertEqual(create["headers"].get("x-api-key"), "test-akash-api-key")
        self.assertEqual(create["headers"].get("x-organization-id"), "org-test-123")
        payload = create["body"]
        self.assertEqual(set(payload.keys()), {"data"})
        self.assertEqual(set(payload["data"].keys()), {"sdl", "name", "secretEnv"})
        self.assertNotIn("deposit", json.dumps(payload))
        self.assertEqual(payload["data"]["secretEnv"],
                         ["STATE_KEY", "OCEAN_PRIVATE_KEY", "ARWEAVE_ED25519_KEY"])
        sdl = payload["data"]["sdl"]
        self.assertIn('image: "oceanprotocol/ocean-node:6.2.0"', sdl)
        self.assertIn('"PRIVATE_KEY=' + cfg.ocean_key("node-01") + '"', sdl)
        self.assertIn('"CAPSULE_BUS=iroh-gossip,nostr://,arweave://,skale://CommitAnchor"', sdl)
        self.assertNotIn("MYST_SDK_TOKEN", sdl)
        self.assertNotIn("NET_ADMIN", sdl)
        self.assertNotIn("{{", sdl)

        bids = self.reqs("GET", "/v1/bids")
        self.assertTrue(bids)
        self.assertEqual(urllib.parse.parse_qs(bids[0]["query"]).get("dseq"), ["100001"])

        leases = self.reqs("POST", "/v1/leases")
        self.assertEqual(len(leases), 1)
        lease_body = leases[0]["body"]
        self.assertEqual(set(lease_body.keys()), {"leases"})
        self.assertNotIn("manifest", json.dumps(lease_body))
        self.assertEqual(lease_body["leases"], [
            {"dseq": "100001", "gseq": 1, "oseq": 2, "provider": "akash1cheapest"}])

        self.assertEqual(result, "console:100001:akash1cheapest")
        self.assertTrue(drv.is_running("node-01"))
        probe = drv.probe("node-01")
        self.assertTrue(probe["pass"])
        self.assertEqual(probe["dseq"], "100001")
        self.assertEqual(probe["provider"], "akash1cheapest")
        record = drv.current_record("node-01")
        self.assertEqual(record["dseq"], "100001")
        self.assertEqual(record["provider"], "akash1cheapest")

    # ----- 2. 502 provider_unreachable -----
    def test_provider_unreachable_switches_to_next_bid(self):
        self.mock.bid_templates = [
            {"provider": "akash1broken", "oseq": 1, "state": "open",
             "price": {"denom": "uact", "amount": "300"}},
            {"provider": "akash1good", "oseq": 1, "state": "open",
             "price": {"denom": "uact", "amount": "800"}},
        ]
        self.mock.lease_responses = [
            (502, error_body("provider_unreachable", "provider unreachable")),
        ]
        cfg = self.make_cfg()
        drv, env, result = self.deploy(cfg)
        leases = self.reqs("POST", "/v1/leases")
        self.assertEqual(len(leases), 2)
        self.assertEqual(leases[0]["body"]["leases"][0]["provider"], "akash1broken")
        self.assertEqual(leases[1]["body"]["leases"][0]["provider"], "akash1good")
        self.assertEqual(result, "console:100001:akash1good")
        self.assertEqual(self.mock.deleted, [])
        self.assertEqual(drv.current_record("node-01")["provider"], "akash1good")

    def test_all_bids_unreachable_closes_deployment(self):
        self.mock.bid_templates = [
            {"provider": "akash1broken", "oseq": 1, "state": "open",
             "price": {"denom": "uact", "amount": "300"}},
        ]
        self.mock.lease_responses = [
            (502, error_body("provider_unreachable", "provider unreachable")),
        ]
        cfg = self.make_cfg()
        drv = orchestrator.AkashConsoleDriver("akash-console:zero", cfg)
        with self.assertRaises(orchestrator.DriverError) as ctx:
            drv.deploy("node-01", {})
        self.assertIn("no provider accepted", str(ctx.exception))
        self.assertEqual(self.mock.deleted, ["100001"])
        self.assertIsNone(drv.current_record("node-01"))

    # ----- 3. 502 manifest_not_delivered -----
    def test_manifest_not_delivered_retries_three_times_then_succeeds(self):
        self.mock.lease_responses = [
            (502, error_body("manifest_not_delivered", "manifest not delivered")),
            (502, error_body("manifest_not_delivered", "manifest not delivered")),
        ]
        cfg = self.make_cfg()
        drv, env, result = self.deploy(cfg)
        leases = self.reqs("POST", "/v1/leases")
        self.assertEqual(len(leases), 3)
        for req in leases:
            self.assertEqual(req["body"]["leases"][0]["provider"], DEFAULT_PROVIDER)
            self.assertEqual(set(req["body"]["leases"][0].keys()),
                             {"dseq", "gseq", "oseq", "provider"})
        self.assertEqual(self.mock.deleted, [])
        self.assertEqual(drv.current_record("node-01")["dseq"], "100001")

    def test_manifest_not_delivered_exhausted_closes_deployment(self):
        self.mock.lease_responses = [
            (502, error_body("manifest_not_delivered", "manifest not delivered"))
            for _ in range(3)
        ]
        cfg = self.make_cfg()
        drv = orchestrator.AkashConsoleDriver("akash-console:zero", cfg)
        with self.assertRaises(orchestrator.DriverError) as ctx:
            drv.deploy("node-01", {})
        self.assertIn("manifest_not_delivered", str(ctx.exception))
        self.assertEqual(len(self.reqs("POST", "/v1/leases")), 3)
        self.assertEqual(self.mock.deleted, ["100001"])
        self.assertIsNone(drv.current_record("node-01"))

    # ----- 4. DELETE + closed polling -----
    def test_delete_polls_until_deployment_really_closed(self):
        cfg = self.make_cfg()
        drv, env, result = self.deploy(cfg)
        self.mock.get_after_delete = ["active", "active", "closed"]
        self.mock.requests.clear()
        drv.stop("node-01")
        self.assertEqual(self.mock.deleted, ["100001"])
        self.assertEqual(len(self.reqs("DELETE", "/v1/deployments/100001")), 1)
        gets = self.reqs("GET", "/v1/deployments/100001")
        self.assertEqual(len(gets), 3)
        self.assertIsNone(drv.current_record("node-01"))
        self.assertFalse(drv.is_running("node-01"))

    def test_close_timeout_keeps_record(self):
        cfg = self.make_cfg()
        cfg.akash_close_timeout = 0.15
        drv, env, result = self.deploy(cfg)
        self.mock.get_after_delete = ["active"]
        with self.assertRaises(orchestrator.DriverError):
            drv.stop("node-01")
        self.assertIsNotNone(drv.current_record("node-01"))

    # ----- 5. zero-flight rotation -----
    def test_zero_flight_rotation_raises_standby_then_closes_old(self):
        cfg = self.make_cfg()
        drv, env, result = self.deploy(cfg)
        orch = orchestrator.Orchestrator(cfg)
        slot = orch.slots[0]
        slot.target = "akash-console:zero"
        slot.started_at = time.time() - (cfg.trial_ttl - cfg.handoff_lead_seconds) - 5
        orch.poll_slot(slot)
        self.assertEqual(len(self.reqs("POST", "/v1/deployments")), 2)
        self.assertEqual(self.mock.deleted, ["100001"])
        record = drv.current_record("node-01")
        self.assertEqual(record["dseq"], "100002")
        self.assertIsNone(drv.standby_record("node-01"))
        self.assertTrue(drv.is_running("node-01"))
        self.assertGreater(slot.started_at, time.time() - 30)

    def test_zero_flight_does_not_rotate_before_window(self):
        cfg = self.make_cfg()
        drv, env, result = self.deploy(cfg)
        orch = orchestrator.Orchestrator(cfg)
        slot = orch.slots[0]
        slot.target = "akash-console:zero"
        slot.started_at = time.time() - 60
        orch.poll_slot(slot)
        self.assertEqual(len(self.reqs("POST", "/v1/deployments")), 1)
        self.assertEqual(self.mock.deleted, [])
        self.assertEqual(drv.current_record("node-01")["dseq"], "100001")


if __name__ == "__main__":
    unittest.main(verbosity=2)
