import json
import os
import tempfile
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import review_spine


def test_bundle_carries_only_origin_and_diff():
    b = review_spine.assemble_review_context(
        review_spine.REVIEW_AX,
        origin_id="skills/ax-review/principles.md",
        origin_content="原則1 命名の一貫性 ...",
        diff_text="diff --git a/x b/x\n+foo",
        mode="diff",
        target_ref="PR #99",
    )
    assert b["origin"]["content"] == "原則1 命名の一貫性 ..."
    assert b["artifact"]["content"] == "diff --git a/x b/x\n+foo"
    assert b["artifact"]["kind"] == "diff"
    assert b["review_type"] == "ax"
    assert b["mode"] == "diff"
    assert b["target_ref"] == "PR #99"
    forbidden = {"session", "intent", "narrative", "conversation", "author_notes"}
    assert forbidden.isdisjoint(b.keys())
    assert "計器" in b["independence_contract"]
    assert "文脈" in b["independence_contract"]


def test_philosophy_type_is_supported():
    b = review_spine.assemble_review_context(
        review_spine.REVIEW_PHILOSOPHY,
        origin_id="specDocId",
        origin_content="## 設計方針 ...",
        diff_text="+bar",
        mode="full-surface",
        target_ref="ms-119",
    )
    assert b["review_type"] == "philosophy"
    assert b["mode"] == "full-surface"


def test_attainment_is_rejected_not_a_judge_run():
    with pytest.raises(ValueError):
        review_spine.assemble_review_context(
            review_spine.REVIEW_ATTAINMENT,
            origin_id="x", origin_content="y", diff_text="z",
            mode="diff", target_ref="ms-1",
        )


def test_unknown_review_type_is_rejected():
    with pytest.raises(ValueError):
        review_spine.assemble_review_context(
            "bugs", origin_id="x", origin_content="y", diff_text="z",
            mode="diff", target_ref="ms-1",
        )


def test_invalid_mode_is_rejected():
    with pytest.raises(ValueError):
        review_spine.assemble_review_context(
            review_spine.REVIEW_AX, origin_id="x", origin_content="y",
            diff_text="z", mode="bogus", target_ref="ms-1",
        )


def test_gaps_are_carried_for_missing_origin():
    b = review_spine.assemble_review_context(
        review_spine.REVIEW_PHILOSOPHY,
        origin_id="specDocId", origin_content="",
        diff_text="+bar", mode="diff", target_ref="ms-9",
        gaps=["原典が空です"],
    )
    assert b["gaps"] == ["原典が空です"]


import subprocess

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMMANDS = os.path.join(REPO, "lib", "commands.py")


_STORE_TMP = tempfile.mkdtemp(prefix="review-ctx-store-")
_STORE_PROJECT = os.path.join(_STORE_TMP, ".beacon", "project.json")
os.makedirs(os.path.dirname(_STORE_PROJECT), exist_ok=True)
with open(_STORE_PROJECT, "w", encoding="utf-8") as _f:
    json.dump({"name": "review-context-probe", "milestones": []}, _f)


def _run_review_context(env_extra):
    env = dict(os.environ)
    env.setdefault("BEACON_PROJECT_FILE", _STORE_PROJECT)
    env.update(env_extra)
    return subprocess.run(
        [sys.executable, COMMANDS, "review_context"],
        capture_output=True, text=True, env=env, cwd=REPO,
    )


def test_cli_rejects_pr_and_diff_ref_together():
    p = _run_review_context({"BEACON_REVIEW_TYPE": "ax", "BEACON_PR": "1",
                             "BEACON_DIFF_REF": "a...b"})
    assert p.returncode == 1
    assert "mutually exclusive" in p.stderr
    assert p.stdout.strip() == ""


def test_cli_rejects_origin_doc_with_ax():
    p = _run_review_context({"BEACON_REVIEW_TYPE": "ax", "BEACON_PR": "1",
                             "BEACON_ORIGIN_DOC": "someDoc"})
    assert p.returncode == 1
    assert "--origin-doc" in p.stderr
    assert "skills/ax-review/principles.md" in p.stderr


def test_cli_full_surface_mode_now_supported():
    p = _run_review_context({"BEACON_REVIEW_TYPE": "ax", "BEACON_PR": "1",
                             "BEACON_MODE": "full-surface"})
    assert p.returncode == 0, p.stderr
    import json as _json
    bundle = _json.loads(p.stdout)
    assert bundle["mode"] == "full-surface"
    assert bundle["artifact"]["kind"] == "surface-snapshot"


def test_cli_rejects_unknown_mode_cleanly_not_traceback():
    p = _run_review_context({"BEACON_REVIEW_TYPE": "ax", "BEACON_PR": "1",
                             "BEACON_MODE": "audit"})
    assert p.returncode == 1
    assert "Error:" in p.stderr
    assert "Traceback" not in p.stderr
