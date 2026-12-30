#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import subprocess
import sys


def _run(args: list[str], timeout: int = 5) -> str:
    try:
        result = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout,
        )
        return result.stdout.strip() if result.returncode == 0 else ""
    except (FileNotFoundError, OSError, subprocess.SubprocessError):
        return ""


def is_in_main_project_root() -> bool:
    gd = _run(["git", "rev-parse", "--git-dir"])
    cd = _run(["git", "rev-parse", "--git-common-dir"])
    if not gd or not cd:
        return False
    return os.path.abspath(gd) == os.path.abspath(cd)


def detect_default_branch() -> str:
    out = _run(["git", "symbolic-ref", "refs/remotes/origin/HEAD"])
    if out:
        parts = out.rsplit("/", 1)
        if len(parts) == 2 and parts[1]:
            return parts[1]
    return "main"


def count_live_bridges_same_cwd(cwd: str) -> int:
    raw = _run(["beacon", "bus", "directory", "--live", "--json"])
    if not raw:
        return 0
    try:
        sessions = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return 0
    if not isinstance(sessions, list):
        return 0
    return sum(1 for s in sessions if isinstance(s, dict) and s.get("cwd") == cwd)


def emit_warning(cwd: str, branch: str, default: str, bridge_count: int) -> None:
    others = bridge_count - 1
    lines = [
        "⚠ branch / workspace 乖離の警告 (ms-65 e-1481):",
        f"   cwd       : {cwd} (main project root)",
        f"   branch    : {branch} (default は {default})",
        f"   live 並走  : {bridge_count} セッション (自分含む)",
        "",
        f"   このセッションは main project root で『{branch}』ブランチに居ますが、",
        f"   同 cwd に他に {others} 個のセッションが live です。",
        "   別のセッションが git checkout でブランチを切り替えると、ここで commit/edit",
        "   している作業も巻き込まれる可能性があります (2026-06-10 のインシデントと同型)。",
        "",
        "   推奨: `beacon milestone start <ms-id>` で .worktrees/<ms-slug>/ に作業領域",
        "   を切り出し、cd した上で新しい bclaude を起動して作業を続けてください。",
        "   この警告は block しません (= commit / session-start はそのまま続行)。",
    ]
    for line in lines:
        print(line, file=sys.stderr)


def check_divergence() -> bool:
    if not is_in_main_project_root():
        return False
    branch = _run(["git", "branch", "--show-current"])
    if not branch:
        return False
    default = detect_default_branch()
    if branch == default:
        return False
    cwd = os.getcwd()
    bridge_count = count_live_bridges_same_cwd(cwd)
    if bridge_count < 2:
        return False
    emit_warning(cwd, branch, default, bridge_count)
    return True


def main() -> int:
    check_divergence()
    return 0


if __name__ == "__main__":
    sys.exit(main())
