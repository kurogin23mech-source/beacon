#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path


def _ensure_beacon_cli_importable() -> None:
    script = Path(__file__).resolve()
    source_root = script.parent.parent
    if (source_root / "beacon_cli").is_dir():
        candidate = source_root
    elif script.parent.name == "_bundled_scripts":
        candidate = script.parent.parent.parent
    else:
        candidate = source_root
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


def main() -> int:
    _ensure_beacon_cli_importable()
    from beacon_cli.hooks.post_commit import main as post_commit_main

    return post_commit_main()


if __name__ == "__main__":
    raise SystemExit(main())
