import json
import os
import subprocess
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import commands
import review_spine


def test_batch_types_pr_open_is_data_driven():
    got = {d["review"] for d in review_spine.batch_review_types_for_node("pr-open")}
    assert "ax" in got and "maintainability" in got
    assert all(d["judge_run"] for d in review_spine.batch_review_types_for_node("pr-open"))


def test_batch_types_target_close_pairs_philosophy_and_attainment():
    got = review_spine.batch_review_types_for_node("target-close")
    ids = {d["review"]: d["judge_run"] for d in got}
    assert ids["philosophy"] is True
    assert ids["attainment"] is False


def test_batch_types_unknown_node_empty():
    assert review_spine.batch_review_types_for_node("nope") == []


def test_aggregate_dedups_and_scores_consensus():
    reports = [
        {"review_type": "ax", "findings": [
            {"title": "silent no-op on bad flag", "file": "lib/commands.py", "line": 10},
            {"title": "AX-only issue", "file": "a.py", "line": 1},
        ]},
        {"review_type": "maintainability", "findings": [
            {"title": "Silent no-op on bad flag.", "file": "lib/commands.py", "line": 10,
             "severity": "high"},
            {"title": "maint-only issue", "file": "b.py", "line": 2},
        ]},
    ]
    agg = review_spine.aggregate_review_reports(reports)
    top = agg["findings"][0]
    assert top["consensus"] == 2
    assert set(top["raised_by"]) == {"ax", "maintainability"}
    assert top["severity"] == "high"
    assert len(agg["findings"]) == 3
    assert agg["by_type"] == {"ax": 2, "maintainability": 2}
    assert agg["reviews"] == ["ax", "maintainability"]


def test_aggregate_empty():
    agg = review_spine.aggregate_review_reports([])
    assert agg["findings"] == [] and agg["reviews"] == []


@pytest.fixture
def proj(tmp_path, monkeypatch):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps(
        {"name": "t", "milestones": []}))
    monkeypatch.setenv("BEACON_PROJECT_FILE",
                       str(tmp_path / ".beacon" / "project.json"))
    monkeypatch.setenv("BEACON_PR", "42")
    for k in ("BEACON_IMPLEMENTER_MODEL",):
        monkeypatch.delenv(k, raising=False)
    real_run = subprocess.run

    def fake_run(argv, *a, **k):
        if argv[:3] == ["gh", "pr", "diff"]:
            return types.SimpleNamespace(returncode=0, stdout="@@ -1 +1 @@\n-x\n+y\n",
                                         stderr="")
        if argv[:3] == ["gh", "repo", "view"]:
            return types.SimpleNamespace(returncode=0, stdout="o/r\n", stderr="")
        return real_run(argv, *a, **k)
    monkeypatch.setattr(commands.subprocess, "run", fake_run)
    monkeypatch.setattr(commands, "get_store",
                        lambda: types.SimpleNamespace(get_document=lambda _id: None))
    return tmp_path


def test_batch_context_emits_pair_over_shared_diff(proj, monkeypatch, capsys):
    commands.cmd_review_batch_context()
    out = json.loads(capsys.readouterr().out)
    assert out["node"] == "pr-open"
    assert out["target_ref"] == "o/r#42"
    rtypes = {r["review_type"] for r in out["reviews"]}
    assert {"ax", "maintainability"} <= rtypes
    for r in out["reviews"]:
        assert "+y" in r["bundle"]["artifact"]["content"]
        assert r["bundle"]["independence_contract"]
