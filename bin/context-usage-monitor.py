#!/usr/bin/env python3
from __future__ import annotations

import os
import sys
from pathlib import Path


def _try_package_import() -> int | None:
    try:
        from beacon_cli.hooks.context_monitor import main
    except Exception:
        return None
    return main()


def _try_in_tree_import() -> int | None:
    here = Path(__file__).resolve().parent
    repo_root = here.parent
    sys.path.insert(0, str(repo_root))
    try:
        from beacon_cli.hooks.context_monitor import main
    except Exception:
        return None
    return main()


def main() -> int:
    rc = _try_package_import()
    if rc is not None:
        return rc
    rc = _try_in_tree_import()
    if rc is not None:
        return rc
    warn = ("⚠ Beacon context-usage monitor could not import beacon_cli — this "
            "Stop hook is a no-op, so context-usage % and 20/40/60/80% notices "
            "will NOT update until the install is repaired (reinstall beacon via "
            "pipx, or check the hook command path in settings.json).")
    sys.stderr.write(f"[context-monitor] {warn}\n")
    try:
        import json as _json
        sys.stdout.write(_json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "Stop",
                "additionalContext": warn,
            }
        }, ensure_ascii=False))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
