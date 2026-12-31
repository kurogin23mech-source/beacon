import io
import json
from contextlib import redirect_stderr, redirect_stdout

import pytest

import commands
import commands_shared as cs

SHA = "a" * 40


class _R:
    returncode = 0
    stderr = ""

    def __init__(self, stdout=""):
        self.stdout = stdout


@pytest.fixture
def world(tmp_path, monkeypatch):
    triggers = tmp_path / "triggers"
    triggers.mkdir()
    (triggers / cs.review_due_filename("ax", "3", "o/r")).write_text(
        json.dumps({"review": "ax", "pr_repo": "o/r"}), encoding="utf-8")
    for mod in (cs, commands):
        monkeypatch.setattr(mod, "_get_triggers_dir", lambda: str(triggers),
                            raising=False)
        monkeypatch.setattr(mod, "_review_skips_log_path",
                            lambda: str(tmp_path / "skips.jsonl"), raising=False)
        monkeypatch.setattr(mod, "resolve_pr_head",
                            lambda pr, repo="": (SHA, "OPEN", ""), raising=False)
    monkeypatch.setattr(cs, "_review_done_dir",
                        lambda: (str(tmp_path / "ledger"), True))
    monkeypatch.setattr(commands, "_resolve_review_pr_repo",
                        lambda explicit, gaps: explicit or "o/r")
    cs.record_review_done_across_worktrees("maintainability", "3", "o/r",
                                           reviewed_sha=SHA)

    calls = []

    def run(argv, *a, **k):
        calls.append(list(argv))
        if "rev-parse" in argv:
            return _R(SHA + "\n")
        return _R("")
    monkeypatch.setattr(commands.subprocess, "run", run)

    monkeypatch.setenv("BEACON_REVIEW_TYPE", "ax")
    monkeypatch.setenv("BEACON_PR_NUMBER", "3")
    monkeypatch.setenv("BEACON_PR_REPO", "o/r")
    monkeypatch.delenv("BEACON_TARGET_ID", raising=False)
    monkeypatch.setenv("BEACON_REASON", "PR の範囲が文書だけなので AX は省く")
    monkeypatch.setenv("BEACON_SESSION_KIND", "human")
    monkeypatch.setattr(cs, "_stdin_is_a_terminal", lambda: True)
    monkeypatch.setattr(cs, "_ai_runtime_marker_present", lambda: False)
    monkeypatch.delenv("BEACON_JSON", raising=False)
    return calls


def _skip():
    out, err = io.StringIO(), io.StringIO()
    code = 0
    try:
        with redirect_stdout(out), redirect_stderr(err):
            commands.cmd_review_skip()
    except SystemExit as e:
        code = e.code or 0
    return code, out.getvalue(), err.getvalue()


def _gate_pushes(calls):
    return [c for c in calls if any("review-gate-ci.py" in str(x) for x in c)]


def test_skip_pushes_the_gate_when_every_type_is_covered(world, monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "1")
    code, out, err = _skip()
    assert code == 0, (out, err)
    pushes = _gate_pushes(world)
    assert pushes, "skip で全種別が充足したのに印を押していない:\n" + out + err
    p = pushes[0]
    assert "success" in p and p[p.index("--sha") + 1] == SHA, p


def test_the_gate_description_names_the_waiver(world, monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "1")
    _skip()
    p = _gate_pushes(world)[0]
    desc = p[p.index("--desc") + 1]
    assert "人間の理由付き免除" in desc and "ax" in desc.split("免除")[1], desc
    assert "実施: maintainability" in desc, desc


def test_without_the_opt_in_the_gate_is_left_alone(world, monkeypatch):
    monkeypatch.delenv("BEACON_REVIEW_GATE_CI", raising=False)
    code, _out, err = _skip()
    assert code == 0
    assert not _gate_pushes(world), world
    assert "使っていません" in err, err


def test_the_gate_setting_is_read_from_the_pr_s_own_repo(world, monkeypatch):
    monkeypatch.delenv("BEACON_REVIEW_GATE_CI", raising=False)
    _skip()
    asked = [c for c in world if "variable" in c]
    assert asked and asked[0][-2:] == ["--repo", "o/r"], world


def test_a_skip_that_leaves_another_type_owed_does_not_push(world, monkeypatch,
                                                            tmp_path):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "1")
    monkeypatch.setattr(cs, "_review_done_dir",
                        lambda: (str(tmp_path / "empty-ledger"), True))
    _skip()
    assert not _gate_pushes(world), world


def test_json_mode_also_pushes_and_stays_parseable(world, monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "1")
    monkeypatch.setenv("BEACON_JSON", "1")
    code, out, err = _skip()
    assert code == 0, (out, err)
    record = json.loads(out)
    assert _gate_pushes(world), world
    assert any("success" in n for n in record.get("gate_ci_notes", [])), record


def test_description_for_an_all_done_pr_does_not_mention_a_waiver():
    desc = commands.review_gate_ci_description(
        {"satisfied": ["ax", "maintainability"], "skipped": []})
    assert "免除" not in desc and "ax" in desc and "maintainability" in desc, desc


