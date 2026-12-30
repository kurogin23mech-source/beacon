from __future__ import annotations

import os
import subprocess
from typing import Optional


class WorktreeError(RuntimeError):
    pass


class GitNotInstalledError(WorktreeError):
    pass


class WorktreeCreateError(WorktreeError):
    pass


def create_workspace(
    workspace_path: str,
    branch_name: str,
    *,
    runner: Optional[callable] = None,
) -> dict:
    abs_workspace_path = os.path.abspath(workspace_path)
    result = {
        "workspace_path": workspace_path,
        "abs_workspace_path": abs_workspace_path,
        "branch_name": branch_name,
        "created": False,
        "branch_created": False,
    }

    if os.path.exists(abs_workspace_path):
        return result

    run = runner or subprocess.run
    try:
        first = run(
            ["git", "worktree", "add", abs_workspace_path, "-b", branch_name],
            capture_output=True, text=True,
        )
    except FileNotFoundError as exc:
        raise GitNotInstalledError("git not found in PATH") from exc

    if first.returncode == 0:
        result["created"] = True
        result["branch_created"] = True
        return result

    second = run(
        ["git", "worktree", "add", abs_workspace_path, branch_name],
        capture_output=True, text=True,
    )
    if second.returncode == 0:
        result["created"] = True
        result["branch_created"] = False
        return result

    raise WorktreeCreateError(
        f"git worktree add failed.\n"
        f"  with -b: {first.stderr.strip()}\n"
        f"  without -b: {second.stderr.strip()}"
    )


__all__ = [
    "create_workspace",
    "WorktreeError",
    "GitNotInstalledError",
    "WorktreeCreateError",
]
