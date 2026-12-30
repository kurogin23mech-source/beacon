from __future__ import annotations

import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import worktree


def _result(returncode: int, stderr: str = "") -> SimpleNamespace:
    return SimpleNamespace(returncode=returncode, stderr=stderr, stdout="")


def test_existing_path_is_idempotent_returns_created_false(tmp_path, monkeypatch):
    existing = tmp_path / "already-there"
    existing.mkdir()
    runner = MagicMock()

    out = worktree.create_workspace(str(existing), "ms-65-foo", runner=runner)

    assert out["created"] is False
    assert out["abs_workspace_path"] == str(existing.resolve())
    assert out["branch_name"] == "ms-65-foo"
    runner.assert_not_called()


def test_happy_path_with_new_branch(tmp_path):
    target = tmp_path / "wt"
    runner = MagicMock(return_value=_result(0))

    out = worktree.create_workspace(str(target), "ms-65-dispatch", runner=runner)

    assert out["created"] is True
    assert out["branch_created"] is True
    runner.assert_called_once()
    cmd = runner.call_args[0][0]
    assert cmd[:3] == ["git", "worktree", "add"]
    assert "-b" in cmd
    assert "ms-65-dispatch" in cmd


def test_branch_already_exists_retry_without_dash_b(tmp_path):
    target = tmp_path / "wt"
    runner = MagicMock(side_effect=[
        _result(128, "fatal: A branch named 'ms-65-x' already exists."),
        _result(0),
    ])

    out = worktree.create_workspace(str(target), "ms-65-x", runner=runner)

    assert out["created"] is True
    assert out["branch_created"] is False
    assert runner.call_count == 2
    second_cmd = runner.call_args_list[1][0][0]
    assert "-b" not in second_cmd
    assert "ms-65-x" in second_cmd


def test_both_attempts_fail_raises_with_both_stderrs(tmp_path):
    target = tmp_path / "wt"
    runner = MagicMock(side_effect=[
        _result(128, "first failure detail"),
        _result(128, "second failure detail"),
    ])

    with pytest.raises(worktree.WorktreeCreateError) as exc_info:
        worktree.create_workspace(str(target), "ms-65-y", runner=runner)

    msg = str(exc_info.value)
    assert "first failure detail" in msg
    assert "second failure detail" in msg


def test_git_not_installed_raises_specific_error(tmp_path):
    target = tmp_path / "wt"
    runner = MagicMock(side_effect=FileNotFoundError("no such file: git"))

    with pytest.raises(worktree.GitNotInstalledError):
        worktree.create_workspace(str(target), "ms-65-z", runner=runner)


def test_relative_path_resolves_to_abs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    runner = MagicMock(return_value=_result(0))

    out = worktree.create_workspace(".worktrees/ms-65-abc", "ms-65-abc", runner=runner)

    assert out["workspace_path"] == ".worktrees/ms-65-abc"
    assert os.path.isabs(out["abs_workspace_path"])
    assert out["abs_workspace_path"].endswith(".worktrees/ms-65-abc")
    cmd = runner.call_args[0][0]
    assert out["abs_workspace_path"] in cmd
