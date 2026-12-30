#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))


def _emit(message: str) -> None:
    payload = {"hookSpecificOutput": {
        "hookEventName": "PostToolUse", "additionalContext": message}}
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))


def _file_path_from_payload(payload: dict) -> str:
    ti = payload.get("tool_input") or {}
    return ti.get("file_path") or ti.get("path") or ""


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
    except Exception:
        return 0
    try:
        import code_graph_reconcile
        file_path = _file_path_from_payload(payload)
        message = code_graph_reconcile.reminder_for_edit(file_path, REPO)
        if message:
            _emit(message)
    except Exception as exc:
        sys.stderr.write(f"code-graph edit hook error: {exc}\n")
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
