#!/usr/bin/env python3
from __future__ import annotations

import subprocess
from typing import Protocol

from git_cwd import git_cwd as _git_cwd


class GitReadAdapter(Protocol):
    def current_branch(self) -> str: ...

    def branch_show_current(self, timeout: int = 5) -> str: ...

    def rev_parse_short(self, ref: str = "HEAD") -> str: ...

    def log_commits(self, from_hash: str, to_hash: str, limit: int) -> list: ...

    def log_subjects(self, limit: int, timeout: int = 5) -> list: ...

    def config_user_name(self) -> str: ...


class SubprocessGitReadAdapter:
    def current_branch(self) -> str:
        return subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            stderr=subprocess.DEVNULL, text=True, cwd=_git_cwd(),
        ).strip()

    def branch_show_current(self, timeout: int = 5) -> str:
        return subprocess.run(
            ["git", "branch", "--show-current"],
            capture_output=True, text=True, timeout=timeout, cwd=_git_cwd(),
        ).stdout.strip()

    def rev_parse_short(self, ref: str = "HEAD") -> str:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", ref],
            stderr=subprocess.DEVNULL, text=True, cwd=_git_cwd(),
        ).strip()

    def log_commits(self, from_hash: str, to_hash: str, limit: int) -> list:
        if from_hash:
            args = ["git", "log", f"{from_hash}..{to_hash}", "--format=%H %s"]
        else:
            args = ["git", "log", to_hash, "--format=%H %s", f"-{limit}"]
        out = subprocess.check_output(args, stderr=subprocess.DEVNULL, text=True,
                                      cwd=_git_cwd()).strip()
        commits = []
        for line in out.splitlines():
            if line.strip():
                parts = line.split(" ", 1)
                commits.append({"hash": parts[0][:7],
                                "message": parts[1] if len(parts) > 1 else ""})
        return commits

    def log_subjects(self, limit: int, timeout: int = 5) -> list:
        out = subprocess.run(
            ["git", "log", "--pretty=%s", f"-{limit}"],
            capture_output=True, text=True, timeout=timeout, cwd=_git_cwd(),
        ).stdout
        return [ln for ln in out.splitlines()]

    def config_user_name(self) -> str:
        return subprocess.check_output(
            ["git", "config", "user.name"],
            stderr=subprocess.DEVNULL, text=True, cwd=_git_cwd(),
        ).strip()


_adapter: GitReadAdapter = SubprocessGitReadAdapter()


def set_adapter(adapter: GitReadAdapter) -> None:
    global _adapter
    _adapter = adapter


def get_adapter() -> GitReadAdapter:
    return _adapter


def current_branch() -> str:
    return _adapter.current_branch()


def branch_show_current(timeout: int = 5) -> str:
    return _adapter.branch_show_current(timeout)


def log_subjects(limit: int, timeout: int = 5) -> list:
    return _adapter.log_subjects(limit, timeout)


def rev_parse_short(ref: str = "HEAD") -> str:
    return _adapter.rev_parse_short(ref)


def log_commits(from_hash: str = "", to_hash: str = "HEAD", limit: int = 50) -> list:
    return _adapter.log_commits(from_hash, to_hash, limit)


def config_user_name() -> str:
    return _adapter.config_user_name()
