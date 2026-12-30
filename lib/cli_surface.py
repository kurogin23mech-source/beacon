from __future__ import annotations

import os
import re

_LIB_DIR = os.path.dirname(os.path.abspath(__file__))

SURFACE_PROBE_SENTINEL = "__ax_surface_probe__"


CLI_INTERNAL = {
    "auth_check", "common_setup", "cloud_check_project",
    "retro_default_since", "help_json", "version",
}

CLI_SHELL_TOPLEVEL = {"status", "reset"}


def enumerate_cli_verbs(commands_path: str = "") -> set:
    path = commands_path or os.path.join(_LIB_DIR, "commands.py")
    src = open(path, encoding="utf-8").read()
    m = re.search(r"\n    commands = \{(.*?)\n    \}", src, re.S)
    if not m:
        raise RuntimeError(
            "dispatch dict `commands = {...}` を lib/commands.py に見つけられません")
    keys = set(re.findall(r'"([a-z0-9_]+)":', m.group(1)))
    return {k for k in keys if k not in CLI_INTERNAL} | CLI_SHELL_TOPLEVEL
