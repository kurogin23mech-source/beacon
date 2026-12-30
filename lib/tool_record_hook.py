from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import tool_effect as _te
import tool_ledger as _tl
import tool_turn as _turn
import tool_usage_debt as _debt

NAME_KEYS = ("title", "name", "fileName", "file_name", "documentTitle",
             "subject", "query", "description")
URL_KEYS = ("url", "fileUrl", "file_url", "link")


def find_root(start) -> Optional[Path]:
    try:
        cur = Path(start).resolve()
    except Exception:
        return None
    for cand in (cur, *cur.parents):
        try:
            if (cand / ".beacon" / "project.json").exists():
                return cand
        except Exception:
            continue
    return None


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def first_str(tool_input, keys) -> str:
    if not isinstance(tool_input, dict):
        return ""
    for key in keys:
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def summary_for(tool_name: str, tool_input) -> str:
    label = first_str(tool_input, NAME_KEYS)
    return f"{tool_name}: {label}"[:300] if label else f"{tool_name} を使用"


def resolve_beacon_cli(root: Path) -> Optional[list]:
    for candidate in (Path(__file__).resolve().parent.parent / "bin" / "beacon",
                      root / "bin" / "beacon"):
        try:
            if candidate.is_file() and os.access(str(candidate), os.X_OK):
                return [str(candidate)]
        except Exception:
            continue
    found = shutil.which("beacon")
    return [found] if found else None


def _invoke_record(root: Path, tool_name: str, recorder: str, summary: str,
                   url: str) -> str:
    cmd = resolve_beacon_cli(root)
    if cmd is None:
        return "beacon-cli-not-found"
    argv = cmd + ["tool", "used", tool_name, "--summary", summary,
                  "--record", recorder, "--json"]
    if url:
        argv += ["--url", url]
    try:
        proc = subprocess.run(argv, cwd=str(root), stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=20,
                              check=False)
    except Exception as exc:
        return f"{type(exc).__name__}"
    if proc.returncode == 0:
        return ""
    try:
        body = json.loads((proc.stdout or b"").decode("utf-8") or "{}")
        return str(body.get("reason") or f"exit-{proc.returncode}")
    except Exception:
        return f"exit-{proc.returncode}"


def handle(payload: dict, root: Path) -> int:
    try:
        beacon_dir = str(root / ".beacon")
        session_key = str(payload.get("session_id") or "")
        event = payload.get("hook_event_name") or "PostToolUse"

        if event == "UserPromptSubmit":
            _turn.begin_turn(_turn.turn_path(beacon_dir), session_key, at=_now())
            return 0
        if event != "PostToolUse":
            return 0

        harness_name = str(payload.get("tool_name") or payload.get("tool") or "")
        if not harness_name:
            return 0
        tool_input = payload.get("tool_input")

        tool_name = _te.ledger_name(harness_name, tool_input)
        if not tool_name:
            return 0

        ledger = _tl.load_ledger(_tl.ledger_path(root))
        plan = _tl.record_plan(ledger, tool_name)
        action = plan.get("action")

        if _tl.is_debt_action(action):
            _debt.record_no_record_use(_debt.debt_path(beacon_dir), tool_name,
                                       reason=action, at=_now())
            return 0
        if action != "record":
            return 0

        if plan.get("grain") == _tl.GRAIN_TURN:
            turn_file = _turn.turn_path(beacon_dir)
            if _turn.current_epoch(turn_file, session_key) is not None:
                if not _turn.claim_fold(turn_file, session_key, tool_name):
                    return 0
            else:
                _turn.note_degraded(turn_file, tool_name, at=_now())

        failure = _invoke_record(root, tool_name, plan["recorder"],
                                 summary_for(tool_name, tool_input),
                                 first_str(tool_input, URL_KEYS))
        if failure:
            _debt.record_no_record_use(_debt.debt_path(beacon_dir), tool_name,
                                       reason=_debt.REASON_WRITE_FAILED,
                                       at=_now(), detail=failure)
        return 0
    except Exception:
        _debug_dump_exception(root)
        return 0


def _debug_dump_exception(root) -> None:
    if not os.environ.get("BEACON_HOOK_DEBUG"):
        return
    try:
        import traceback
        path = Path(root) / ".beacon" / "hook-debug.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"--- {_now()} tool_record_hook ---\n")
            fh.write(traceback.format_exc())
    except Exception:
        return


__all__ = ["NAME_KEYS", "URL_KEYS", "first_str", "summary_for",
           "resolve_beacon_cli", "find_root", "handle"]
