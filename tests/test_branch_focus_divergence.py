from __future__ import annotations

import importlib.util
import os
import sys
from unittest.mock import patch

import pytest

_HERE = os.path.dirname(__file__)
_SCRIPT_PATH = os.path.normpath(
    os.path.join(_HERE, "..", "scripts", "check-branch-focus-divergence.py")
)
_spec = importlib.util.spec_from_file_location("check_branch_focus", _SCRIPT_PATH)
check_branch_focus = importlib.util.module_from_spec(_spec)
sys.modules["check_branch_focus"] = check_branch_focus
_spec.loader.exec_module(check_branch_focus)


def _runner(table: dict):
    def fake(args, timeout=5):
        key = " ".join(args)
        return table.get(key, "")
    return fake


def test_in_worktree_no_warning(monkeypatch):
    table = {
        "git rev-parse --git-dir": "/repo/.git/worktrees/feat-x",
        "git rev-parse --git-common-dir": "/repo/.git",
    }
    monkeypatch.setattr(check_branch_focus, "_run", _runner(table))
    assert check_branch_focus.check_divergence() is False


def test_no_git_repo_no_warning(monkeypatch):
    monkeypatch.setattr(check_branch_focus, "_run", _runner({}))
    assert check_branch_focus.check_divergence() is False


def test_on_default_branch_no_warning(monkeypatch):
    table = {
        "git rev-parse --git-dir": "/repo/.git",
        "git rev-parse --git-common-dir": "/repo/.git",
        "git branch --show-current": "main",
        "git symbolic-ref refs/remotes/origin/HEAD": "refs/remotes/origin/main",
    }
    monkeypatch.setattr(check_branch_focus, "_run", _runner(table))
    assert check_branch_focus.check_divergence() is False


def test_default_branch_falls_back_to_main(monkeypatch):
    table = {
        "git rev-parse --git-dir": "/repo/.git",
        "git rev-parse --git-common-dir": "/repo/.git",
        "git branch --show-current": "main",
    }
    monkeypatch.setattr(check_branch_focus, "_run", _runner(table))
    assert check_branch_focus.check_divergence() is False


def test_detached_head_no_warning(monkeypatch):
    table = {
        "git rev-parse --git-dir": "/repo/.git",
        "git rev-parse --git-common-dir": "/repo/.git",
        "git branch --show-current": "",
    }
    monkeypatch.setattr(check_branch_focus, "_run", _runner(table))
    assert check_branch_focus.check_divergence() is False


def test_single_session_no_warning(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    cwd = os.getcwd()
    table = {
        "git rev-parse --git-dir": "/repo/.git",
        "git rev-parse --git-common-dir": "/repo/.git",
        "git branch --show-current": "feat/ms-99",
        "git symbolic-ref refs/remotes/origin/HEAD": "refs/remotes/origin/main",
        "beacon bus directory --live --json":
            f'[{{"cwd": "{cwd}", "session_id": "sid-A"}}]',
    }
    monkeypatch.setattr(check_branch_focus, "_run", _runner(table))
    assert check_branch_focus.check_divergence() is False


def test_two_sessions_different_cwd_no_warning(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    cwd = os.getcwd()
    table = {
        "git rev-parse --git-dir": "/repo/.git",
        "git rev-parse --git-common-dir": "/repo/.git",
        "git branch --show-current": "feat/ms-99",
        "git symbolic-ref refs/remotes/origin/HEAD": "refs/remotes/origin/main",
        "beacon bus directory --live --json":
            f'[{{"cwd": "{cwd}", "session_id": "sid-A"}},'
            f' {{"cwd": "/some/other/place", "session_id": "sid-B"}}]',
    }
    monkeypatch.setattr(check_branch_focus, "_run", _runner(table))
    assert check_branch_focus.check_divergence() is False


def test_two_sessions_same_cwd_emits_warning(monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)
    cwd = os.getcwd()
    table = {
        "git rev-parse --git-dir": "/repo/.git",
        "git rev-parse --git-common-dir": "/repo/.git",
        "git branch --show-current": "ms-65-ms-dispatch",
        "git symbolic-ref refs/remotes/origin/HEAD": "refs/remotes/origin/main",
        "beacon bus directory --live --json":
            f'[{{"cwd": "{cwd}", "session_id": "sid-A"}},'
            f' {{"cwd": "{cwd}", "session_id": "sid-B"}}]',
    }
    monkeypatch.setattr(check_branch_focus, "_run", _runner(table))

    triggered = check_branch_focus.check_divergence()

    assert triggered is True
    err = capsys.readouterr().err
    assert "ms-65 e-1481" in err
    assert "ms-65-ms-dispatch" in err
    assert "main project root" in err
    assert "2 セッション" in err
    assert "beacon milestone start" in err
    assert "block しません" in err


def test_main_function_exits_zero(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    cwd = os.getcwd()
    table = {
        "git rev-parse --git-dir": "/repo/.git",
        "git rev-parse --git-common-dir": "/repo/.git",
        "git branch --show-current": "feat/x",
        "git symbolic-ref refs/remotes/origin/HEAD": "refs/remotes/origin/main",
        "beacon bus directory --live --json":
            f'[{{"cwd": "{cwd}"}}, {{"cwd": "{cwd}"}}]',
    }
    monkeypatch.setattr(check_branch_focus, "_run", _runner(table))

    rc = check_branch_focus.main()
    assert rc == 0
