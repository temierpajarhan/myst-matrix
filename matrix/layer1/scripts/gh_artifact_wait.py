#!/usr/bin/env python3
"""Wait for a workflow artifact of the current run and download it.

Machine 2 uploads `pole-a-state`; Machine 3 polls the GitHub Actions REST API
(public internet) until the artifact appears, then unpacks it. No extra secret
is needed: GITHUB_TOKEN has actions:read for its own run.
"""
import argparse
import io
import json
import os
import sys
import time
import urllib.request
import zipfile


def api_get(url, token, raw=False):
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json" if not raw else "*/*",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "matrix-swarm-live-flight",
    })
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    return data if raw else json.loads(data.decode() or "{}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--timeout", type=int, default=900)
    args = ap.parse_args()
    token = os.environ.get("GITHUB_TOKEN")
    repo = os.environ.get("GITHUB_REPOSITORY")
    run_id = os.environ.get("GITHUB_RUN_ID")
    if not token or not repo or not run_id:
        print("GITHUB_TOKEN/GITHUB_REPOSITORY/GITHUB_RUN_ID required", file=sys.stderr)
        return 2
    base = f"https://api.github.com/repos/{repo}/actions/runs/{run_id}/artifacts"
    deadline = time.time() + args.timeout
    artifact = None
    while time.time() < deadline:
        try:
            doc = api_get(f"{base}?name={args.name}&per_page=100", token)
            items = [a for a in doc.get("artifacts") or [] if a.get("name") == args.name
                     and not a.get("expired")]
            if items:
                artifact = items[0]
                break
            print("WAIT_ARTIFACT " + args.name + " not ready yet", flush=True)
        except Exception as exc:
            print("WAIT_ARTIFACT error: " + str(exc)[:200], flush=True)
        time.sleep(6)
    if not artifact:
        print("ARTIFACT_TIMEOUT " + args.name, file=sys.stderr)
        return 1
    url = artifact.get("archive_download_url")
    data = api_get(url, token, raw=True)
    os.makedirs(args.out, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = zf.namelist()
        zf.extractall(args.out)
    print("ARTIFACT_OK " + json.dumps({"name": args.name, "id": artifact.get("id"),
                                       "size_in_bytes": artifact.get("size_in_bytes"),
                                       "files": names}, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
