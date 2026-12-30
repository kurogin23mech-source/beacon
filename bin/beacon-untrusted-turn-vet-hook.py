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

    event = hook_input.get("hook_event_name", "PostToolUse")
    if event and event != "PostToolUse":
        return

    libs = hb.import_lib("untrusted_turn", "tool_effect")
    if libs is None:
        return
    ut, te = libs["untrusted_turn"], libs["tool_effect"]

    try:
        tool_name = hook_input.get("tool_name") or ""
        tool_input = hook_input.get("tool_input")
        if not te.is_side_effect(tool_name, tool_input):
            return
        cwd = Path(hook_input.get("cwd") or ".")
        root = hb.find_beacon_root(cwd)
        if root is None:
            return
        session_key = ut.resolve_session_key(root, hook_input)
        state = ut.is_armed(root, session_key)
        if state is None:
            return
        if not ut.was_asked(state):
            return
        ut.vet(root, session_key)
    except Exception:
        return


if __name__ == "__main__":
    main()