def test_an_unguarded_ai_skip_is_refused_before_anything_is_written(
        world, monkeypatch, tmp_path):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "1")
    monkeypatch.delenv("BEACON_SESSION_KIND", raising=False)
    monkeypatch.delenv("BEACON_REVIEW_SKIP_USER_OVERRIDE", raising=False)
    code, _out, err = _skip()
    assert code == 2, err
    assert not _gate_pushes(world), world
    assert "人間と申告していないセッションからは打てません" in err, err
    assert not cs.read_pr_review_skips("3", "o/r"), "拒否したのに免除が記録された"
    assert any((tmp_path / "triggers").iterdir())


def test_a_human_claim_without_corroboration_does_not_push(world, monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "1")
    monkeypatch.setattr(cs, "_stdin_is_a_terminal", lambda: False)
    code, _out, err = _skip()
    assert code == 0, err
    assert not _gate_pushes(world), world
    assert "signal=human-session-unverified" in err, err


def test_an_explicit_user_override_still_pushes(world, monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "1")
    monkeypatch.delenv("BEACON_SESSION_KIND", raising=False)
    monkeypatch.setenv("BEACON_REVIEW_SKIP_USER_OVERRIDE", "1")
    _skip()
    assert _gate_pushes(world), world


def test_a_skip_that_waived_nothing_does_not_push(world, monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "1")
    monkeypatch.setenv("BEACON_REVIEW_TYPE", "maintainability")
    code, out, err = _skip()
    assert code == 3, err
    assert not _gate_pushes(world), world
    assert "免除としては数えません" in out, out
    assert "範囲:" not in out, out
    assert "review status --pr 3" in err, err


def test_re_skipping_after_new_commits_counts_even_before_the_nudge_refires(
        world, monkeypatch, tmp_path):
    code, _out, err = _skip()
    assert code == 0, err
    assert not any((tmp_path / "triggers").iterdir()), "1 回目で促しが消えていない"
    new_head = "b" * 40
    for mod in (cs, commands):
        monkeypatch.setattr(mod, "resolve_pr_head",
                            lambda pr, repo="": (new_head, "OPEN", ""), raising=False)
    code, out, err = _skip()
    assert code == 0, err
    assert "免除としては数えません" not in out, out
    rec = [r for r in cs.read_pr_review_skips("3", "o/r") if r["review_type"] == "ax"]
    assert rec and rec[0]["skipped_at_sha"] == new_head, rec


def test_json_mode_reports_whether_the_gate_was_pushed(world, monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "1")
    monkeypatch.setenv("BEACON_JSON", "1")
    _code, out, _err = _skip()
    assert json.loads(out)["gate_ci_pushed"] is True
    monkeypatch.setattr(cs, "_stdin_is_a_terminal", lambda: False)
    _code, out, _err = _skip()
    rec = json.loads(out)
    assert rec["gate_ci_pushed"] is False, rec
    assert any("裏付けがありません" in n and "端末からの操作ではない" in n
               for n in rec["gate_ci_notes"]), rec


def test_the_manual_push_hint_carries_the_waiver_description(world, monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "1")

    def run(argv, *a, **k):
        world.append(list(argv))
        if "rev-parse" in argv:
            return _R(SHA + "\n")
        r = _R("")
        r.returncode = 1
        r.stderr = "gh: network down"
        return r
    monkeypatch.setattr(commands.subprocess, "run", run)
    _code, _out, err = _skip()
    hint = [ln for ln in err.splitlines() if "手で押す" in ln]
    assert hint and "--desc" in hint[0] and "免除" in hint[0], err


def test_a_confirmed_retry_replaces_an_unverified_waiver(world, monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "1")
    monkeypatch.setattr(cs, "_stdin_is_a_terminal", lambda: False)
    _skip()
    assert not _gate_pushes(world), world
    monkeypatch.setenv("BEACON_REVIEW_SKIP_USER_OVERRIDE", "1")
    code, _out, err = _skip()
    assert code == 0, err
    assert _gate_pushes(world), world
    assert _skip()[0] == 3


def test_a_waiver_without_a_known_head_is_refused_and_leaves_the_nudge(
        world, monkeypatch, tmp_path):
    for mod in (cs, commands):
        monkeypatch.setattr(mod, "resolve_pr_head",
                            lambda pr, repo="": ("", "", "gh の認証が切れています"))
    code, out, err = _skip()
    assert code == 1 and "gh の認証が切れています" in err, (out, err)
    assert not (tmp_path / "skips.jsonl").exists()
    assert any((tmp_path / "triggers").iterdir())


def test_a_signal_nobody_listed_is_refused_and_not_counted(world, monkeypatch, tmp_path):
    ci = {"signal": "ci-session", "session_kind": "ci"}
    monkeypatch.setattr(commands, "_review_skip_gate_record", lambda: ci)
    code, _out, _err = _skip()
    assert code == 2
    (tmp_path / "skips.jsonl").write_text(json.dumps(
        {"ref": "3", "review_type": "ax", "skipped_at_sha": SHA, "gate": ci}) + "\n")
    assert cs.read_pr_review_skips("3", "o/r") == []
