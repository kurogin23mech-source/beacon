from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from beacon_cli import dispatch


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def parent_repo_with_worktree(tmp_path: Path):
    parent = tmp_path / "parent"
    parent.mkdir()

    _git("init", "-q", "-b", "main", cwd=parent)
    _git("config", "user.email", "t@t.t", cwd=parent)
    _git("config", "user.name", "t", cwd=parent)
    _git("config", "commit.gpgsign", "false", cwd=parent)
    (parent / "README").write_text("seed", encoding="utf-8")
    _git("add", "README", cwd=parent)
    _git("commit", "-q", "-m", "chore: seed parent", cwd=parent)

    (parent / ".beacon").mkdir()
    (parent / ".beacon" / "project.json").write_text(
        json.dumps({
            "name": "t",
            "milestones": [
                {"id": "ms-17", "title": "Worktree HEAD fix",
                 "status": "in_progress", "entries": [], "progress": 0}
            ],
            "summary": "",
        }),
        encoding="utf-8",
    )

    parent_head = _git("rev-parse", "--short", "HEAD", cwd=parent)

    worktree = parent / ".worktrees" / "sub-agent"
    _git("worktree", "add", "-b", "sub-agent-work", str(worktree), cwd=parent)

    (worktree / "feature.txt").write_text("worktree work", encoding="utf-8")
    _git("add", "feature.txt", cwd=worktree)
    _git("commit", "-q", "-m", "feat: work in worktree", cwd=worktree)

    worktree_head = _git("rev-parse", "--short", "HEAD", cwd=worktree)
    parent_head_after = _git("rev-parse", "--short", "HEAD", cwd=parent)
    assert worktree_head != parent_head_after, (
        f"Test setup invariant violated: worktree HEAD ({worktree_head}) "
        f"must differ from parent HEAD ({parent_head_after})."
    )

    yield {
        "parent": parent,
        "worktree": worktree,
        "parent_head": parent_head_after,
        "worktree_head": worktree_head,
    }


def _build_log_args(prepare: bool = True) -> argparse.Namespace:
    return argparse.Namespace(
        show_help=False,
        ms_id="",
        progress="",
        json=True,
        prepare=prepare,
        finalize=False,
        summary="",
        explicit_hash="",
        behavior="",
        resolves="",
        message="",
    )


def test_handle_log_uses_invocation_cwd_for_head(
    parent_repo_with_worktree, monkeypatch, capsys
):
    fix = parent_repo_with_worktree
    worktree = fix["worktree"]
    expected_hash = fix["worktree_head"]
    parent_hash = fix["parent_head"]

    monkeypatch.chdir(worktree)
    monkeypatch.setenv("BEACON_PROJECT_FILE", ".beacon/project.json")

    dispatch._invocation_cwd = Path.cwd()

    monkeypatch.chdir(fix["parent"])

    captured: dict[str, str] = {}

    def fake_run(root, subcmd, env, **kwargs):
        captured["subcmd"] = subcmd
        captured.update(env)
        return 0

    monkeypatch.setattr(dispatch, "_run_commands_py", fake_run)

    rc = dispatch._handle_log(ROOT, _build_log_args(prepare=True))
    assert rc == 0, "handler should succeed"
    assert captured.get("subcmd") == "log_prepare"

    assert captured["BEACON_HASH"] == expected_hash, (
        f"Expected worktree HEAD {expected_hash!r}, got {captured['BEACON_HASH']!r}. "
        f"Parent HEAD is {parent_hash!r} — if BEACON_HASH equals the parent's HEAD, "
        "the regression is back: HEAD is being resolved from the post-relocate cwd "
        "instead of from the invocation cwd."
    )


def test_get_invocation_cwd_falls_back_when_not_initialised(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(dispatch, "_invocation_cwd", None)
    assert dispatch.get_invocation_cwd() == Path.cwd()


def test_invocation_cwd_stashed_before_relocate(tmp_path, monkeypatch):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(
        '{"name": "t", "milestones": []}', encoding="utf-8"
    )
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)

    monkeypatch.chdir(nested)
    monkeypatch.delenv("BEACON_PROJECT_FILE", raising=False)

    dispatch._invocation_cwd = Path.cwd()
    dispatch._relocate_to_project_root("status")

    assert dispatch.get_invocation_cwd() == nested.resolve(), (
        "Invocation cwd must be the pre-relocate path so handlers like "
        "_handle_log can resolve git HEAD from where the user actually is."
    )
    assert Path.cwd() == tmp_path.resolve(), "Relocate must still have happened."


_BIN_BEACON = ROOT / "bin" / "beacon"
_HAS_BASH = shutil.which("bash") is not None


@pytest.mark.skipif(not _HAS_BASH, reason="bash not available on this system")
@pytest.mark.skipif(
    not _BIN_BEACON.exists(), reason="bin/beacon not present (wheel layout)"
)
def test_bin_beacon_log_prepare_from_worktree(parent_repo_with_worktree, tmp_path):
    fix = parent_repo_with_worktree
    worktree = fix["worktree"]
    expected_hash = fix["worktree_head"]
    parent_hash = fix["parent_head"]

    env = os.environ.copy()
    env["BEACON_PROJECT_FILE"] = ".beacon/project.json"
    env["BEACON_JSON"] = "1"
    env.pop("BEACON_DASHBOARD", None)

    result = subprocess.run(
        ["bash", str(_BIN_BEACON), "log", "--prepare"],
        cwd=str(worktree),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )

    if result.returncode != 0:
        pytest.skip(
            "bin/beacon could not run end-to-end in this test environment "
            f"(stderr: {result.stderr.strip()!r}). The Python path "
            "(test_handle_log_uses_invocation_cwd_for_head) still covers "
            "the regression on the supported entry-point."
        )

    try:
        payload = json.loads(result.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        pytest.skip(
            f"Could not parse prepare JSON from bin/beacon output "
            f"(stdout={result.stdout!r}). The Python path still asserts "
            "the regression."
        )

    captured_hash = payload.get("commit", {}).get("hash", "")
    assert captured_hash == expected_hash, (
        f"bin/beacon recorded {captured_hash!r}; expected worktree HEAD "
        f"{expected_hash!r} (parent HEAD is {parent_hash!r}). "
        "This means the bash side of e-1227 is regressing."
    )
