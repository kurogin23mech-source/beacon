import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import commands
import commands_shared
import cmd_pr
import review_spine
import _gh_head_stub

HEAD = "1111111111111111111111111111111111111111"
NEXT_HEAD = "2222222222222222222222222222222222222222"


def _ledger(tmp_path, monkeypatch):
    d = tmp_path / "ledger"
    d.mkdir(exist_ok=True)
    monkeypatch.setattr(commands_shared, "_review_done_dir", lambda: (str(d), True))
    return d


def _record_done(tmp_path, monkeypatch, review_type, pr, sha, repo=""):
    d = _ledger(tmp_path, monkeypatch)
    (d / f"pr-{pr}-{review_type}.json").write_text(json.dumps({
        "ref": str(pr), "ref_kind": "pr", "pr": str(pr), "pr_repo": repo,
        "review_type": review_type, "reviewed_sha": sha, "sha_pinned": bool(sha),
        "recorded_by": "seed", "recorded_at": "2026-11-05T00:00:00Z",
        "recorded_in_cwd": str(tmp_path), "shared": True,
    }, ensure_ascii=False), encoding="utf-8")
    return d


def _record_all_done(tmp_path, monkeypatch, pr, sha, repo=""):
    for t in review_spine.required_pr_open_review_types():
        _record_done(tmp_path, monkeypatch, t, pr, sha, repo=repo)


def _project(tmp_path):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps({
        "name": "t", "milestones": [],
    }, ensure_ascii=False), encoding="utf-8")


def _fire(tmp_path, review_type, pr):
    tdir = tmp_path / ".beacon" / "triggers"
    tdir.mkdir(exist_ok=True)
    (tdir / f"{review_type}-review-due-{pr}.json").write_text(json.dumps({
        "name": f"{review_type}-review-due-{pr}", "kind": f"{review_type}-review-due",
        "pr_number": str(pr), "review": review_type,
    }), encoding="utf-8")


