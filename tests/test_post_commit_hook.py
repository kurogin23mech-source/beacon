"""Tests for bin/beacon-post-commit-hook.sh (ms-43 e-613).

The hook should:
  - emit /beacon-log prompt when Bash runs `git commit ...`
  - emit /beacon-push prompt when Bash runs `git push ...`
  - emit /beacon-deploy prompt for recognized deploy commands
  - NOT misfire when those patterns appear inside *quoted strings or heredoc
    bodies* of a commit message. e-613: heredoc commit messages like
    `git commit -m "$(cat <<'EOF' ... git push ... EOF )"` were tripping the
    push/deploy detection because the entire substitution body was visible to
    the matcher.

The hook is a fairly thin sed-and-grep wrapper, so the tests just exercise
those pattern checks via subprocess against representative stdin payloads.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parent.parent / "bin" / "beacon-post-commit-hook.sh"


@pytest.fixture
def beacon_project_dir(tmp_path):
    """tmp dir with a minimal .beacon/project.json so the hook proceeds."""
    beacon = tmp_path / ".beacon"
    beacon.mkdir()
    (beacon / "project.json").write_text(json.dumps({
        "name": "PostCommitHookTest",
        "summary": "",
        "milestones": [],
    }))
    return tmp_path


def _run(cwd: Path, command: str, **extra) -> subprocess.CompletedProcess:
    payload = {"tool_input": {"command": command, "cwd": str(cwd)}, **extra}
    return subprocess.run(
        ["bash", str(SCRIPT)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=str(cwd),
        timeout=10,
    )


# ---------------------------------------------------------------------------
# Positive: real commit / push / deploy commands should trigger
# ---------------------------------------------------------------------------

def test_plain_commit_triggers_log(beacon_project_dir):
    result = _run(beacon_project_dir, "git commit -m 'fix: bug'")
    assert result.returncode == 0
    assert "Commit detected" in result.stdout
    assert "/beacon-log" in result.stdout


def test_plain_push_triggers_push(beacon_project_dir):
    result = _run(beacon_project_dir, "git push origin main")
    assert result.returncode == 0
    assert "Push detected" in result.stdout
    assert "/beacon-push" in result.stdout


def test_gcloud_deploy_triggers_deploy(beacon_project_dir):
    result = _run(beacon_project_dir, "gcloud run deploy myapi --image foo")
    assert "Deploy detected" in result.stdout
    assert "/beacon-deploy" in result.stdout


# ---------------------------------------------------------------------------
# Negative (e-613): patterns inside heredoc / quoted commit body must not fire
# ---------------------------------------------------------------------------

def test_heredoc_commit_with_git_push_body_is_commit_not_push(beacon_project_dir):
    """Commit message body mentioning 'git push' must trigger COMMIT, not PUSH."""
    cmd = (
        "git commit -m \"$(cat <<'EOF'\n"
        "fix: pipeline\n\n"
        "Previously we ran `git push origin main` here but moved to CI.\n"
        "EOF\n"
        ")\""
    )
    result = _run(beacon_project_dir, cmd)
    assert result.returncode == 0
    assert "Commit detected" in result.stdout
    assert "Push detected" not in result.stdout
    assert "Deploy detected" not in result.stdout


def test_heredoc_commit_with_gcloud_deploy_body_is_commit_not_deploy(beacon_project_dir):
    cmd = (
        "git commit -m \"$(cat <<'EOF'\n"
        "docs(deploy): document the rollout flow\n\n"
        "Run `gcloud run deploy beacon-api-prod ...` to ship.\n"
        "EOF\n"
        ")\""
    )
    result = _run(beacon_project_dir, cmd)
    assert "Commit detected" in result.stdout
    assert "Deploy detected" not in result.stdout
    assert "Push detected" not in result.stdout


def test_quoted_commit_message_with_push_word_is_commit(beacon_project_dir):
    cmd = "git commit -m \"refactor: stop running git push from this script\""
    result = _run(beacon_project_dir, cmd)
    assert "Commit detected" in result.stdout
    assert "Push detected" not in result.stdout


def test_single_quoted_commit_message_with_deploy_word_is_commit(beacon_project_dir):
    cmd = "git commit -m 'docs: mention gcloud run deploy in README'"
    result = _run(beacon_project_dir, cmd)
    assert "Commit detected" in result.stdout
    assert "Deploy detected" not in result.stdout


def test_heredoc_body_with_inner_double_quote_is_commit_not_push(beacon_project_dir):
    """The 'real' e-613 case: heredoc body contains an inner double quote so the
    simple `s/"[^"]*"//g` strip leaves an unquoted 'git push' fragment behind.
    """
    cmd = (
        "git commit -m \"$(cat <<'EOF'\n"
        "fix: rename a flag\n\n"
        "Previously the docs said \"run beacon X\". "
        "We then forgot to run git push origin main and shipped a stale README.\n"
        "EOF\n"
        ")\""
    )
    result = _run(beacon_project_dir, cmd)
    assert "Commit detected" in result.stdout, result.stdout
    assert "Push detected" not in result.stdout, result.stdout


def test_heredoc_body_with_inner_double_quote_no_deploy(beacon_project_dir):
    cmd = (
        "git commit -m \"$(cat <<'EOF'\n"
        "docs: clarify deploy notes\n\n"
        "Mentions \"gcloud run deploy\" as the canonical command.\n"
        "EOF\n"
        ")\""
    )
    result = _run(beacon_project_dir, cmd)
    assert "Commit detected" in result.stdout, result.stdout
    assert "Deploy detected" not in result.stdout, result.stdout


def test_heredoc_body_with_odd_inner_quotes_no_push(beacon_project_dir):
    """Hard e-613 case: body has an ODD count of inner double quotes, so the
    naive `s/"[^"]*"//g` leaves an unpaired half — and a subsequent
    `git push` line outside any remaining quote pair could fool the matcher.

    The body below contains exactly 3 unescaped double-quotes before the trail.
    """
    cmd = (
        "git commit -m \"$(cat <<'EOF'\n"
        "fix: rename a flag from \"foo\" to \"bar\n\n"
        "Then we ran git push origin main and noticed regression.\n"
        "EOF\n"
        ")\""
    )
    result = _run(beacon_project_dir, cmd)
    assert "Commit detected" in result.stdout, result.stdout
    assert "Push detected" not in result.stdout, result.stdout


def test_heredoc_body_with_odd_inner_quotes_no_deploy(beacon_project_dir):
    cmd = (
        "git commit -m \"$(cat <<'EOF'\n"
        "docs(deploy): correct the \"--cache\" flag and other typos\n\n"
        "We should use gcloud run deploy beacon-api-prod (NOT staging).\n"
        "EOF\n"
        ")\""
    )
    result = _run(beacon_project_dir, cmd)
    assert "Commit detected" in result.stdout, result.stdout
    assert "Deploy detected" not in result.stdout, result.stdout


# Real-world e-613 cases: the BARE bash command runs a chain like
# `cd X && git add . && git commit -m "$(cat <<'EOF' ... git push ... EOF )"`.
# The first branch checked is `git commit ` so this still wins, but a body that
# CONTAINS `git push` (with the cmd ALSO not strictly starting with
# `git commit`) can leak through. Make sure the precedence is robust.

def test_chained_commit_with_push_in_heredoc_body(beacon_project_dir):
    """A real failure mode: the parent command chains other operations before
    the commit, then the heredoc body mentions 'git push'. The commit pattern
    must still win over the push pattern."""
    cmd = (
        "cd /repo && git add . && git commit -m \"$(cat <<'EOF'\n"
        "fix: cleanup\n\n"
        "Body mentions git push origin main as a side-note.\n"
        "EOF\n"
        ")\""
    )
    result = _run(beacon_project_dir, cmd)
    assert "Commit detected" in result.stdout, result.stdout
    assert "Push detected" not in result.stdout, result.stdout


def test_chained_commit_with_deploy_in_heredoc_body(beacon_project_dir):
    cmd = (
        "git add -A && git commit -m \"$(cat <<'EOF'\n"
        "chore: tidy up\n\n"
        "Notes: gcloud run deploy beacon-api-prod was rolled back yesterday.\n"
        "EOF\n"
        ")\""
    )
    result = _run(beacon_project_dir, cmd)
    assert "Commit detected" in result.stdout, result.stdout
    assert "Deploy detected" not in result.stdout, result.stdout


def test_actual_push_still_detected(beacon_project_dir):
    """Make sure we don't over-suppress: a legitimate plain push still fires."""
    cmd = "git push origin ms-43/work"
    result = _run(beacon_project_dir, cmd)
    assert "Push detected" in result.stdout


