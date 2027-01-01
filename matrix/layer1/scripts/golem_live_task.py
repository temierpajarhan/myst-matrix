#!/usr/bin/env python3
"""Live Golem task in a cloud runner with zero-cost tGLM.

Steps (all real, nothing mocked):
  1. yagna id show
  2. yagna app-key create requestor (or reuse an existing key)
  3. yagna payment init --sender
  4. yagna payment fund (free tGLM faucet)
  5. read external offers from the market REST API (provider_id)
  6. run a real task on the Golem VM runtime (yapapi, alpine image hash)
  7. record provider_id / agreement_id / stdout and write --out JSON

Exit code 0 when an external agreement was reached, 2 otherwise.  The JSON
report is always written so the workflow can publish the facts.
"""
import argparse
import asyncio
import json
from datetime import timedelta
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request

YAGNA_API = "http://127.0.0.1:7465"
ALPINE_HASH = "9a3b5d67b0b27746283cb5f287c13eab1beaa12d92a9f536b747c7ae"
TGLM_ADDRESS = "0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5"


def run(cmd, timeout=180, env=None, check=False):
    started = time.time()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        out = {"cmd": cmd, "rc": proc.returncode, "stdout": proc.stdout[-4000:],
               "stderr": proc.stderr[-4000:], "seconds": round(time.time() - started, 2)}
    except subprocess.TimeoutExpired as exc:
        out = {"cmd": cmd, "rc": -1, "stdout": str(exc.stdout or "")[-2000:],
               "stderr": "timeout after %ss" % timeout,
               "seconds": round(time.time() - started, 2)}
    if check and out["rc"] != 0:
        raise RuntimeError("%s failed rc=%s: %s" % (cmd, out["rc"], out["stderr"][-300:]))
    return out