@pytest.fixture
def proj(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _project(tmp_path)
    return tmp_path


def test_pending_empty_when_no_triggers(proj):
    assert commands._pr_open_review_nudge_pending_types("482") == []


def test_pending_lists_fired_types(proj):
    _fire(proj, "ax", "482")
    _fire(proj, "maintainability", "482")
    _fire(proj, "ax", "999")
    assert sorted(commands._pr_open_review_nudge_pending_types("482")) == \
        ["ax", "maintainability"]


def test_gate_blocks_when_nothing_was_reviewed(proj, monkeypatch, capsys):
    _gh_head_stub.install(monkeypatch, {"482": HEAD})
    _ledger(proj, monkeypatch)
    with pytest.raises(SystemExit) as e:
        cmd_pr._review_gate_check("482", action="approve")
    assert e.value.code == 2
    err = capsys.readouterr().err
    assert "未実施" in err and "ax" in err


def test_gate_passes_when_all_types_reviewed_at_this_head(proj, monkeypatch):
    _gh_head_stub.install(monkeypatch, {"482": HEAD})
    _record_all_done(proj, monkeypatch, "482", HEAD)
    cmd_pr._review_gate_check("482", action="approve")


def test_gate_blocks_again_after_a_commit_is_pushed(proj, monkeypatch, capsys):
    _gh_head_stub.install(monkeypatch, {"482": HEAD})
    _record_all_done(proj, monkeypatch, "482", HEAD)
    cmd_pr._review_gate_check("482", action="merge")

    _gh_head_stub.install(monkeypatch, {"482": NEXT_HEAD})
    with pytest.raises(SystemExit) as e:
        cmd_pr._review_gate_check("482", action="merge")
    assert e.value.code == 2
    err = capsys.readouterr().err
    assert "未実施" in err
    assert "コミットが" in err and "積まれた" in err, err
    assert HEAD[:12] in err, "どの sha に対する実施だったかを言っていない\n" + err


def test_gate_blocks_when_head_cannot_be_resolved(proj, monkeypatch, capsys):
    _record_all_done(proj, monkeypatch, "482", HEAD)
    with pytest.raises(SystemExit) as e:
        cmd_pr._review_gate_check("482", action="approve")
    assert e.value.code == 2
    err = capsys.readouterr().err
    assert "head を確かめられない" in err, err


def test_gate_returns_for_a_merged_pr(proj, monkeypatch):
    _gh_head_stub.install(monkeypatch, {"482": HEAD}, state="MERGED")
    _ledger(proj, monkeypatch)
    cmd_pr._review_gate_check("482", action="merge")


def test_gate_credits_a_reason_bearing_skip(proj, monkeypatch):
    _gh_head_stub.install(monkeypatch, {"482": HEAD})
    _ledger(proj, monkeypatch)
    skips = proj / ".beacon" / "review-skips.jsonl"
    with open(skips, "w", encoding="utf-8") as f:
        for t in review_spine.required_pr_open_review_types():
            f.write(json.dumps({
                "kind": "review-skip", "review_type": t, "ref_kind": "pr",
                "ref": "482", "repo": "", "reason": "docs のみ",
                "skipped_at_sha": HEAD, "at": "2026-11-05T00:00:00Z",
                "gate": {"signal": "human-session"},
            }, ensure_ascii=False) + "\n")
    cmd_pr._review_gate_check("482", action="approve")


def test_gate_override_proceeds_with_audit(proj, monkeypatch, capsys):
    _gh_head_stub.install(monkeypatch, {"482": HEAD})
    _ledger(proj, monkeypatch)
    monkeypatch.setenv("BEACON_PR_REVIEW_OVERRIDE", "1")
    cmd_pr._review_gate_check("482", action="merge")
    err = capsys.readouterr().err
    assert "override" in err
    for t in review_spine.required_pr_open_review_types():
        assert t in err, f"override の監査行が未実施 {t} を列挙していない:\n{err}"


def test_the_override_branch_reads_the_blocking_set(proj, monkeypatch, capsys):
    _gh_head_stub.install(monkeypatch, {"482": HEAD})
    _ledger(proj, monkeypatch)
    _fire(proj, "ax", "482")
    monkeypatch.setenv("BEACON_PR_REVIEW_OVERRIDE", "1")
    monkeypatch.setattr(cmd_pr, "review_blocking_types",
                        lambda ob: ["ONLY-FROM-THE-SINGLE-SOURCE"])
    cmd_pr._review_gate_check("482", action="merge")
    err = capsys.readouterr().err
    assert "ONLY-FROM-THE-SINGLE-SOURCE" in err, (
        "override 分岐が単一の導出口を通っていない (owed 直読み):\n" + err)


def test_review_done_clears_and_unblocks(proj, monkeypatch, capsys):
    _gh_head_stub.install(monkeypatch, {"482": HEAD})
    _ledger(proj, monkeypatch)
    _fire(proj, "ax", "482")
    _fire(proj, "maintainability", "482")
    monkeypatch.setenv("BEACON_REVIEW_NO_FINDINGS", "1")
    monkeypatch.setenv("BEACON_REVIEW_TYPE", "ax")
    monkeypatch.setenv("BEACON_PR_NUMBER", "482")
    commands.cmd_review_done()
    assert commands._pr_open_review_nudge_pending_types("482") == ["maintainability"]
    with pytest.raises(SystemExit):
        cmd_pr._review_gate_check("482", action="approve")
    monkeypatch.setenv("BEACON_REVIEW_TYPE", "maintainability")
    commands.cmd_review_done()
    assert commands._pr_open_review_nudge_pending_types("482") == []
    cmd_pr._review_gate_check("482", action="approve")
    assert os.path.exists(commands._pr_open_reviewed_marker_path("482"))


def test_review_done_requires_type_and_pr(proj, monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_TYPE", "")
    monkeypatch.setenv("BEACON_PR_NUMBER", "482")
    with pytest.raises(SystemExit):
        commands.cmd_review_done()


def test_clear_pr_open_removes_marker(proj):
    (proj / ".beacon" / "triggers").mkdir(exist_ok=True)
    open(commands._pr_open_reviewed_marker_path("482"), "w").close()
    cmd_pr._clear_pr_open_review_triggers("482")
    assert not os.path.exists(commands._pr_open_reviewed_marker_path("482"))


def test_anchor_skips_in_test_mode(proj, monkeypatch):
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "yes")
    commands._auto_fire_pr_open_review_triggers_for_open_prs()
