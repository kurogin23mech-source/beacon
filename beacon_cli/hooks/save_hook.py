from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional


def _import_shared():
    here = Path(__file__).resolve().parent
    for lib_dir in (here.parent / "_bundled_lib",
                    here.parent.parent / "lib",
                    here.parent / "lib"):
        try:
            if not (lib_dir / "tool_record_hook.py").exists():
                continue
        except Exception:
            continue
        if str(lib_dir) not in sys.path:
            sys.path.insert(0, str(lib_dir))
        try:
            import tool_record_hook
            return tool_record_hook
        except Exception:
            return None
    return None


def main(argv: Optional[list] = None) -> int:
    try:
        raw = sys.stdin.read()
        try:
            payload = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            return 0
        if not isinstance(payload, dict):
            return 0

        shared = _import_shared()
        if shared is None:
            return 0

        root = shared.find_root(payload.get("cwd") or ".")
        if root is None:
            return 0
        shared.handle(payload, root)
        return 0
    except Exception:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
