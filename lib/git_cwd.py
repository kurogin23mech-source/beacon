#!/usr/bin/env python3
from __future__ import annotations

import os
import subprocess
import sys

ENV_VAR = "BEACON_INVOCATION_CWD"

_resolved: dict = {}


def _is_work_tree(path) -> bool:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=path, capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0 and out.stdout.strip() == "true"


def git_cwd():
    raw = os.environ.get(ENV_VAR) or ""
    key = raw.strip()
    if not key:
        return None
    if key in _resolved:
        return _resolved[key]

    path = os.path.expanduser(key)
    usable = None
    if os.path.isdir(path) and _is_work_tree(path):
        usable = path
    else:
        print(
            "Warning: %s=%r は git の作業ツリーとして使えません。"
            "この git 操作はプロセスの作業ディレクトリで実行します。" % (ENV_VAR, key),
            file=sys.stderr,
        )
    _resolved[key] = usable
    return usable


def reset_cache() -> None:
    _resolved.clear()
