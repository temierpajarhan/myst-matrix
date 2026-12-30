#!/usr/bin/env python3
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".agent" / "last_sensor.json"

def run(cmd):
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as e:
        return 1, str(e)

git_status = run(["git", "status", "--porcelain"])[1].splitlines()
head = run(["git", "rev-parse", "HEAD"])[1].strip()
inbox_path = ROOT / ".agent" / "INBOX.md"
inbox = inbox_path.read_text() if inbox_path.exists() else ""
compile_rc, compile_out = run([sys.executable, "-m", "compileall", "-q", "matrix", "tests"])

p0 = []
p1 = []
if compile_rc != 0:
    p0.append("compile_failed")
if git_status:
    p1.append("git_dirty")
inbox_items = [line.strip() for line in inbox.splitlines() if line.strip() and not line.startswith("#")]

payload = {
    "head": head,
    "git_status": git_status,
    "inbox_items": inbox_items,
    "compile_ok": compile_rc == 0,
    "compile_output": compile_out[:500],
}
sensor_hash = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
previous = {}
if STATE.exists():
    try:
        previous = json.loads(STATE.read_text())
    except Exception:
        previous = {}
changed = previous.get("hash") != sensor_hash
result = {
    "hash": sensor_hash,
    "changed": changed,
    "p0": p0,
    "p1": p1,
    "inbox_items": inbox_items,
}
STATE.write_text(json.dumps({"hash": sensor_hash, "payload": payload}, indent=2))
print("SENSOR_RESULT=" + json.dumps(result, separators=(",", ":")))
