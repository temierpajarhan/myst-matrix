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
    for query in ("?limit=200", "?limit=100&runtime=vm"):
        try:
            doc = api_get("/market-api/v1/offers" + query, key)
            items.extend(doc.get("items") or [])
            if items:
                break
        except Exception as exc:
            print("GOLEM_OFFERS_ERROR " + str(exc)[:200], flush=True)
        time.sleep(2)
    seen = set()
    out = []
    for offer in items:
        prov = offer.get("providerId") or offer.get("provider_id")
        oid = offer.get("id")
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


async def yapapi_worker(ctx, _data):
    script = ctx.new_script()
    script.run("/bin/sh", "-c",
               "echo golem-live-task-ok; uname -a; cat /etc/alpine-release 2>/dev/null || true")
    yield script


async def yapapi_run(budget):
    from yapapi import Golem
    from yapapi.payload import vm

    results = []
    async with Golem(budget=budget, subnet_tag="public") as golem:
        payload = vm.repo(image_hash=ALPINE_HASH)
        async for task in golem.execute_tasks(yapapi_worker, [None], payload=payload,
                                               timeout=360):
            results.append({"result": str(task.result), "status": str(task)})
            print("GOLEM_TASK_DONE " + str(task), flush=True)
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

    show = run([args.yagna, "id", "show", "--json"], timeout=60)
    record("id_show", show)
    try:
        report["yagna_id"] = json.loads(show["stdout"]).get("id", "")
    except Exception:
        report["yagna_id"] = (show["stdout"] or "").strip().splitlines()[-1] if show["stdout"] else ""
    if not report["yagna_id"]:
        report["errors"].append("yagna id show failed")

    keys = run([args.yagna, "app-key", "list", "--json"], timeout=60)
    record("app_key_list", keys)
    key = ""
    try:
        parsed = json.loads(keys["stdout"])
        if isinstance(parsed, dict):
            parsed = parsed.get("keys") or parsed.get("items") or [parsed]
        for item in parsed or []:
            if isinstance(item, dict) and item.get("key"):
                key = item["key"]
                break
    except Exception:
        pass
    if not key:
        created = run([args.yagna, "app-key", "create", "requestor", "--json"], timeout=60)
        record("app_key_create", created)
        try:
            doc = json.loads(created["stdout"])
            key = doc.get("key") or ""
        except Exception:
            key = (created["stdout"] or "").strip().splitlines()[-1] if created["stdout"] else ""
        if key and " " in key:
            key = key.split()[-1]
    report["app_key"] = key
    if not key:
        report["errors"].append("no yagna app key")

    record("payment_init", run([args.yagna, "payment", "init", "--sender"], timeout=180))
    record("payment_fund", run([args.yagna, "payment", "fund"], timeout=240))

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
            report["task"] = asyncio.run(yapapi_run(args.budget))
        except Exception as exc:
            report["errors"].append("yapapi: " + repr(exc)[:400])

    log_text = yagna_log_tail(args.log)
    if log_text:
        with open(args.out + ".yagna.log", "w", encoding="utf-8") as fh:
            fh.write(log_text)
    agreement = find_agreement_id(log_text, report["yagna_id"])
    provider = find_provider_in_log(log_text, report["yagna_id"])
    if agreement:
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
