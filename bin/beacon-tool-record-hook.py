#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

try:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import hook_bootstrap as hb
except Exception:
    hb = None


def main() -> None:
    if hb is None:
        return
    hook_input = hb.read_hook_input()
    if hook_input is None:
        return
    libs = hb.import_lib("tool_record_hook")
    if libs is None:
        return
    try:
        shared = libs["tool_record_hook"]
        root = shared.find_root(hook_input.get("cwd") or ".")
        if root is None:
            return
        shared.handle(hook_input, root)
    except Exception:
        return


if __name__ == "__main__":
    main()
