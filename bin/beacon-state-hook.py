#!/usr/bin/env python3
from __future__ import annotations

import datetime
import json
import os
import sys
from pathlib import Path


def _find_beacon_dir(start: Path):
    try:
        cur = start.resolve()
    except Exception:
        return None
    while True:
        candidate = cur / ".beacon"
        if candidate.is_dir():
            return candidate
        if cur == cur.parent:
            return None
        cur = cur.parent


def _import_session_state_hook():
    here = Path(__file__).resolve().parent
    for lib_dir in (here.parent / "lib", here.parent.parent / "lib"):
        if (lib_dir / "session_state_hook.py").exists():
            sys.path.insert(0, str(lib_dir))
            try:
                import session_state_hook as _mod
            except Exception:
                return None
            return _mod
    return None


def _atomic_write_json(path: Path, obj: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def main() -> int:
    try:
        raw = sys.stdin.read()
    except Exception:
        return 0
    try:
        hook_input = json.loads(raw) if raw.strip() else {}
    except Exception:
        hook_input = {}

    event_name = hook_input.get("hook_event_name") or ""
    mod = _import_session_state_hook()
    if mod is None:
        return 0
    if mod.event_to_declared_state(event_name) is None:
        return 0
    now_iso = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ")

    start = Path(hook_input.get("cwd") or os.getcwd())
    beacon_dir = _find_beacon_dir(start)
    if beacon_dir is None:
        return 0
    marker_path = beacon_dir / "session-state.json"
    prev_marker = None
    try:
        with open(marker_path, encoding="utf-8") as f:
            prev_marker = json.load(f)
    except Exception:
        prev_marker = None
    detail = hook_input.get("message") or ""
    tool_name = hook_input.get("tool_name") or ""
    if not detail and tool_name == getattr(mod, "ASK_TOOL_NAME", "AskUserQuestion"):
        extract = getattr(mod, "ask_question_detail", None)
        if callable(extract):
            detail = extract(hook_input.get("tool_input"))
    marker = mod.build_state_marker(
        event_name, now_iso, prev_marker=prev_marker, detail=detail,
        tool_name=tool_name)
    if marker is None:
        return 0
    try:
        _atomic_write_json(marker_path, marker)
    except Exception as e:
        print(f"beacon-state-hook: marker write failed (non-fatal): {e}",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"beacon-state-hook: unexpected error (non-fatal): {e}",
              file=sys.stderr)
        sys.exit(0)
