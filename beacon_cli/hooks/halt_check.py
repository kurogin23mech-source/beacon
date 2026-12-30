from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Optional


def _find_beacon_root(start: Path) -> Optional[Path]:
    cur = start.resolve()
    while True:
        if (cur / ".beacon" / "project.json").exists():
            return cur
        if cur == cur.parent:
            return None
        cur = cur.parent


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _resolve_session_id(root: Path, hook_input: dict) -> str:
    sess = _read_json(root / ".beacon" / "session.json")
    return (
        sess.get("session_id")
        or hook_input.get("session_id")
        or ""
    )


def _import_stop_signal():
    here = Path(__file__).resolve().parent
    candidates = [
        here.parent.parent.parent / "lib",
        here.parent.parent / "lib",
        here.parent / "lib",
    ]
    for lib_dir in candidates:
        candidate = lib_dir / "stop_signal.py"
        if candidate.exists():
            sys.path.insert(0, str(lib_dir))
            try:
                import stop_signal as _stop
            except Exception:
                return None
            return _stop
    return None


def _emit_inject(message: str) -> None:
    payload = {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": message,
        }
    }
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))


def main(argv: Optional[list] = None) -> int:
    try:
        raw = sys.stdin.read()
        try:
            hook_input = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            return 0

        cwd = Path(hook_input.get("cwd") or os.getcwd())
        root = _find_beacon_root(cwd)
        if root is None:
            return 0
        session_id = _resolve_session_id(root, hook_input)
        if not session_id:
            return 0
        _stop = _import_stop_signal()
        if _stop is None:
            return 0

        beacon_dir = str(root / ".beacon")
        request = _stop.read_halt_request(
            session_id, beacon_dir=beacon_dir,
        )
        if not _stop.halt_inject_needed(request):
            return 0

        message = _stop.render_halt_inject(request)
        if not message:
            return 0
        _emit_inject(message)

        try:
            _stop.acknowledge_halt_request(
                session_id, beacon_dir=beacon_dir,
                note="surfaced via PostToolUse",
            )
        except Exception:
            pass
        return 0
    except Exception:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
