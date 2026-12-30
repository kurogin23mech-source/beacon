from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import session


class FakeRunner:
    def __init__(self, exits=None):
        self.calls = []
        self.exits = list(exits) if exits else []

    def __call__(self, args, cwd=None):
        self.calls.append((list(args), cwd))
        if self.exits:
            return self.exits.pop(0)
        return (0, "", "")


@pytest.fixture
def parent_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "parent_repo"
    repo.mkdir()
    (repo / ".beacon").mkdir()
    (repo / ".beacon" / "cloud.json").write_text(
        json.dumps({"project_id": "fake-proj-abc", "api_url": "https://example.com"}),
        encoding="utf-8",
    )
    (repo / ".beacon" / "project.json").write_text(
        json.dumps({"name": "FakeProject", "milestones": []}),
        encoding="utf-8",
    )
    return repo


def test_fork_workspace_runs_git_worktree_add(parent_repo: Path):
    runner = FakeRunner()
    result = session.fork_workspace(
        "ms-99", "Fake target milestone",
        parent_session_id="sv-test-aaa",
        parent_branch="main",
        parent_repo_path=parent_repo,
        short_uuid="abc123",
        runner=runner,
    )
    git_call = runner.calls[0]
    args, cwd = git_call
    assert args[:3] == ["git", "worktree", "add"]
    assert args[-2] == "-b"
    assert args[-1] == "ms-99-fork-abc123"
    assert cwd == str(parent_repo.resolve())
    assert result["branch"] == "ms-99-fork-abc123"
    assert result["worktree_path"].endswith(".worktrees/ms-99-fork-abc123")


def test_fork_workspace_copies_cloud_json(parent_repo: Path):
    runner = FakeRunner()
    result = session.fork_workspace(
        "ms-12", "Another milestone",
        parent_session_id="sv-test-bbb",
        parent_branch="feat/x",
        parent_repo_path=parent_repo,
        short_uuid="deadbe",
        runner=runner,
    )
    child_cloud = Path(result["worktree_path"]) / ".beacon" / "cloud.json"
    assert child_cloud.exists()
    parsed = json.loads(child_cloud.read_text(encoding="utf-8"))
    assert parsed["project_id"] == "fake-proj-abc"


def test_fork_workspace_runs_channel_install_in_child_cwd(parent_repo: Path):
    runner = FakeRunner()
    result = session.fork_workspace(
        "ms-7", "Channel install target",
        parent_session_id="sv-test-ccc",
        parent_branch="main",
        parent_repo_path=parent_repo,
        short_uuid="cafe01",
        runner=runner,
    )
    args, cwd = runner.calls[1]
    assert args == ["beacon", "channel", "install"]
    assert cwd == result["worktree_path"]


def test_fork_workspace_writes_fork_json(parent_repo: Path):
    runner = FakeRunner()
    result = session.fork_workspace(
        "ms-42", "Fork manifest milestone",
        parent_session_id="sv-test-ddd",
        parent_branch="hotfix/y",
        parent_repo_path=parent_repo,
        short_uuid="0f0f0f",
        runner=runner,
    )
    fork_json = Path(result["worktree_path"]) / ".beacon" / "fork.json"
    assert fork_json.exists()
    record = json.loads(fork_json.read_text(encoding="utf-8"))
    assert record["parent_session_id"] == "sv-test-ddd"
    assert record["parent_branch"] == "hotfix/y"
    assert record["parent_repo_path"] == str(parent_repo.resolve())
    assert record["target_ms_id"] == "ms-42"
    assert record["target_ms_title"] == "Fork manifest milestone"
    assert record["child_branch"] == "ms-42-fork-0f0f0f"
    assert "created_at" in record and record["created_at"]
    assert record["channel_install"]["ok"] is True


def test_fork_workspace_channel_install_failure_recorded_but_not_fatal(parent_repo: Path):
    runner = FakeRunner(exits=[
        (0, "", ""),
        (1, "", "no .mcp.json"),
    ])
    result = session.fork_workspace(
        "ms-3", "Channel install failure",
        parent_session_id="sv-test-eee",
        parent_branch="main",
        parent_repo_path=parent_repo,
        short_uuid="aaaaaa",
        runner=runner,
    )
    record = result["fork_record"]
    assert record["channel_install"]["ok"] is False
    assert "no .mcp.json" in record["channel_install"]["stderr"]


def test_fork_workspace_runs_status_refresh_in_child(parent_repo: Path):
    runner = FakeRunner()
    result = session.fork_workspace(
        "ms-7", "Status refresh target",
        parent_session_id="sv-test-ggg",
        parent_branch="main",
        parent_repo_path=parent_repo,
        short_uuid="refrsh",
        runner=runner,
    )
    assert len(runner.calls) >= 3, (
        f"expected at least 3 runner calls, got {len(runner.calls)}: "
        f"{[c[0] for c in runner.calls]}"
    )
    args, cwd = runner.calls[2]
    assert args == ["beacon", "status", "--json"]
    assert cwd == result["worktree_path"]
    assert result["fork_record"]["status_refresh"]["ok"] is True


def test_fork_workspace_status_refresh_failure_recorded_but_not_fatal(parent_repo: Path):
    runner = FakeRunner(exits=[
        (0, "", ""),
        (0, "", ""),
        (1, "", "cloud unreachable"),
    ])
    result = session.fork_workspace(
        "ms-9", "Status refresh failure",
        parent_session_id="sv-test-hhh",
        parent_branch="main",
        parent_repo_path=parent_repo,
        short_uuid="failrf",
        runner=runner,
    )
    record = result["fork_record"]
    assert record["status_refresh"]["ok"] is False
    assert "cloud unreachable" in record["status_refresh"]["stderr"]
    assert (Path(result["worktree_path"]) / ".beacon" / "fork.json").exists()


