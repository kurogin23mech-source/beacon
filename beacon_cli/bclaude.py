from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional


_FALSY_BUS_VALUES = {"", "0", "false", "no", "off"}


def _env_opt_out() -> Optional[str]:
    val = os.environ.get("BEACON_NO_BUS")
    if val is None:
        return None
    if val in _FALSY_BUS_VALUES:
        return None
    return "env BEACON_NO_BUS"


def _read_bus_disabled(path: Path) -> bool:
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    bus = data.get("bus")
    if not isinstance(bus, dict):
        return False
    return bool(bus.get("disabled"))


def _project_opt_out() -> Optional[str]:
    p = Path(".beacon") / "project.json"
    if p.exists() and _read_bus_disabled(p):
        return "project .beacon/project.json"
    return None


def _global_opt_out() -> Optional[str]:
    home = os.environ.get("HOME") or os.environ.get("USERPROFILE") or ""
    if not home:
        return None
    g = Path(home) / ".beacon" / "config.json"
    if g.exists() and _read_bus_disabled(g):
        return "global ~/.beacon/config.json"
    return None


def _opt_out_reason() -> Optional[str]:
    for probe in (_env_opt_out, _project_opt_out, _global_opt_out):
        reason = probe()
        if reason:
            return reason
    return None


def _find_bash_wrapper() -> Optional[Path]:
    here = Path(__file__).resolve().parent.parent
    candidate = here / "bin" / "bclaude"
    if candidate.exists():
        return candidate
    return None


def _eprint(msg: str) -> None:
    print(msg, file=sys.stderr)


def _exec_bash_wrapper(wrapper: Path, argv: list[str]) -> int:
    bash = shutil.which("bash")
    if bash is None:
        return _python_forward(argv)
    try:
        return subprocess.call([bash, str(wrapper), *argv])
    except OSError as exc:
        _eprint(f"bclaude: failed to launch bash wrapper: {exc}")
        return 2


def _python_forward(argv: list[str]) -> int:
    claude_bin = shutil.which("claude")
    if claude_bin is None:
        _eprint("bclaude: 'claude' is not on PATH. Install Claude Code first.")
        _eprint("  https://docs.claude.com/claude-code/install")
        return 127

    reason = _opt_out_reason()
    if reason:
        _eprint(f"[bclaude] DM opt-out detected ({reason}), launching plain claude")
        cmd = [claude_bin, *argv]
    else:
        cmd = [
            claude_bin,
            "--dangerously-load-development-channels",
            "server:beacon-bus",
            *argv,
        ]

    try:
        return subprocess.call(cmd)
    except OSError as exc:
        _eprint(f"bclaude: failed to launch claude: {exc}")
        return 2


def main(argv: Optional[list[str]] = None) -> int:
    if argv is None:
        argv = sys.argv[1:]

    if os.name == "nt":
        return _python_forward(argv)

    wrapper = _find_bash_wrapper()
    if wrapper is not None:
        return _exec_bash_wrapper(wrapper, argv)

    return _python_forward(argv)


if __name__ == "__main__":
    raise SystemExit(main())
