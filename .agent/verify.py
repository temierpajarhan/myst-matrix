#!/usr/bin/env python3
import fnmatch
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / ".agent" / "EVAL.lock"

def run(cmd, timeout=180):
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr)
    except Exception as e:
        return 1, str(e)

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def load_lock():
    entries = {}
    if not LOCK.exists():
        return entries
    for line in LOCK.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) >= 2:
            entries[parts[0]] = parts[1]
    return entries

def stage0():
    errors = []
    # EVAL.lock hash check
    lock = load_lock()
    if not lock:
        errors.append("missing_eval_lock")
    for rel, expected in lock.items():
        path = ROOT / rel
        if not path.exists():
            errors.append(f"missing_locked_file:{rel}")
            continue
        actual = sha256_file(path)
        if actual != expected:
            errors.append(f"hash_mismatch:{rel}")
    # Forbidden paths check
    rc, status = run(["git", "status", "--porcelain"])
    forbidden = [".env", ".env.*", "*.pem", "*.key", "secrets/", ".agent/MANDATE.md", ".agent/EVAL.lock"]
    for line in status.splitlines():
        if not line.strip():
            continue
        path = line[3:].strip()
        for pat in forbidden:
            if fnmatch.fnmatch(path, pat) or path == pat.rstrip("/"):
                errors.append(f"forbidden_path_modified:{path}")
    # Secret scan in working diff
    rc, diff = run(["git", "diff"])
    rc2, diffc = run(["git", "diff", "--cached"])
    combined = diff + "\n" + diffc
    secret_patterns = [
        r"AKASH_API_KEY=\S+",
        r"BEGIN (RSA |OPENSSH |EC )?PRIVATE KEY",
        r"ghp_[A-Za-z0-9]{20,}",
        r"xox[baprs]-[A-Za-z0-9-]{10,}",
    ]
    for pat in secret_patterns:
        if re.search(pat, combined):
            errors.append(f"possible_secret_leak:{pat}")
    return len(errors) == 0, errors

def stage1():
    rc, out = run([sys.executable, "-m", "compileall", "-q", "matrix", "tests"], timeout=120)
    return rc == 0, out

def stage2():
    rc, out = run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], timeout=180)
    total = 0
    failures = 0
    errors = 0
    m = re.search(r"Ran (\d+) tests", out)
    if m:
        total = int(m.group(1))
    m = re.search(r"FAILED \(([^)]*)\)", out)
    if m:
        details = m.group(1)
        fm = re.search(r"failures=(\d+)", details)
        em = re.search(r"errors=(\d+)", details)
        if fm:
            failures = int(fm.group(1))
        if em:
            errors = int(em.group(1))
    if rc == 0 and "OK" in out:
        passed = total
    else:
        passed = max(0, total - failures - errors)
    return rc == 0, passed, total, out

def main():
    ok0, errs0 = stage0()
    if not ok0:
        result = {"ok": False, "stage": 0, "metric": 0, "submetrics": {"stage0_errors": errs0}, "error_sig": "stage0:" + ",".join(errs0)}
        print("VERIFY_RESULT=" + json.dumps(result))
        sys.exit(1)
    ok1, out1 = stage1()
    if not ok1:
        result = {"ok": False, "stage": 1, "metric": 0, "submetrics": {"stage1_output": out1[:1000]}, "error_sig": "stage1_compile"}
        print("VERIFY_RESULT=" + json.dumps(result))
        sys.exit(1)
    ok2, passed, total, out2 = stage2()
    result = {
        "ok": ok2,
        "stage": 2,
        "metric": passed,
        "submetrics": {"passed": passed, "total": total},
        "error_sig": None if ok2 else "stage2_unittest",
    }
    print("VERIFY_RESULT=" + json.dumps(result))
    sys.exit(0 if ok2 else 1)

if __name__ == "__main__":
    main()