def test_fork_workspace_git_failure_raises(parent_repo: Path):
    runner = FakeRunner(exits=[
        (128, "", "fatal: already exists"),
    ])
    with pytest.raises(RuntimeError) as excinfo:
        session.fork_workspace(
            "ms-99", "Already-exists target",
            parent_session_id="sv-test-fff",
            parent_branch="main",
            parent_repo_path=parent_repo,
            short_uuid="bbbbbb",
            runner=runner,
        )
    assert "git worktree add failed" in str(excinfo.value)


def test_fork_workspace_handles_missing_cloud_json(tmp_path: Path):
    repo = tmp_path / "minimal_repo"
    repo.mkdir()
    (repo / ".beacon").mkdir()
    runner = FakeRunner()
    result = session.fork_workspace(
        "ms-5", "Local-mode milestone",
        parent_session_id="",
        parent_branch="main",
        parent_repo_path=repo,
        short_uuid="zerozr",
        runner=runner,
    )
    child_cloud = Path(result["worktree_path"]) / ".beacon" / "cloud.json"
    assert not child_cloud.exists()
    assert (Path(result["worktree_path"]) / ".beacon" / "fork.json").exists()


def test_fork_workspace_symlinks_project_json(parent_repo: Path):
    runner = FakeRunner()
    result = session.fork_workspace(
        "ms-7", "Symlink target",
        parent_session_id="sv-x",
        parent_branch="main",
        parent_repo_path=parent_repo,
        short_uuid="symlnk",
        runner=runner,
    )
    child_project = Path(result["worktree_path"]) / ".beacon" / "project.json"
    assert child_project.exists()
    assert child_project.is_symlink()
    assert child_project.resolve() == (parent_repo / ".beacon" / "project.json").resolve()


def test_fork_workspace_rejects_bad_ms_id(parent_repo: Path):
    with pytest.raises(ValueError):
        session.fork_workspace(
            "not-an-ms-id", "Should reject",
            parent_session_id="sv-x",
            parent_branch="main",
            parent_repo_path=parent_repo,
        )


def test_fork_workspace_generates_short_uuid_when_none(parent_repo: Path):
    runner1 = FakeRunner()
    r1 = session.fork_workspace(
        "ms-1", "A",
        parent_session_id="sv-x",
        parent_branch="main",
        parent_repo_path=parent_repo,
        runner=runner1,
    )
    runner2 = FakeRunner()
    r2 = session.fork_workspace(
        "ms-1", "A",
        parent_session_id="sv-x",
        parent_branch="main",
        parent_repo_path=parent_repo,
        runner=runner2,
    )
    uuid1 = r1["branch"].rsplit("-", 1)[-1]
    uuid2 = r2["branch"].rsplit("-", 1)[-1]
    assert len(uuid1) == 6
    assert len(uuid2) == 6
    assert all(c in "0123456789abcdef" for c in uuid1)
    assert uuid1 != uuid2


def _make_worktree_with_fork(parent_root: Path, wt_name: str, record: dict) -> Path:
    wt = parent_root / ".worktrees" / wt_name
    (wt / ".beacon").mkdir(parents=True)
    (wt / ".beacon" / "fork.json").write_text(
        json.dumps(record), encoding="utf-8",
    )
    return wt


def test_list_forks_returns_only_fork_worktrees(parent_repo: Path):
    fork_wt = _make_worktree_with_fork(parent_repo, "ms-1-fork-aaaaaa", {
        "target_ms_id": "ms-1",
        "target_ms_title": "First",
        "child_branch": "ms-1-fork-aaaaaa",
        "parent_session_id": "sv-x",
        "parent_branch": "main",
        "created_at": "2026-06-12T03:00:00Z",
    })
    plain_wt = parent_repo / ".worktrees" / "plain-branch"
    plain_wt.mkdir(parents=True)

    porcelain = (
        f"worktree {parent_repo}\nHEAD abc\nbranch main\n\n"
        f"worktree {fork_wt}\nHEAD def\nbranch ms-1-fork-aaaaaa\n\n"
        f"worktree {plain_wt}\nHEAD ghi\nbranch plain-branch\n\n"
    )
    runner = FakeRunner(exits=[(0, porcelain, "")])
    forks = session.list_forks(parent_repo, runner=runner)
    assert len(forks) == 1
    assert forks[0]["target_ms_id"] == "ms-1"
    assert forks[0]["child_branch"] == "ms-1-fork-aaaaaa"
    assert forks[0]["worktree_path"] == str(fork_wt)


def test_list_forks_empty_when_no_forks(parent_repo: Path):
    porcelain = f"worktree {parent_repo}\nHEAD abc\nbranch main\n\n"
    runner = FakeRunner(exits=[(0, porcelain, "")])
    assert session.list_forks(parent_repo, runner=runner) == []


def test_list_forks_skips_invalid_json(parent_repo: Path):
    wt = parent_repo / ".worktrees" / "ms-9-fork-xxxxxx"
    (wt / ".beacon").mkdir(parents=True)
    (wt / ".beacon" / "fork.json").write_text("not-json", encoding="utf-8")
    porcelain = (
        f"worktree {parent_repo}\nHEAD abc\nbranch main\n\n"
        f"worktree {wt}\nHEAD def\nbranch ms-9-fork-xxxxxx\n\n"
    )
    runner = FakeRunner(exits=[(0, porcelain, "")])
    assert session.list_forks(parent_repo, runner=runner) == []


def test_list_forks_git_failure_returns_empty(parent_repo: Path):
    runner = FakeRunner(exits=[(128, "", "fatal: not a git repository")])
    assert session.list_forks(parent_repo, runner=runner) == []
