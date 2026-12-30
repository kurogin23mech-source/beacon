from __future__ import annotations

import io
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Optional
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands
import cmd_milestone


@pytest.fixture
def project(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        beacon_dir = Path(tmp) / ".beacon"
        beacon_dir.mkdir()
        (beacon_dir / "agent.json").write_text(
            json.dumps({"name": "test-claude"}), encoding="utf-8"
        )
        project_file = beacon_dir / "project.json"
        project_file.write_text(
            json.dumps({
                "name": "test",
                "milestones": [
                    {
                        "id": "ms-51",
                        "title": "MS への挙手 → 自動 branch + join",
                        "status": "todo",
                        "entries": [],
                        "progress": 0,
                    }
                ],
                "summary": "",
            }),
            encoding="utf-8",
        )
        monkeypatch.setenv("BEACON_PROJECT_FILE", str(project_file))
        monkeypatch.delenv("BEACON_CLOUD", raising=False)
        monkeypatch.setenv("BEACON_OPERATIONS_BACKEND", "local")
        monkeypatch.chdir(tmp)
        monkeypatch.delenv("BEACON_AGENT_PARENT", raising=False)
        monkeypatch.delenv("BEACON_AGENT_CHILD_ID", raising=False)
        monkeypatch.delitem(sys.modules, "firestore_client", raising=False)
        yield Path(tmp)


def _load(project_dir: Path) -> dict:
    return json.loads(
        (project_dir / ".beacon" / "project.json").read_text(encoding="utf-8")
    )


def _ms(project_dir: Path, ms_id: str = "ms-51") -> dict:
    for ms in _load(project_dir).get("milestones", []):
        if ms["id"] == ms_id:
            return ms
    raise AssertionError(f"{ms_id} not found")


class _R:
    def __init__(self, stdout: str = "", returncode: int = 0, stderr: str = ""):
        self.stdout = stdout
        self.returncode = returncode
        self.stderr = stderr


def _mock_git(monkeypatch, *, in_repo: bool = True, current: str = "main",
              exists_branches=(), in_worktree: bool = True,
              worktree_add_succeeds: bool = True):
    calls = []

    def fake_run(args, **kwargs):
        calls.append(list(args))
        if args[:3] == ["git", "rev-parse", "--is-inside-work-tree"]:
            return _R(stdout="true\n" if in_repo else "", returncode=0 if in_repo else 128)
        if args[:3] == ["git", "rev-parse", "--git-dir"]:
            gd = "/repo/.git/worktrees/x" if in_worktree else "/repo/.git"
            return _R(stdout=gd + "\n", returncode=0)
        if args[:3] == ["git", "rev-parse", "--git-common-dir"]:
            return _R(stdout="/repo/.git\n", returncode=0)
        if args[:3] == ["git", "branch", "--show-current"]:
            return _R(stdout=current + "\n")
        if args[:3] == ["git", "show-ref", "--verify"]:
            wanted_ref = args[-1]
            wanted_branch = wanted_ref.replace("refs/heads/", "")
            return _R(returncode=0 if wanted_branch in exists_branches else 1)
        if args[:2] == ["git", "checkout"]:
            return _R(returncode=0)
        if args[:3] == ["git", "worktree", "add"]:
            return _R(returncode=0 if worktree_add_succeeds else 128,
                      stderr="" if worktree_add_succeeds else "simulated worktree add failure")
        return _R(returncode=1)

    monkeypatch.setattr(commands.subprocess, "run", fake_run)
    import worktree as _worktree
    monkeypatch.setattr(_worktree.subprocess, "run", fake_run)
    return calls


def test_start_creates_branch_and_adds_assignee(project, monkeypatch, capsys):
    calls = _mock_git(monkeypatch, in_repo=True, current="main", exists_branches=())
    monkeypatch.setenv("BEACON_MS_ID", "ms-51")

    commands.cmd_milestone_start()

    ms = _ms(project)
    assert ms["status"] == "in_progress"
    assert ms["assignee"] == "test-claude"

    checkout_calls = [c for c in calls if c[:3] == ["git", "checkout", "-b"]]
    assert len(checkout_calls) == 1
    branch = checkout_calls[0][3]
    assert branch.startswith("ms-51-")
    out = capsys.readouterr().out
    assert "Activated" in out
    assert "test-claude" in out
    assert branch in out


def test_start_switches_to_existing_branch(project, monkeypatch, capsys):
    import branch as _branch
    expected = _branch.ms_branch_name(
        "ms-51", "MS への挙手 → 自動 branch + join"
    )
    calls = _mock_git(
        monkeypatch, in_repo=True, current="main",
        exists_branches=(expected,),
    )
    monkeypatch.setenv("BEACON_MS_ID", "ms-51")

    commands.cmd_milestone_start()

    create_calls = [c for c in calls if c[:3] == ["git", "checkout", "-b"]]
    switch_calls = [c for c in calls if c == ["git", "checkout", expected]]
    assert not create_calls
    assert switch_calls
    out = capsys.readouterr().out
    assert "switched" in out


def test_start_no_op_when_already_on_branch(project, monkeypatch, capsys):
    import branch as _branch
    expected = _branch.ms_branch_name(
        "ms-51", "MS への挙手 → 自動 branch + join"
    )
    calls = _mock_git(
        monkeypatch, in_repo=True, current=expected,
        exists_branches=(expected,),
    )
    monkeypatch.setenv("BEACON_MS_ID", "ms-51")

    commands.cmd_milestone_start()

    co = [c for c in calls if c[:2] == ["git", "checkout"]]
    assert not co
    out = capsys.readouterr().out
    assert "already on it" in out


def test_start_skips_branch_when_not_a_git_repo(project, monkeypatch, capsys):
    calls = _mock_git(monkeypatch, in_repo=False)
    monkeypatch.setenv("BEACON_MS_ID", "ms-51")

    commands.cmd_milestone_start()

    ms = _ms(project)
    assert ms["status"] == "in_progress"
    assert ms["assignee"] == "test-claude"
    co = [c for c in calls if c[:2] == ["git", "checkout"]]
    assert not co
    out = capsys.readouterr().out
    assert "branch:" not in out


def test_start_no_branch_flag_skips_git(project, monkeypatch, capsys):
    calls = _mock_git(monkeypatch, in_repo=True)
    monkeypatch.setenv("BEACON_MS_ID", "ms-51")
    monkeypatch.setenv("BEACON_NO_BRANCH", "1")

    commands.cmd_milestone_start()

    non_identity = [c for c in calls if c[:3] != ["git", "config", "user.email"]]
    assert not non_identity, non_identity


def test_start_no_assignee_flag_skips_assignee(project, monkeypatch, capsys):
    _mock_git(monkeypatch, in_repo=True)
    monkeypatch.setenv("BEACON_MS_ID", "ms-51")
    monkeypatch.setenv("BEACON_NO_ASSIGNEE", "1")

    commands.cmd_milestone_start()

    ms = _ms(project)
    assert ms["status"] == "in_progress"
    assert "assignee" not in ms or not ms["assignee"]


def test_start_duplicate_actor_is_idempotent(project, monkeypatch):
    _mock_git(monkeypatch, in_repo=True)
    monkeypatch.setenv("BEACON_MS_ID", "ms-51")

    commands.cmd_milestone_start()
    commands.cmd_milestone_start()

    ms = _ms(project)
    assert ms["assignee"] == "test-claude"


def test_start_from_main_root_creates_worktree(project, monkeypatch, capsys):
    calls = _mock_git(monkeypatch, in_repo=True, in_worktree=False)
    monkeypatch.setenv("BEACON_MS_ID", "ms-51")

    commands.cmd_milestone_start()

    wt_calls = [c for c in calls if c[:3] == ["git", "worktree", "add"]]
    assert wt_calls, f"expected 'git worktree add' call, got: {calls}"
    target = wt_calls[0][3]
    assert ".worktrees/ms-51-" in target.replace(os.sep, "/")
    checkout_calls = [c for c in calls if c[:2] == ["git", "checkout"]]
    assert not checkout_calls, (
        "main-root MS start must not run 'git checkout' in the current cwd "
        "(= the bug ms-65 e-1477 was created to fix); calls were: "
        + repr(calls)
    )

    out = capsys.readouterr().out
    assert "Activated" in out
    assert ".worktrees/ms-51-" in out
    assert "bclaude" in out


def test_start_from_main_root_idempotent_when_worktree_exists(project, monkeypatch, capsys):
    import branch as _branch
    branch_name = _branch.ms_branch_name("ms-51", "MS への挙手 → 自動 branch + join")
    target_dir = project / ".worktrees" / branch_name
    target_dir.mkdir(parents=True)

    calls = _mock_git(monkeypatch, in_repo=True, in_worktree=False)
    monkeypatch.setenv("BEACON_MS_ID", "ms-51")

    commands.cmd_milestone_start()

    wt_calls = [c for c in calls if c[:3] == ["git", "worktree", "add"]]
    assert not wt_calls
    out = capsys.readouterr().out
    assert "Activated" in out
    ms = _ms(project)
    assert ms["status"] == "in_progress"
    assert ms["assignee"] == "test-claude"


def test_start_from_main_root_falls_back_gracefully_on_worktree_failure(
    project, monkeypatch, capsys
):
    calls = _mock_git(
        monkeypatch, in_repo=True, in_worktree=False,
        worktree_add_succeeds=False,
    )
    monkeypatch.setenv("BEACON_MS_ID", "ms-51")

    commands.cmd_milestone_start()

    ms = _ms(project)
    assert ms["status"] == "in_progress"
    captured = capsys.readouterr()
    assert "could not create worktree" in captured.err or \
           "could not create worktree" in captured.out
    assert "next: cd" not in captured.out


def test_is_in_main_project_root_helper_detects_worktree(monkeypatch):
    def fake_run(args, **kwargs):
        if args[:3] == ["git", "rev-parse", "--git-dir"]:
            return _R(stdout="/repo/.git/worktrees/feat-x\n", returncode=0)
        if args[:3] == ["git", "rev-parse", "--git-common-dir"]:
            return _R(stdout="/repo/.git\n", returncode=0)
        return _R(returncode=1)
    monkeypatch.setattr(commands.subprocess, "run", fake_run)

    assert cmd_milestone._is_in_main_project_root() is False


def test_is_in_main_project_root_helper_detects_main(monkeypatch):
    def fake_run(args, **kwargs):
        if args[:3] == ["git", "rev-parse", "--git-dir"]:
            return _R(stdout="/repo/.git\n", returncode=0)
        if args[:3] == ["git", "rev-parse", "--git-common-dir"]:
            return _R(stdout="/repo/.git\n", returncode=0)
        return _R(returncode=1)
    monkeypatch.setattr(commands.subprocess, "run", fake_run)

    assert cmd_milestone._is_in_main_project_root() is True


def test_is_in_main_project_root_helper_conservative_on_git_missing(monkeypatch):
    def fake_run(args, **kwargs):
        raise FileNotFoundError("no git")
    monkeypatch.setattr(commands.subprocess, "run", fake_run)

    assert cmd_milestone._is_in_main_project_root() is True
