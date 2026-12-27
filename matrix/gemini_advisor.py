#!/usr/bin/env python3
"""Gemini escalation advisor.

On repeated deploy/network errors (>= 2 attempts), send the error context and
code to Gemini via the google-genai SDK and log the dialog to
GEMINI_ESCALATION_LOG.md.

API key resolution order: GEMINI_API_KEY env, GEMINI_KEY_FILE, .gemini_key in
matrix/, then GEMINI_API_KEY in <repo>/.env or matrix/.env.
"""
import datetime
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.path.join(HERE, "GEMINI_ESCALATION_LOG.md")
DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-pro")


def _read_env_file(path: str, key: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                name, value = line.split("=", 1)
                if name.strip() == key:
                    return value.strip().strip('"').strip("'")
    except Exception:
        pass
    return ""


def _resolve_api_key() -> str:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        return key
    for path in (
        os.environ.get("GEMINI_KEY_FILE", ""),
        "/opt/matrix/.gemini_key",
        os.path.join(HERE, ".gemini_key"),
    ):
        if path and os.path.exists(path):
            try:
                value = open(path, "r", encoding="utf-8").read().strip()
                if value:
                    return value
            except Exception:
                pass
    for env_file in (
        os.path.join(os.path.dirname(HERE), ".env"),
        os.path.join(HERE, ".env"),
    ):
        value = _read_env_file(env_file, "GEMINI_API_KEY")
        if value:
            return value
    return ""


def escalate(error_context: str, code_snippet: str = "", model: str = "") -> str:
    """Send context to Gemini, return suggested patch text. Logs dialog."""
    api_key = _resolve_api_key()
    model = model or DEFAULT_MODEL
    if not api_key:
        msg = "GEMINI_API_KEY not set; skipping escalation"
        _log("SKIP", error_context, msg)
        return msg
    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        prompt = (
            "You are a senior SRE. A deployment/network error occurred in an automated "
            "Mysterium node migration system. Analyze the error and code, then return a "
            "minimal patch (unified diff) and a one-line explanation.\n\n"
            f"ERROR CONTEXT:\n{error_context}\n\n"
            f"CODE:\n{code_snippet}\n"
        )
        resp = client.models.generate_content(model=model, contents=prompt)
        answer = getattr(resp, "text", "") or str(resp)
    except Exception as exc:
        answer = f"gemini call failed: {exc}"
    _log("ESCALATE", error_context, answer)
    return answer


def apply_patch(patch_text: str, target_file: str) -> bool:
    """Best-effort apply: only when Gemini returns a single fenced code block."""
    match = re.search(r"```[a-zA-Z]*\n(.*?)```", patch_text, re.S)
    if not match or not os.path.exists(target_file):
        return False
    with open(target_file, "w", encoding="utf-8") as fh:
        fh.write(match.group(1))
    _log("APPLY", target_file, "patch applied")
    return True


def _log(tag: str, ctx: str, answer: str) -> None:
    ts = datetime.datetime.utcnow().isoformat() + "Z"
    entry = (
        f"\n## {ts} — {tag}\n\n**Context:**\n```\n{ctx[:2000]}\n```\n\n"
        f"**Response:**\n{answer[:4000]}\n\n---\n"
    )
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(entry)
    except Exception:
        pass


if __name__ == "__main__":
    if len(sys.argv) > 1 and os.path.exists(sys.argv[1]):
        error_text = open(sys.argv[1], "r", encoding="utf-8").read()
    else:
        error_text = sys.argv[1] if len(sys.argv) > 1 else "no error"
    code_text = ""
    if len(sys.argv) > 2 and os.path.exists(sys.argv[2]):
        code_text = open(sys.argv[2], "r", encoding="utf-8").read()
    print(escalate(error_text, code_text))