# ---------------------------------------------------------------------------
# The REAL e-613 case: a plain heredoc Bash command (NOT a git commit) whose
# body happens to contain `git push` / deploy strings. Without filtering the
# heredoc body, the hook misfires.
# ---------------------------------------------------------------------------

def test_heredoc_cat_with_push_in_body_does_not_fire(beacon_project_dir):
    """A `cat <<EOF > file ... EOF` writing a doc that mentions `git push`
    must NOT trigger /beacon-push."""
    cmd = (
        "cat <<'EOF' > docs/release.md\n"
        "Release procedure:\n"
        "1. Run git push origin main\n"
        "2. Wait for CI.\n"
        "EOF"
    )
    result = _run(beacon_project_dir, cmd)
    assert "Push detected" not in result.stdout, result.stdout
    assert "Commit detected" not in result.stdout, result.stdout


def test_heredoc_cat_with_deploy_in_body_does_not_fire(beacon_project_dir):
    cmd = (
        "cat <<'EOF' > docs/deploy.md\n"
        "How to deploy:\n"
        "  gcloud run deploy beacon-api-prod --region us-central1\n"
        "EOF"
    )
    result = _run(beacon_project_dir, cmd)
    assert "Deploy detected" not in result.stdout, result.stdout


def test_heredoc_unquoted_marker_also_filtered(beacon_project_dir):
    """Some heredocs use unquoted markers: `<<EOF ... EOF`. Must still filter."""
    cmd = (
        "cat <<EOF > /tmp/note.txt\n"
        "We will git push origin main soon.\n"
        "EOF"
    )
    result = _run(beacon_project_dir, cmd)
    assert "Push detected" not in result.stdout, result.stdout


