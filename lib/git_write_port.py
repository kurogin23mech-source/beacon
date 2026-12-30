#!/usr/bin/env python3
from __future__ import annotations

import subprocess
from typing import Protocol

from git_cwd import git_cwd as _git_cwd


class GitWriteAdapter(Protocol):
    def tag(self, name: str) -> None: ...

    def tag_force(self, name: str, rev: str, timeout: int = 10) -> None: ...

    def push_tag_force(self, remote: str, name: str, timeout: int = 30) -> None: ...


class SubprocessGitWriteAdapter:
    def tag(self, name: str) -> None:
        subprocess.run(["git", "tag", name], check=True, capture_output=True,
                       cwd=_git_cwd())

    def tag_force(self, name: str, rev: str, timeout: int = 10) -> None:
        subprocess.run(["git", "tag", "-f", name, rev],
                       check=True, capture_output=True, text=True, timeout=timeout,
                       cwd=_git_cwd())

    def push_tag_force(self, remote: str, name: str, timeout: int = 30) -> None:
        subprocess.run(["git", "push", "-f", remote, name],
                       check=True, capture_output=True, text=True, timeout=timeout,
                       cwd=_git_cwd())


_adapter: GitWriteAdapter = SubprocessGitWriteAdapter()


def set_adapter(adapter: GitWriteAdapter) -> None:
    global _adapter
    _adapter = adapter


def get_adapter() -> GitWriteAdapter:
    return _adapter


def tag(name: str) -> None:
    _adapter.tag(name)


def tag_force(name: str, rev: str, timeout: int = 10) -> None:
    _adapter.tag_force(name, rev, timeout)


def push_tag_force(remote: str, name: str, timeout: int = 30) -> None:
    _adapter.push_tag_force(remote, name, timeout)
