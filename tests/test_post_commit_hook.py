from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parent.parent / "bin" / "beacon-post-commit-hook.sh"


@pytest.fixture
def beacon_project_dir(tmp_path):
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


def test_heredoc_commit_with_git_push_body_is_commit_not_push(beacon_project_dir):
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


def test_chained_commit_with_push_in_heredoc_body(beacon_project_dir):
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
    cmd = "git push origin ms-43/work"
    result = _run(beacon_project_dir, cmd)
    assert "Push detected" in result.stdout


def test_heredoc_cat_with_push_in_body_does_not_fire(beacon_project_dir):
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
    cmd = (
        "cat <<EOF > /tmp/note.txt\n"
        "We will git push origin main soon.\n"
        "EOF"
    )
    result = _run(beacon_project_dir, cmd)
    assert "Push detected" not in result.stdout, result.stdout


def test_heredoc_dash_marker_also_filtered(beacon_project_dir):
    cmd = (
        "cat <<-'END' > /tmp/x\n"
        "\tgit push origin main is a thing\n"
        "\tgcloud run deploy is also a thing\n"
        "\tEND"
    )
    result = _run(beacon_project_dir, cmd)
    assert "Push detected" not in result.stdout, result.stdout
    assert "Deploy detected" not in result.stdout, result.stdout


def test_silent_when_no_beacon(tmp_path):
    result = _run(tmp_path, "git commit -m foo")
    assert result.returncode == 0
    assert result.stdout.strip() == ""


def test_unrelated_command_no_emit(beacon_project_dir):
    result = _run(beacon_project_dir, "ls -la")
    assert result.returncode == 0
    assert result.stdout.strip() == ""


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
    result = _run(beacon_project_dir, "beacon milestone observe ms-1 --reason x")
    assert "Target close command detected" in result.stdout
    assert "/beacon-review-run" in result.stdout


def test_milestone_doneish_does_not_falsematch(beacon_project_dir):
    result = _run(beacon_project_dir, "beacon milestone doneish ms-1")
    assert "Target close" not in result.stdout
    assert "Target close" not in _run(beacon_project_dir, "beacon milestone observedish ms-1").stdout


def test_milestone_update_is_routine_no_wake(beacon_project_dir):
    result = _run(beacon_project_dir, "beacon milestone update ms-1 --progress 50")
    assert "Target close" not in result.stdout


def test_commit_message_mentioning_milestone_done_is_commit_not_close(beacon_project_dir):
    result = _run(beacon_project_dir, "git commit -m 'fix: after beacon milestone done'")
    assert "Commit detected" in result.stdout
    assert "Target close" not in result.stdout


import pytest

_CREATED = "https://github.com/x/y/pull/9\n"


@pytest.mark.parametrize("response,announced", [
    ({"stdout": _CREATED}, True), (_CREATED, True), (None, True), ({}, True),
    ({"stdout": "HTTP 403: GraphQL is not available"}, False), ({"stdout": "", "stderr": "failed"}, False)])
def test_pr_open_is_announced_only_when_a_pr_was_opened(beacon_project_dir, response, announced):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from beacon_cli.hooks import post_commit
    extra = {} if response is None else {"tool_response": response}
    out = _run(beacon_project_dir, "gh pr create --title x", **extra)
    assert ("PR opened" in out.stdout) is announced
    assert post_commit._pr_was_opened(extra) is announced