def test_heredoc_dash_marker_also_filtered(beacon_project_dir):
    """Indented heredocs use <<- to allow tabs."""
    cmd = (
        "cat <<-'END' > /tmp/x\n"
        "\tgit push origin main is a thing\n"
        "\tgcloud run deploy is also a thing\n"
        "\tEND"
    )
    result = _run(beacon_project_dir, cmd)
    assert "Push detected" not in result.stdout, result.stdout
    assert "Deploy detected" not in result.stdout, result.stdout


# ---------------------------------------------------------------------------
# Misc
# ---------------------------------------------------------------------------

def test_silent_when_no_beacon(tmp_path):
    """No .beacon/project.json → silent exit."""
    result = _run(tmp_path, "git commit -m foo")
    assert result.returncode == 0
    assert result.stdout.strip() == ""


def test_unrelated_command_no_emit(beacon_project_dir):
    result = _run(beacon_project_dir, "ls -la")
    assert result.returncode == 0
    assert result.stdout.strip() == ""


# ---------------------------------------------------------------------------
# ms-119 review wake branches (e-4060 PR-open / e-4077 target-close).
# ---------------------------------------------------------------------------

def test_pr_add_triggers_review(beacon_project_dir):
    result = _run(beacon_project_dir, "beacon pr add https://github.com/x/y/pull/9 -m ms-1")
    assert "PR opened" in result.stdout
    assert "/beacon-review-run" in result.stdout


def test_gh_pr_create_triggers_review(beacon_project_dir):
    result = _run(beacon_project_dir, "gh pr create --title x")
    assert "PR opened" in result.stdout


def test_milestone_done_triggers_review(beacon_project_dir):
    result = _run(beacon_project_dir, "beacon milestone done ms-1 --reason x")
    assert "Target close command detected" in result.stdout
    assert "/beacon-review-run" in result.stdout


def test_milestone_close_and_operation_close_trigger_review(beacon_project_dir):
    assert "Target close" in _run(beacon_project_dir, "beacon milestone close ms-2").stdout
    assert "Target close" in _run(beacon_project_dir, "beacon operation close op-3").stdout


def test_milestone_observe_triggers_review(beacon_project_dir):
    # ms-119: observing is a completion claim (運用改善フェーズ = 基本目的達成が
    # 前提), so the wake branch must fire the review-run 節目 like done/close.
    result = _run(beacon_project_dir, "beacon milestone observe ms-1 --reason x")
    assert "Target close command detected" in result.stdout
    assert "/beacon-review-run" in result.stdout


def test_milestone_doneish_does_not_falsematch(beacon_project_dir):
    # word-anchored: `done`/`close`/`observe` must be a whole token, not a prefix.
    result = _run(beacon_project_dir, "beacon milestone doneish ms-1")
    assert "Target close" not in result.stdout
    assert "Target close" not in _run(beacon_project_dir, "beacon milestone observedish ms-1").stdout


def test_milestone_update_is_routine_no_wake(beacon_project_dir):
    result = _run(beacon_project_dir, "beacon milestone update ms-1 --progress 50")
    assert "Target close" not in result.stdout


def test_commit_message_mentioning_milestone_done_is_commit_not_close(beacon_project_dir):
    # CMD_BARE strips quoted strings, so a commit whose message mentions the
    # phrase must read as a commit, not a target-close (false-positive guard).
    result = _run(beacon_project_dir, "git commit -m 'fix: after beacon milestone done'")
    assert "Commit detected" in result.stdout
    assert "Target close" not in result.stdout


import pytest  # noqa: E402

_CREATED = "https://github.com/x/y/pull/9\n"


@pytest.mark.parametrize("response,announced", [
    ({"stdout": _CREATED}, True), (_CREATED, True), (None, True), ({}, True),
    ({"stdout": "HTTP 403: GraphQL is not available"}, False), ({"stdout": "", "stderr": "failed"}, False)])
def test_pr_open_is_announced_only_when_a_pr_was_opened(beacon_project_dir, response, announced):
    """gh pr create の失敗や --help で「PR opened」と言わない (e-7612)。bash と Python で同じ。"""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from beacon_cli.hooks import post_commit
    extra = {} if response is None else {"tool_response": response}
    out = _run(beacon_project_dir, "gh pr create --title x", **extra)
    assert ("PR opened" in out.stdout) is announced
    assert post_commit._pr_was_opened(extra) is announced
