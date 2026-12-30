#!/usr/bin/env python3
"""Compact Infinite Goals module.

State lives in one file: .goal-state.json (project root).
Commands:
  python3 .agent/infinite_goals.py init <goal>
  python3 .agent/infinite_goals.py status
  python3 .agent/infinite_goals.py stop
  python3 .agent/infinite_goals.py resume
  python3 .agent/infinite_goals.py turn-end <last_output_file>
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / ".goal-state.json"

DEFAULT = {
    "active": False,
    "goal": "",
    "iteration": 0,
    "max_iterations": 0,
    "status": "idle",
    "progress": "",
    "done_marker": "GOAL_DONE",
    "verify_cmd": None,
    "cancelled": False,
    "_last_output": "",
    "_repeat_count": 0,
}


def load_state():
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except Exception:
            pass
    return dict(DEFAULT)


def save_state(state):
    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n")


def run_check(cmd):
    if not cmd:
        return 0
    try:
        return subprocess.run(cmd, shell=True, cwd=str(ROOT)).returncode
    except Exception:
        return 1


def on_turn_end(last_output, state):
    if not state.get("active") or state.get("cancelled"):
        return {"stop": True}
    if state.get("max_iterations", 0) > 0 and state.get("iteration", 0) >= state.get("max_iterations", 0):
        state["active"] = False
        state["status"] = "limit_reached"
        save_state(state)
        return {"stop": True}
    done_by_agent = state.get("done_marker", "GOAL_DONE") in (last_output or "")
    verified = (state.get("verify_cmd") is None) or (run_check(state.get("verify_cmd")) == 0)
    if done_by_agent and verified:
        state["active"] = False
        state["status"] = "done"
        save_state(state)
        return {"stop": True}
    # repeat guard
    repeat = state.get("_repeat_count", 0)
    if (last_output or "").strip() == (state.get("_last_output") or "").strip():
        repeat += 1
    else:
        repeat = 0
    state["_last_output"] = (last_output or "")[:2000]
    state["_repeat_count"] = repeat
    state["iteration"] = state.get("iteration", 0) + 1
    save_state(state)
    extra = ""
    if repeat >= 3:
        extra = "\n[GUARD] Повторяешься 3 хода подряд — смени подход, не повторяй прошлый шаг."
    next_prompt = (
        f"Цель: {state.get('goal','')}\n"
        f"Итерация: {state.get('iteration',0)}\n"
        f"Progress: {state.get('progress','')}\n"
        f"Цель ещё не завершена. Проверь состояние, обнови progress в .goal-state.json и сразу выполняй следующий шаг. "
        f"Не останавливайся с вопросами; когда всё доказанно готово — выведи {state.get('done_marker','GOAL_DONE')}."
        + extra
    )
    return {"stop": False, "nextPrompt": next_prompt}


def cmd_init(goal):
    st = dict(DEFAULT)
    st["active"] = True
    st["goal"] = goal
    st["status"] = "running"
    st["iteration"] = 0
    save_state(st)
    print(json.dumps(st, ensure_ascii=False, indent=2))


def cmd_status():
    st = load_state()
    print(json.dumps(st, ensure_ascii=False, indent=2))


def cmd_stop():
    st = load_state()
    st["active"] = False
    st["cancelled"] = True
    st["status"] = "stopped"
    save_state(st)
    print("stopped")


def cmd_resume():
    st = load_state()
    st["active"] = True
    st["cancelled"] = False
    st["status"] = "running"
    save_state(st)
    print("resumed")


def cmd_turn_end(path):
    last = ""
    if path and Path(path).exists():
        last = Path(path).read_text()
    st = load_state()
    res = on_turn_end(last, st)
    print(json.dumps(res, ensure_ascii=False))


def main():
    if len(sys.argv) < 2:
        print("usage: infinite_goals.py <init|status|stop|resume|turn-end> [args]")
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd == "init":
        cmd_init(" ".join(sys.argv[2:]))
    elif cmd == "status":
        cmd_status()
    elif cmd == "stop":
        cmd_stop()
    elif cmd == "resume":
        cmd_resume()
    elif cmd == "turn-end":
        cmd_turn_end(sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        print("unknown command")
        sys.exit(1)


if __name__ == "__main__":
    main()
