from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "bin" / "beacon-post-commit-hook.sh"
POST_COMMIT_PY = ROOT / "beacon_cli" / "hooks" / "post_commit.py"
CODEX_WRAPPER = ROOT / "scripts" / "codex-post-tool-use-hook.py"
LIB = ROOT / "lib"

sys.path.insert(0, str(LIB))
import review_nodes
import review_spine


def _hook_text() -> str:
    return HOOK.read_text(encoding="utf-8")


def test_manifest_is_nonempty_and_wellformed():
    assert review_nodes.REVIEW_NODES, "review node manifest is empty"
    for n in review_nodes.REVIEW_NODES:
        assert n["id"] and n["grep_pattern"] and n["skill"]
        assert isinstance(n["fires"], list) and n["fires"]


def test_hook_greps_each_manifest_pattern_verbatim():
    text = _hook_text()
    for node_id, pattern in review_nodes.grep_patterns():
        needle = f"grep -qE '{pattern}'"
        assert needle in text, (
            f"review node {node_id!r}: hook is missing the manifest grep pattern.\n"
            f"  expected substring: {needle!r}\n"
            f"  → keep bin/beacon-post-commit-hook.sh and lib/review_nodes.py in sync."
        )


def test_manifest_fires_matches_the_firing_authority():
    pr_open = review_nodes.node_by_id("pr-open")
    registry_pr_open = {tid for tid, d in review_spine.judge_run_review_types().items()
                        if d.get("fires_on") == "pr-open"}
    assert set(pr_open["fires"]) == registry_pr_open, (
        "review_nodes.py pr-open `fires` drifted from the review-type registry "
        f"(manifest={sorted(pr_open['fires'])}, registry={sorted(registry_pr_open)})"
    )
    tclose = review_nodes.node_by_id("target-close")
    completion_reviews = {b["review"] for b in
                          review_spine.review_bindings_for_completion(has_spec=True)}
    assert review_spine.REVIEW_ATTAINMENT in set(tclose["fires"])
    assert set(tclose["fires"]) - {review_spine.REVIEW_ATTAINMENT} <= completion_reviews


def test_python_hook_has_each_manifest_pattern_verbatim():
    text = POST_COMMIT_PY.read_text(encoding="utf-8")
    for node_id, pattern in review_nodes.grep_patterns():
        assert pattern in text, (
            f"review node {node_id!r}: the Codex Python hook is missing the manifest "
            f"grep pattern.\n  expected substring: {pattern!r}\n"
            f"  → keep beacon_cli/hooks/post_commit.py and lib/review_nodes.py in sync."
        )


def test_hook_sets_branch_specific_node_label():
    text = _hook_text()
    for n in review_nodes.REVIEW_NODES:
        if n["skill"] == "/beacon-review-run":
            assert f'NODE="{n["id"]}"' in text, (
                f"hook does not set NODE={n['id']!r} for review node {n['id']!r}"
            )
    assert 'matched:$SKILL${NODE:+:$NODE}' in text, (
        "hook debug label must append the review-node id (${NODE:+:$NODE})"
    )


@pytest.fixture
def beacon_project_dir(tmp_path):
    import json
    beacon = tmp_path / ".beacon"
    beacon.mkdir()
    (beacon / "project.json").write_text(json.dumps(
        {"name": "ReviewNodeDriftTest", "summary": "", "milestones": []}))
    return tmp_path


def _run(cwd: Path, command: str, debug: bool = False):
    import json
    import os
    env = dict(os.environ)
    home = cwd / "_home"
    home.mkdir(exist_ok=True)
    env["HOME"] = str(home)
    if debug:
        env["BEACON_HOOK_DEBUG"] = "1"
    payload = {"tool_input": {"command": command, "cwd": str(cwd)}}
    return subprocess.run(
        ["bash", str(HOOK)],
        input=json.dumps(payload),
        capture_output=True, text=True, cwd=str(cwd), timeout=10, env=env,
    ), home


def test_hook_debug_label_distinguishes_pr_open_from_target_close(beacon_project_dir):
    _, home = _run(beacon_project_dir, "beacon pr create -m ms-1", debug=True)
    log = (home / ".beacon" / "hook-debug.log").read_text(encoding="utf-8")
    assert "matched:/beacon-review-run:pr-open" in log

    _, home2 = _run(beacon_project_dir, "beacon milestone observe ms-1 --reason x",
                    debug=True)
    log2 = (home2 / ".beacon" / "hook-debug.log").read_text(encoding="utf-8")
    assert "matched:/beacon-review-run:target-close" in log2


def _run_codex(cwd: Path, command: str, debug: bool = False):
    import json
    import os
    env = dict(os.environ)
    home = cwd / "_home_codex"
    home.mkdir(exist_ok=True)
    env["HOME"] = str(home)
    if debug:
        env["BEACON_HOOK_DEBUG"] = "1"
    payload = {"hook_event_name": "PostToolUse",
               "tool_input": {"command": command, "cwd": str(cwd)}}
    proc = subprocess.run(
        [sys.executable, str(CODEX_WRAPPER)],
        input=json.dumps(payload),
        capture_output=True, text=True, cwd=str(ROOT), timeout=10, env=env,
    )
    return proc, home


def test_codex_hook_wakes_review_run_for_pr_open(beacon_project_dir):
    proc, home = _run_codex(beacon_project_dir, "gh pr create --fill", debug=True)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    ctx = payload["hookSpecificOutput"]["additionalContext"]
    assert "/beacon-review-run" in ctx
    assert "AX" in ctx and "maintainability" in ctx
    log = (home / ".beacon" / "hook-debug.log").read_text(encoding="utf-8")
    assert "matched:/beacon-review-run:pr-open" in log


def test_codex_hook_wakes_review_run_for_target_close(beacon_project_dir):
    proc, home = _run_codex(beacon_project_dir, "beacon milestone done ms-1 --reason x",
                            debug=True)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    ctx = payload["hookSpecificOutput"]["additionalContext"]
    assert "/beacon-review-run" in ctx
    log = (home / ".beacon" / "hook-debug.log").read_text(encoding="utf-8")
    assert "matched:/beacon-review-run:target-close" in log


def test_codex_hook_still_classifies_commit_over_review_nodes(beacon_project_dir):
    proc, _home = _run_codex(beacon_project_dir, "git commit -m 'x'")
    payload = json.loads(proc.stdout)
    assert "/beacon-log" in payload["hookSpecificOutput"]["additionalContext"]