def api_get(path, key, timeout=20):
    req = urllib.request.Request(YAGNA_API + path,
                                 headers={"Authorization": "Bearer " + key,
                                          "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode() or "{}")


def list_offers(key):
    items = []
    for _attempt in range(8):
        for query in ("?limit=200", "?limit=100&runtime=vm"):
            try:
                doc = api_get("/market-api/v1/offers" + query, key)
                if isinstance(doc, list):
                    items.extend(doc)
                elif isinstance(doc, dict):
                    items.extend(doc.get("items") or doc.get("offers") or [])
                if items:
                    break
            except Exception as exc:
                print("GOLEM_OFFERS_ERROR " + str(exc)[:200], flush=True)
            time.sleep(2)
        if items:
            break
    seen = set()
    out = []
    for offer in items:
        if not isinstance(offer, dict):
            continue
        prov = offer.get("providerId") or offer.get("provider_id")
        if not prov and isinstance(offer.get("provider"), dict):
            prov = offer["provider"].get("id")
        oid = offer.get("offer_id") or offer.get("id")
        if not prov or (prov, oid) in seen:
            continue
        seen.add((prov, oid))
        props = offer.get("properties") or {}
        out.append({
            "offer_id": oid,
            "provider_id": prov,
            "runtime": props.get("golem.runtime.name") or props.get("golem.runtime"),
            "cpu": props.get("golem.inf.cpu.cores"),
            "mem_gib": props.get("golem.inf.mem.gib"),
            "linear_coeff": offer.get("linearCoeff") or offer.get("linear_coeff"),
        })
    return out


def yagna_log_tail(path, limit=20000):
    try:
        with open(path, "r", errors="replace") as fh:
            return fh.read()[-limit:]
    except Exception:
        return ""


def find_agreement_id(log_text, own_id=""):
    ids = re.findall(r"agreement[_ ]?id[\"'\s:=]+([0-9a-fA-F]{20,64})", log_text)
    ids += re.findall(r"Agreement[^\n]{0,80}?\b([0-9a-f]{40,64})\b", log_text)
    for value in reversed(ids):
        return value
    return ""


def find_provider_in_log(log_text, own_id=""):
    for m in reversed(re.findall(r"provider[_ ]?(?:id)?[\"'\s:=]+([0-9a-f]{40,64})", log_text, re.I)):
        if m != own_id:
            return m
    return ""


async def yapapi_worker(ctx, tasks):
    async for task in tasks:
        script = ctx.new_script()
        future = script.run("/bin/sh", "-c",
                            "echo golem-live-task-ok; uname -a; cat /etc/alpine-release 2>/dev/null || true")
        yield script
        result = await future
        out = getattr(result, "stdout", None) or str(result)
        task.accept_result(result=out)


async def yapapi_run(budget, payment_network=None, capture=None):
    from yapapi import Golem, Task, events as yap_events
    from yapapi.payload import vm

    capture = capture if capture is not None else {}
    events_seen = []

    def on_event(event):
        name = type(event).__name__
        events_seen.append(name)
        try:
            prov = getattr(event, "provider_id", None)
            agrid = getattr(event, "agreement_id", None)
            is_agreement = isinstance(event, yap_events.AgreementEvent)
            if prov and (is_agreement or not capture.get("provider_id")):
                capture["provider_id"] = str(prov)
            if agrid and (is_agreement or not capture.get("agreement_id")):
                capture["agreement_id"] = str(agrid)
            if isinstance(event, yap_events.TaskFinished) and not capture.get("provider_id"):
                ag = getattr(event, "agreement", None)
                if ag is not None:
                    capture["agreement_id"] = capture.get("agreement_id") or str(getattr(ag, "id", "") or "")
        except Exception:
            pass
        print("YAPAPI_EVENT " + name, flush=True)

    kwargs = {"budget": budget, "subnet_tag": "public", "event_consumer": on_event}
    if payment_network:
        kwargs["payment_network"] = payment_network
        kwargs["payment_driver"] = "erc20"
    results = []
    async with Golem(**kwargs) as golem:
        image_hash = os.environ.get("GOLEM_IMAGE_HASH") or ALPINE_HASH
        image_url = os.environ.get("GOLEM_IMAGE_URL") or ""
        if image_url:
            payload = await vm.repo(image_hash=image_hash, image_url=image_url)
        else:
            payload = await vm.repo(image_hash=image_hash)
        async for task in golem.execute_tasks(yapapi_worker, [Task(data=None)], payload=payload,
                                               timeout=timedelta(minutes=15)):
            results.append({"result": str(task.result), "status": str(task)})
            print("GOLEM_TASK_DONE " + str(task), flush=True)
    capture["events_seen"] = events_seen[-40:]
    return results


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--budget", type=float, default=1.0)
    ap.add_argument("--yagna", default=shutil.which("yagna") or "yagna")
    ap.add_argument("--log", default=os.path.expanduser("~/.local/share/yagna/yagna.log"))
    args = ap.parse_args()
    report = {"ok": False, "tglm_address": TGLM_ADDRESS, "steps": [], "errors": [],
              "provider_id": "", "agreement_id": "", "offer_id": "", "yagna_id": "",
              "app_key": "", "offers": [], "task": None, "log": args.log}

    def record(name, out, keep_stdout=True):
        item = {"name": name, "rc": out["rc"], "seconds": out.get("seconds", 0),
                "stdout": out.get("stdout", "") if keep_stdout else "",
                "stderr": out.get("stderr", "")[-800:]}
        report["steps"].append(item)
        return item

    def parse_id(text):
        try:
            doc = json.loads(text)
        except Exception:
            return ""
        if isinstance(doc, dict):
            if isinstance(doc.get("Ok"), dict):
                doc = doc["Ok"]
            return doc.get("nodeId") or doc.get("id") or doc.get("address") or ""
        return str(doc or "")

    def parse_key(text):
        text = (text or "").strip()
        try:
            doc = json.loads(text)
            if isinstance(doc, str):
                return doc.strip().strip('"')
            if isinstance(doc, dict):
                if doc.get("key"):
                    return str(doc["key"]).strip()
                for field in ("keys", "items"):
                    for item in doc.get(field) or []:
                        if isinstance(item, dict) and item.get("key"):
                            return str(item["key"]).strip()
        except Exception:
            pass
        line = text.splitlines()[-1] if text else ""
        return line.strip().strip('"').split()[-1] if line else ""

    show = run([args.yagna, "id", "show", "--json"], timeout=60)
    record("id_show", show)
    report["yagna_id"] = parse_id(show["stdout"])
    if not report["yagna_id"]:
        plain = run([args.yagna, "id", "show"], timeout=60)
        record("id_show_plain", plain)
        report["yagna_id"] = parse_id(plain["stdout"]) or (plain["stdout"] or "").strip().splitlines()[-1]
    if not report["yagna_id"]:
        report["errors"].append("yagna id show failed")

    keys = run([args.yagna, "app-key", "list", "--json"], timeout=60)
    record("app_key_list", keys)
    key = parse_key(keys["stdout"])
    if not re.fullmatch(r"[0-9a-fA-F]{16,64}", key or ""):
        key = ""
    if not key:
        created = run([args.yagna, "app-key", "create", "requestor", "--json"], timeout=60)
        record("app_key_create", created)
        key = parse_key(created["stdout"])
    report["app_key"] = key
    if key:
        os.environ.setdefault("YAGNA_APPKEY", key)
    if not key:
        report["errors"].append("no yagna app key")

    def run_retry(name, cmd, timeout=180, attempts=30, delay=2):
        out = {}
        for attempt in range(attempts):
            out = run(cmd, timeout=timeout)
            if out["rc"] == 0:
                break
            if attempt + 1 < attempts:
                print("GOLEM_RETRY %s attempt=%d rc=%d" % (name, attempt + 1, out["rc"]), flush=True)
                time.sleep(delay)
        return record(name, out)

    run_retry("payment_init", [args.yagna, "payment", "init", "--sender"], timeout=120)
    run_retry("payment_fund", [args.yagna, "payment", "fund"], timeout=240, attempts=4, delay=3)

    if key:
        try:
            report["offers"] = list_offers(key)
        except Exception as exc:
            report["errors"].append("offers: " + str(exc))
        external = [o for o in report["offers"]
                    if o.get("provider_id") and o["provider_id"] != report["yagna_id"]]
        if external:
            report["offer_id"] = external[0].get("offer_id") or ""
            report["provider_id"] = external[0]["provider_id"]
        try:
            networks = []
            if os.environ.get("GOLEM_NETWORK"):
                networks.append(os.environ["GOLEM_NETWORK"])
            networks += ["hoodi", "holesky", "mainnet"]
            seen = set()
            for net in networks:
                if net in seen:
                    continue
                seen.add(net)
                try:
                    report["network"] = net
                    os.environ["YA_PAYMENT_NETWORK"] = net
                    os.environ["YA_PAYMENT_DRIVER"] = "erc20"
                    capture = {}
                    report["task"] = asyncio.run(yapapi_run(args.budget, net, capture))
                    if capture.get("provider_id"):
                        report["provider_id"] = capture["provider_id"]
                    if capture.get("agreement_id"):
                        report["agreement_id"] = capture["agreement_id"]
                    if capture.get("events_seen"):
                        report["yapapi_events"] = capture["events_seen"]
                    report["errors"] = [e for e in report["errors"] if not e.startswith("yapapi")]
                    break
                except Exception as exc:
                    report["errors"].append("yapapi[%s]: %s" % (net, repr(exc)[:300]))
                    report["errors"] = report["errors"][-6:]
        except Exception as exc:
            report["errors"].append("yapapi: " + repr(exc)[:400])

    log_text = yagna_log_tail(args.log)
    if log_text:
        with open(args.out + ".yagna.log", "w", encoding="utf-8") as fh:
            fh.write(log_text)
    agreement = find_agreement_id(log_text, report["yagna_id"])
    provider = find_provider_in_log(log_text, report["yagna_id"])
    if agreement and not report["agreement_id"]:
        report["agreement_id"] = agreement
    if provider and not report["provider_id"]:
        report["provider_id"] = provider
    report["ok"] = bool(report["agreement_id"] or report["task"]) and bool(
        report["provider_id"] and report["provider_id"] != report["yagna_id"])

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, default=str)
    print("GOLEM_LIVE " + json.dumps({
        "ok": report["ok"], "yagna_id": report["yagna_id"],
        "provider_id": report["provider_id"], "agreement_id": report["agreement_id"],
        "offer_id": report["offer_id"], "external_offers": len(report["offers"]),
        "task": report["task"], "errors": report["errors"],
    }, separators=(",", ":")))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
