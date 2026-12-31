from __future__ import annotations

import ast
import inspect
import io
import json
import os
import sys
from contextlib import redirect_stdout, redirect_stderr

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import cmd_pr
import commands_shared as cs
import _gh_head_stub
import core


@pytest.mark.parametrize("url,expected", [
    ("https://github.com/kurogin23mech-source/beacon/pull/797",
     "kurogin23mech-source/beacon"),
    ("https://github.com/o/r/pull/3/files", "o/r"),
    ("https://github.enterprise.co/team/app/pull/12?w=1", "team/app"),
    ("", ""),
    ("772", ""),
    ("--intent-stdin", ""),
    ("どの PR か分からない説明文", ""),
    ("github.com/beacon/pull/3", ""),
    ("/o/r/pull/3", ""),
])
def test_repo_is_extracted_only_when_it_is_actually_there(url, expected):
    assert core.extract_pr_repo_from_url(url) == expected, url


def test_repo_slug_shape_is_checked_in_one_place():
    assert core.is_repo_slug("owner/repo")
    assert core.is_repo_slug("kurogin23mech-source/beacon")
    assert not core.is_repo_slug("owner")
    assert not core.is_repo_slug("a/b/c")
    assert not core.is_repo_slug("")
    assert not core.is_repo_slug("https://github.com/o/r")


def test_recorded_repo_prefers_the_structured_field():
    entry = {"type": "pr", "meta": {
        "pr_repo": "real/repo",
        "url": "--intent-stdin"}}
    assert core.recorded_pr_repo(entry) == "real/repo"

    entry2 = {"type": "pr", "meta": {
        "pr_repo": "real/repo",
        "url": "https://github.com/other/repo/pull/3"}}
    assert core.recorded_pr_repo(entry2) == "real/repo", (
        "構造化フィールドが在るのに url を優先した")


def test_recorded_repo_falls_back_to_the_url_for_old_records():
    entry = {"type": "pr", "meta": {
        "url": "https://github.com/o/r/pull/3", "pr_number": 3}}
    assert core.recorded_pr_repo(entry) == "o/r"


def test_recorded_repo_is_empty_when_nothing_says_which_repo():
    assert core.recorded_pr_repo({"type": "pr", "meta": {"pr_number": 3}}) == ""
    assert core.recorded_pr_repo({}) == ""


def test_pr_add_writes_the_repo_as_a_structured_field():
    data = {"milestones": [{"id": "ms-1", "status": "in_progress", "entries": []}]}
    eid = core.pr_add(data, ms_id="ms-1",
                      url="https://github.com/o/r/pull/3", title="t")
    entry = next(e for e in data["milestones"][0]["entries"] if e["id"] == eid)
    assert entry["meta"]["pr_repo"] == "o/r", entry["meta"]
    assert entry["meta"]["pr_number"] == 3


def _entry(eid, url, pr_number=None, repo=None, status="in_review"):
    meta = {"url": url, "pr_number": pr_number}
    if repo is not None:
        meta["pr_repo"] = repo
    return {"id": eid, "type": "pr", "status": status, "meta": meta}


def _data(*entries):
    return {"milestones": [{"id": "ms-1", "status": "in_progress",
                            "entries": list(entries)}]}


def test_identity_rows_classify_the_repository_match():
    data = _data(
        _entry("e-1", "https://github.com/o/r/pull/3", 3, repo="o/r"),
        _entry("e-2", "https://github.com/other/app/pull/3", 3, repo="other/app"),
        _entry("e-3", "--intent-stdin", 3),
    )
    rows = {r["eid"]: r["repo_match"]
            for r in cmd_pr._entries_for_pr_identity(data, "3", "o/r")}
    assert rows == {"e-1": cmd_pr.REPO_SAME,
                    "e-2": cmd_pr.REPO_DIFFERENT,
                    "e-3": cmd_pr.REPO_UNKNOWN}, rows


def test_a_new_prs_unknown_repo_makes_every_match_undeterminable():
    data = _data(_entry("e-1", "https://github.com/o/r/pull/3", 3, repo="o/r"))
    rows = cmd_pr._entries_for_pr_identity(data, "3", "")
    assert [r["repo_match"] for r in rows] == [cmd_pr.REPO_UNKNOWN], rows


def _run_pr_add(monkeypatch, data, url, *, ms_id="ms-1"):
    saved = {}
    monkeypatch.setattr(cmd_pr, "load_project", lambda: data)
    monkeypatch.setattr(cmd_pr, "save_project",
                        lambda d: saved.setdefault("data", d))
    monkeypatch.setattr(cmd_pr, "_fetch_gh_pr_info",
                        lambda u: {"title": "t", "body": "b", "commits": []})
    monkeypatch.setattr(cmd_pr, "_check_ms_status_for_write",
                        lambda ms, what: True)
    monkeypatch.setattr(cmd_pr, "_derive_pr_intent_decision",
                        lambda *a, **k: None)
    monkeypatch.setattr(cmd_pr, "_fire_pr_open_review_triggers",
                        lambda *a, **k: None)
    monkeypatch.setattr(cmd_pr, "_resolve_session_id", lambda: "sv-test")
    monkeypatch.setenv("BEACON_URL", url)
    monkeypatch.setenv("BEACON_MS_ID", ms_id)
    monkeypatch.setenv("BEACON_INTENT", "i")
    monkeypatch.setenv("BEACON_AUTHOR", "a")
    monkeypatch.setenv("BEACON_JSON", "1")
    err = io.StringIO()
    out = io.StringIO()
    code = None
    try:
        with redirect_stdout(out), redirect_stderr(err):
            cmd_pr.cmd_pr_add()
    except SystemExit as e:
        code = e.code
    return code, err.getvalue(), saved.get("data")


def test_a_different_repositorys_same_number_can_be_recorded(monkeypatch):
    data = _data(_entry("e-1", "https://github.com/o/r/pull/3", 3, repo="o/r",
                        status="in_review"))
    code, err, saved = _run_pr_add(
        monkeypatch, data, "https://github.com/other/app/pull/3")
    assert code is None, f"別リポジトリの同番号を止めた (exit={code}): {err}"
    assert saved is not None, "保存されていない"
    added = [e for e in saved["milestones"][0]["entries"]
             if e.get("meta", {}).get("pr_repo") == "other/app"]
    assert len(added) == 1, "別リポジトリの記録が足されていない"


def test_the_same_repositorys_same_number_is_still_refused(monkeypatch):
    data = _data(_entry("e-1", "https://github.com/o/r/pull/3", 3, repo="o/r",
                        status="in_review"))
    code, err, saved = _run_pr_add(
        monkeypatch, data, "https://github.com/o/r/pull/3")
    assert code == 2, f"同じリポジトリの二重登録を通した (exit={code})"
    assert saved is None, "拒否したのに保存している (保存前に止まっていない)"
    assert "o/r" in err, "どのリポジトリの話か言っていない:\n" + err


def test_an_undeterminable_repository_is_refused_for_a_different_reason(
        monkeypatch):
    data = _data(_entry("e-9", "--intent-stdin", 3, status="in_review"))
    code, err, saved = _run_pr_add(
        monkeypatch, data, "https://github.com/o/r/pull/3")
    assert code == 2, f"判定できないまま通した (exit={code})"
    assert saved is None
    assert "判定できません" in err, "判定できないことを言っていない:\n" + err
    assert "記録は既に" not in err, (
        "確定していない二重登録を断定した (名乗りと実態のズレ):\n" + err)


def test_a_cancelled_record_still_does_not_block(monkeypatch):
    data = _data(_entry("e-1", "https://github.com/o/r/pull/3", 3, repo="o/r",
                        status="cancelled"))
    code, err, _saved = _run_pr_add(
        monkeypatch, data, "https://github.com/o/r/pull/3")
    assert code is None, f"取消済みの記録で止めた (exit={code}): {err}"


def _dups(actions):
    return [a for a in actions if a["action"] == "duplicate"]


def test_sync_does_not_report_different_repositories_as_duplicates():
    data = _data(
        _entry("e-1", "https://github.com/o/r/pull/3", 3, repo="o/r"),
        _entry("e-2", "https://github.com/other/app/pull/3", 3,
               repo="other/app"),
    )
    actions = core.plan_pr_sync(
        data, [{"number": 3, "state": "OPEN",
                "url": "https://github.com/o/r/pull/3"}], fetched_floor=1)
    assert _dups(actions) == [], (
        "別リポジトリの同番号を重複として報告した: " + repr(_dups(actions)))
    assert not [a for a in actions if a["action"] == "blocked_by_duplicate"], (
        "別リポジトリの同番号で自動遷移を止めた")


def test_sync_still_reports_the_same_repositorys_duplicates():
    data = _data(
        _entry("e-1", "https://github.com/o/r/pull/3", 3, repo="o/r"),
        _entry("e-2", "https://github.com/o/r/pull/3", 3, repo="o/r"),
    )
    actions = core.plan_pr_sync(
        data, [{"number": 3, "state": "MERGED",
                "url": "https://github.com/o/r/pull/3"}], fetched_floor=1)
    dups = _dups(actions)
    assert len(dups) == 1, repr(actions)
    assert sorted(dups[0]["duplicate_entry_ids"]) == ["e-1", "e-2"]
    assert "o/r" in dups[0]["reason"], dups[0]["reason"]
    assert [a for a in actions if a["action"] == "blocked_by_duplicate"], (
        "確実な重複で自動遷移を止めていない")


def test_sync_says_undeterminable_instead_of_guessing():
    data = _data(
        _entry("e-1", "https://github.com/o/r/pull/3", 3, repo="o/r"),
        _entry("e-9", "--intent-stdin", 3),
    )
    actions = core.plan_pr_sync(
        data, [{"number": 3, "state": "MERGED",
                "url": "https://github.com/o/r/pull/3"}], fetched_floor=1)
    dups = _dups(actions)
    assert len(dups) == 1, repr(actions)
    assert "判定できない" in dups[0]["reason"], dups[0]["reason"]
    assert sorted(dups[0]["duplicate_entry_ids"]) == ["e-1", "e-9"]


def test_a_lone_undeterminable_record_is_not_called_a_duplicate():
    data = _data(_entry("e-9", "--intent-stdin", 3))
    actions = core.plan_pr_sync(
        data, [{"number": 3, "state": "OPEN",
                "url": "https://github.com/o/r/pull/3"}], fetched_floor=1)
    assert _dups(actions) == [], repr(actions)


def test_the_diff_collection_names_the_repository(monkeypatch):
    import commands
    monkeypatch.setattr(commands, "resolve_pr_head",
                        lambda pr, repo="": ("a" * 40, "OPEN", ""))
    gaps: list = []
    argv, target_ref, repo, head = commands._pr_diff_collection("3", "o/r", gaps)
    assert argv == ["gh", "pr", "diff", "3", "--repo", "o/r"], argv
    assert target_ref == "o/r#3", (
        "bundle の対象表記にリポジトリが入っていない —— judge も利用者も"
        "どのリポジトリの 3 番か知る術が無い")
    assert repo == "o/r"
    assert head == "a" * 40
    assert gaps == []


def test_an_unresolvable_repository_is_disclosed_not_guessed(monkeypatch):
    import commands

    class _Fail:
        returncode = 1
        stdout = stderr = ""
    monkeypatch.setattr(commands.subprocess, "run",
                        lambda *a, **k: _Fail())
    monkeypatch.setattr(commands, "resolve_pr_head",
                        lambda pr, repo="": ("a" * 40, "OPEN", ""))
    gaps: list = []
    argv, target_ref, repo, _head = commands._pr_diff_collection("3", "", gaps)
    assert repo == "", "解決できていないのにリポジトリ名を名乗った"
    assert "--repo" not in argv, argv
    assert "リポジトリ不明" in target_ref, target_ref
    assert any("e-6971" in g for g in gaps), gaps


def test_every_pr_diff_collection_goes_through_the_one_path():
    import commands
    tree = ast.parse(inspect.getsource(commands))

    def _calls_in(fn_name):
        fn = next((n for n in ast.walk(tree)
                   if isinstance(n, ast.FunctionDef) and n.name == fn_name), None)
        assert fn is not None, f"{fn_name} が見つからない"
        out = set()
        for node in ast.walk(fn):
            if isinstance(node, ast.Call):
                out.add(getattr(node.func, "id", None)
                        or getattr(node.func, "attr", ""))
        return out

    for fn_name in ("cmd_review_context", "cmd_review_batch_context",
                    "_emit_attainment_context"):
        calls = _calls_in(fn_name)
        assert "_pr_diff_collection" in calls, (
            f"{fn_name} が共通経路を通っていない — リポジトリ指定なしの "
            f"`gh pr diff` に戻っている可能性がある。実際の呼び出し: "
            f"{sorted(calls)}")

    src = inspect.getsource(commands)
    handwritten = [ln for ln in src.splitlines()
                   if '"gh", "pr", "diff"' in ln]
    assert len(handwritten) == 1, (
        "gh pr diff の組み立てが 1 箇所に収まっていない:\n"
        + "\n".join(handwritten))


def test_an_empty_pr_diff_is_an_error_not_a_plausible_bundle(monkeypatch):
    import commands

    class _Empty:
        returncode = 0
        stdout = "   \n"
        stderr = ""
    monkeypatch.setattr(commands.subprocess, "run", lambda *a, **k: _Empty())
    with pytest.raises(SystemExit) as ei:
        with redirect_stderr(io.StringIO()):
            commands._collect_change_diff(["gh"], "o/r#3", [],
                                          empty_is_error=True)
    assert ei.value.code == 1


def test_an_empty_diff_ref_is_still_only_a_gap(monkeypatch):
    import commands

    class _Empty:
        returncode = 0
        stdout = ""
        stderr = ""
    monkeypatch.setattr(commands.subprocess, "run", lambda *a, **k: _Empty())
    gaps: list = []
    assert commands._collect_change_diff(["git"], "a...b", gaps) == ""
    assert gaps and "差分が空" in gaps[0]


def test_the_review_ledger_records_which_repository(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cs, "_review_done_dir",
                        lambda: (str(tmp_path / "ledger"), True))
    assert cs.record_review_done_across_worktrees(
        "ax", "797", "o/r") == cs.RECORDED_SHARED
    recs = cs.review_done_provenance("797")
    assert len(recs) == 1, recs
    assert recs[0]["pr_repo"] == "o/r", recs[0]


def test_a_different_repositorys_review_does_not_lift_this_gate(
        tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    triggers = tmp_path / "triggers"
    triggers.mkdir()
    (triggers / "ax-review-due-3.json").write_text(
        json.dumps({"review": "ax"}), encoding="utf-8")
    monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(triggers))
    monkeypatch.setattr(cs, "_review_done_dir",
                        lambda: (str(tmp_path / "ledger"), True))
    cs.record_review_done_across_worktrees("ax", "3", "other/app")

    with redirect_stderr(io.StringIO()):
        pending_other = cs._pr_open_review_nudge_pending_types("3", "o/r")
        pending_same = cs._pr_open_review_nudge_pending_types("3", "other/app")
    assert pending_other == ["ax"], (
        "別リポジトリの実施記録で関門が外れた: " + repr(pending_other))
    assert pending_same == [], (
        "同じリポジトリの実施記録で関門が外れない: " + repr(pending_same))


def test_a_legacy_record_without_a_repository_still_lifts_the_gate(
        tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    triggers = tmp_path / "triggers"
    triggers.mkdir()
    (triggers / "ax-review-due-3.json").write_text(
        json.dumps({"review": "ax"}), encoding="utf-8")
    monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(triggers))
    ledger = tmp_path / "ledger"
    monkeypatch.setattr(cs, "_review_done_dir", lambda: (str(ledger), True))
    ledger.mkdir()
    (ledger / "pr-3-ax.json").write_text(
        json.dumps({"pr": "3", "review_type": "ax",
                    "recorded_by": "someone"}), encoding="utf-8")
    with redirect_stderr(io.StringIO()):
        assert cs._pr_open_review_nudge_pending_types("3", "o/r") == []


def test_the_subtraction_disclosure_names_the_repository(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    triggers = tmp_path / "triggers"
    triggers.mkdir()
    (triggers / "ax-review-due-3.json").write_text(
        json.dumps({"review": "ax"}), encoding="utf-8")
    monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(triggers))
    monkeypatch.setattr(cs, "_review_done_dir",
                        lambda: (str(tmp_path / "ledger"), True))
    cs.record_review_done_across_worktrees("ax", "3", "o/r")
    err = io.StringIO()
    with redirect_stderr(err):
        cs._pr_open_review_nudge_pending_types("3", "o/r")
    assert "o/r" in err.getvalue(), (
        "どのリポジトリの差分に対する実施で関門を外したか言っていない:\n"
        + err.getvalue())


def test_the_gate_check_is_given_the_records_own_repository():
    tree = ast.parse(inspect.getsource(cmd_pr))
    calls = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call)
             and (getattr(n.func, "id", None)
                  or getattr(n.func, "attr", "")) == "_review_gate_check"]
    assert len(calls) == 2, f"関門の呼び出しが 2 箇所でない: {len(calls)}"
    for call in calls:
        kw = {k.arg for k in call.keywords}
        assert "pr_repo" in kw, (
            "関門にリポジトリを渡していない呼び出しがある (配線はあるが効かない): "
            f"keywords={sorted(kw)}")


def test_repo_without_pr_is_refused_not_silently_ignored(monkeypatch):
    import commands
    monkeypatch.setenv("BEACON_REVIEW_TYPE", "ax")
    monkeypatch.setenv("BEACON_PR_REPO", "o/r")
    monkeypatch.delenv("BEACON_PR", raising=False)
    monkeypatch.setenv("BEACON_DIFF_REF", "origin/main...HEAD")
    monkeypatch.delenv("BEACON_TARGET_ID", raising=False)
    monkeypatch.delenv("BEACON_ORIGIN_DOC", raising=False)
    monkeypatch.delenv("BEACON_MODE", raising=False)
    err = io.StringIO()
    with pytest.raises(SystemExit) as ei:
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            commands.cmd_review_context()
    assert ei.value.code == 1
    assert "--repo は --pr と一緒に" in err.getvalue(), err.getvalue()


@pytest.mark.parametrize("bad", ["owner", "a/b/c", "https://github.com/o/r"])
def test_a_malformed_repo_value_is_refused_at_the_entrance(bad):
    import commands
    err = io.StringIO()
    with pytest.raises(SystemExit) as ei:
        with redirect_stderr(err):
            commands._resolve_review_pr_repo(bad, [])
    assert ei.value.code == 1
    assert "owner/name" in err.getvalue(), err.getvalue()


def test_the_trigger_filename_carries_the_repository():
    assert cs.review_due_filename("ax", "3", "o/r") == "ax-review-due-3@o~r.json"
    assert cs.review_due_filename("ax", "3") == "ax-review-due-3.json"


@pytest.mark.parametrize("name,expected", [
    ("ax-review-due-3@o~r.json", ("ax", "3", "o/r")),
    ("maintainability-review-due-798@kurogin23mech-source~beacon.json",
     ("maintainability", "798", "kurogin23mech-source/beacon")),
    ("ax-review-due-3.json", ("ax", "3", "")),
    ("review-due-ms-166.json", None),
    ("spec-needed-ms-9.json", None),
    ("not-json", None),
])
def test_the_trigger_filename_parses_back(name, expected):
    assert cs.parse_review_due_filename(name) == expected, name


def _fire(tmp_path, monkeypatch, review_type, pr, repo=""):
    cs._fire_review_due_for_pr(review_type, review_type, pr, "t",
                               f"https://github.com/{repo or 'o/r'}/pull/{pr}",
                               pr_repo=repo)


def test_clearing_one_repos_trigger_leaves_the_other_repos_alone(
        tmp_path, monkeypatch):
    triggers = tmp_path / "triggers"
    monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(triggers))
    _fire(tmp_path, monkeypatch, "ax", "3", "o/r")
    _fire(tmp_path, monkeypatch, "ax", "3", "other/app")
    with redirect_stderr(io.StringIO()):
        cs._clear_review_due_for_pr("ax", "3", pr_repo="o/r")
    left = sorted(p.name for p in triggers.iterdir())
    assert left == ["ax-review-due-3@other~app.json"], left


def test_clearing_without_a_repository_leaves_repo_qualified_triggers(
        tmp_path, monkeypatch):
    triggers = tmp_path / "triggers"
    monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(triggers))
    _fire(tmp_path, monkeypatch, "ax", "3", "o/r")
    with redirect_stderr(io.StringIO()):
        cs._clear_review_due_for_pr("ax", "3")
    assert [p.name for p in triggers.iterdir()] == ["ax-review-due-3@o~r.json"]


def test_a_confirmed_repo_retires_the_legacy_trigger_with_disclosure(
        tmp_path, monkeypatch):
    triggers = tmp_path / "triggers"
    monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(triggers))
    _fire(tmp_path, monkeypatch, "ax", "3")
    err = io.StringIO()
    with redirect_stderr(err):
        cs._clear_review_due_for_pr("ax", "3", pr_repo="o/r",
                                    repo_confirmed=True)
    assert list(triggers.iterdir()) == []
    assert "旧式" in err.getvalue() and "区別でき" in err.getvalue(), err.getvalue()


def test_a_guessed_repo_does_not_retire_the_legacy_trigger(
        tmp_path, monkeypatch):
    triggers = tmp_path / "triggers"
    monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(triggers))
    _fire(tmp_path, monkeypatch, "ax", "3")
    err = io.StringIO()
    with redirect_stderr(err):
        cs._clear_review_due_for_pr("ax", "3", pr_repo="guessed/repo")
    assert [p.name for p in triggers.iterdir()] == ["ax-review-due-3.json"], (
        "推測した repo で旧式の印を引退させた")
    assert "推測" in err.getvalue() and "--repo" in err.getvalue(), err.getvalue()


def test_pending_ignores_another_known_repositorys_trigger(
        tmp_path, monkeypatch):
    triggers = tmp_path / "triggers"
    monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(triggers))
    monkeypatch.setattr(cs, "_review_done_dir",
                        lambda: (str(tmp_path / "ledger"), True))
    _fire(tmp_path, monkeypatch, "ax", "3", "other/app")
    with redirect_stderr(io.StringIO()):
        assert cs._pr_open_review_nudge_pending_types("3", "o/r") == []
        assert cs._pr_open_review_nudge_pending_types("3", "other/app") == ["ax"]
        assert cs._pr_open_review_nudge_pending_types("3") == ["ax"]


def test_a_wrong_repo_review_done_does_not_lift_any_other_repos_gate(
        tmp_path, monkeypatch):
    import commands
    triggers = tmp_path / "triggers"
    ledger = tmp_path / "ledger"
    for mod in (cs, commands):
        monkeypatch.setattr(mod, "_get_triggers_dir", lambda: str(triggers),
                            raising=False)
    monkeypatch.setattr(cs, "_review_done_dir", lambda: (str(ledger), True))
    monkeypatch.setattr(commands, "_record_review_adjudication_decision",
                        lambda *a, **k: None)
    monkeypatch.setattr(commands, "_ci_flip_review_gate_success",
                        lambda *a, **k: None)
    _fire(tmp_path, monkeypatch, "ax", "3", "o/r")
    _fire(tmp_path, monkeypatch, "ax", "3", "other/app")

    monkeypatch.setenv("BEACON_REVIEW_TYPE", "ax")
    monkeypatch.setenv("BEACON_PR_NUMBER", "3")
    monkeypatch.setenv("BEACON_PR_REPO", "yet-another/repo")
    for k in ("BEACON_REVIEW_ADJUDICATION_SUMMARY", "BEACON_REVIEW_ADJUDICATIONS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEACON_REVIEW_NO_FINDINGS", "1")
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        with pytest.raises(SystemExit) as _ei:
            commands.cmd_review_done()
    assert _ei.value.code == 3

    with redirect_stderr(io.StringIO()):
        assert cs._pr_open_review_nudge_pending_types("3", "o/r") == ["ax"], (
            "無関係なリポジトリの review done で o/r の関門が外れた")
        assert cs._pr_open_review_nudge_pending_types("3", "other/app") == ["ax"], (
            "無関係なリポジトリの review done で other/app の関門が外れた")


def test_the_right_repos_review_done_does_lift_its_own_gate(
        tmp_path, monkeypatch):
    import commands
    triggers = tmp_path / "triggers"
    ledger = tmp_path / "ledger"
    for mod in (cs, commands):
        monkeypatch.setattr(mod, "_get_triggers_dir", lambda: str(triggers),
                            raising=False)
    monkeypatch.setattr(cs, "_review_done_dir", lambda: (str(ledger), True))
    monkeypatch.setattr(commands, "_record_review_adjudication_decision",
                        lambda *a, **k: None)
    monkeypatch.setattr(commands, "_ci_flip_review_gate_success",
                        lambda *a, **k: None)
    _fire(tmp_path, monkeypatch, "ax", "3", "o/r")
    monkeypatch.setenv("BEACON_REVIEW_TYPE", "ax")
    monkeypatch.setenv("BEACON_PR_NUMBER", "3")
    monkeypatch.setenv("BEACON_PR_REPO", "o/r")
    for k in ("BEACON_REVIEW_ADJUDICATION_SUMMARY", "BEACON_REVIEW_ADJUDICATIONS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEACON_REVIEW_NO_FINDINGS", "1")
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        commands.cmd_review_done()
    with redirect_stderr(io.StringIO()):
        assert cs._pr_open_review_nudge_pending_types("3", "o/r") == []


def test_every_review_due_caller_passes_the_repository():
    import ast as _ast
    import importlib
    watched = {"_clear_review_due_for_pr", "_fire_review_due_for_pr",
               "_fire_pr_open_review_triggers", "_clear_pr_open_review_triggers"}
    offenders = []
    for modname in ("commands", "commands_shared", "cmd_pr", "cmd_trigger"):
        mod = importlib.import_module(modname)
        tree = _ast.parse(inspect.getsource(mod))
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Call):
                continue
            name = (getattr(node.func, "id", None)
                    or getattr(node.func, "attr", ""))
            if name not in watched:
                continue
            kw = {k.arg for k in node.keywords}
            if "pr_repo" not in kw:
                offenders.append(f"{modname}:{node.lineno} {name}")
    assert offenders == [], (
        "関門に関わる呼び出しがリポジトリを渡していない (配線はあるが効かない): "
        + repr(offenders))


def test_the_review_due_filename_is_built_and_parsed_in_one_place_each():
    import ast as _ast
    import importlib
    inline, via_const = [], []
    for modname in ("commands", "commands_shared", "cmd_pr", "cmd_trigger"):
        mod = importlib.import_module(modname)
        tree = _ast.parse(inspect.getsource(mod))
        canonical = [(n.lineno, getattr(n, "end_lineno", n.lineno))
                     for n in _ast.walk(tree)
                     if isinstance(n, _ast.FunctionDef)
                     and n.name in ("review_due_filename",
                                    "parse_review_due_filename")]

        def _ok(lineno):
            return any(a <= lineno <= b for a, b in canonical)

        for node in _ast.walk(tree):
            if isinstance(node, _ast.JoinedStr) and any(
                    isinstance(v, _ast.Constant) and isinstance(v.value, str)
                    and "-review-due-" in v.value for v in node.values):
                if not _ok(node.lineno):
                    inline.append(f"{modname}:{node.lineno}")
            if (isinstance(node, _ast.Name)
                    and node.id == "_REVIEW_DUE_SUFFIX"
                    and isinstance(node.ctx, _ast.Load)
                    and not _ok(node.lineno)):
                via_const.append(f"{modname}:{node.lineno}")
    assert inline == [] and via_const == [], (
        "PR のレビュー未実施トリガー名を正準の 2 関数の外で組み立て / 突き合わせて"
        " いる箇所がある (1 箇所だけ直しても残りで同じ取り違えが起きる): "
        f"inline={inline!r} / via_const={via_const!r}")


def test_the_subtraction_headline_does_not_blame_only_worktrees(
        tmp_path, monkeypatch):
    triggers = tmp_path / "triggers"
    triggers.mkdir()
    (triggers / "ax-review-due-3@o~r.json").write_text(
        json.dumps({"review": "ax"}), encoding="utf-8")
    monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(triggers))
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    monkeypatch.setattr(cs, "_review_done_dir", lambda: (str(ledger), True))
    (ledger / "pr-3-ax.json").write_text(
        json.dumps({"pr": "3", "review_type": "ax", "recorded_by": "x"}),
        encoding="utf-8")
    err = io.StringIO()
    with redirect_stderr(err):
        assert cs._pr_open_review_nudge_pending_types("3", "o/r") == []
    out = err.getvalue()
    headline = out.strip().splitlines()[0]
    assert "リポジトリ未記録" in headline, (
        "リポジトリ未記録の記録で差し引いたのに、見出しが作業フォルダだけを"
        "原因として名乗っている:\n" + headline)


def _run_review_done(tmp_path, monkeypatch, *, pr, repo, triggers_seed,
                     head_sha="feedfacecafe0000", seed_other_types_done=False):
    import commands
    if head_sha is not None:
        _gh_head_stub.install(monkeypatch, {pr: head_sha})
    if seed_other_types_done and head_sha:
        import review_spine
        _led = tmp_path / "ledger"
        _led.mkdir(exist_ok=True)
        for _t in review_spine.required_pr_open_review_types():
            if _t == "ax":
                continue
            (_led / f"pr-{pr}-{_t}.json").write_text(json.dumps({
                "ref": pr, "ref_kind": "pr", "pr": pr, "pr_repo": repo,
                "review_type": _t, "reviewed_sha": head_sha, "sha_pinned": True,
                "recorded_by": "seed", "recorded_at": "2026-11-05T00:00:00Z",
                "recorded_in_cwd": str(tmp_path), "shared": True,
            }, ensure_ascii=False), encoding="utf-8")
    triggers = tmp_path / "triggers"
    triggers.mkdir(exist_ok=True)
    for rtype, trepo in triggers_seed:
        (triggers / cs.review_due_filename(rtype, pr, trepo)).write_text(
            json.dumps({"review": rtype, "pr_repo": trepo}), encoding="utf-8")
    for mod in (cs, commands):
        monkeypatch.setattr(mod, "_get_triggers_dir", lambda: str(triggers),
                            raising=False)
    monkeypatch.setattr(cs, "_review_done_dir",
                        lambda: (str(tmp_path / "ledger"), True))
    monkeypatch.setattr(commands, "_record_review_adjudication_decision",
                        lambda *a, **k: None)
    monkeypatch.setattr(commands, "_ci_flip_review_gate_success",
                        lambda *a, **k: None)
    monkeypatch.setenv("BEACON_REVIEW_TYPE", "ax")
    monkeypatch.setenv("BEACON_PR_NUMBER", pr)
    monkeypatch.setenv("BEACON_PR_REPO", repo)
    monkeypatch.setenv("BEACON_REVIEW_NO_FINDINGS", "1")
    for k in ("BEACON_REVIEW_ADJUDICATION_SUMMARY", "BEACON_REVIEW_ADJUDICATIONS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEACON_REVIEW_NO_FINDINGS", "1")
    out, err = io.StringIO(), io.StringIO()
    code = None
    try:
        with redirect_stdout(out), redirect_stderr(err):
            commands.cmd_review_done()
    except SystemExit as e:
        code = e.code
    return out.getvalue(), err.getvalue(), code


def test_review_done_does_not_claim_gate_passage_when_nothing_was_owed(
        tmp_path, monkeypatch):
    out, err, code = _run_review_done(
        tmp_path, monkeypatch, pr="3", repo="yet-another/repo",
        triggers_seed=[("ax", "o/r"), ("ax", "other/app")])
    combined = out + err
    assert code == 3, f"義務ゼロなのに exit={code}"
    assert "全て実施済み" not in combined, (
        "義務が無いのに全件実施済みと名乗った:\n" + combined)
    assert "gate を通過できます" not in combined, combined
    assert "元から在りませんでした" in combined, combined
    assert "--repo" in combined, "原因として最も疑わしい指定に触れていない"


def test_review_done_does_claim_gate_passage_when_it_really_cleared_the_last_one(
        tmp_path, monkeypatch):
    out, err, code = _run_review_done(
        tmp_path, monkeypatch, pr="3", repo="o/r",
        triggers_seed=[("ax", "o/r")], seed_other_types_done=True)
    combined = out + err
    assert code is None, f"最後の義務を解消したのに exit={code}"
    assert "o/r#3 の独立レビューは全て" in combined, combined
    assert "gate を通過できます" in combined, combined
    assert "feedfacecafe" in combined, combined


@pytest.mark.parametrize("url", [
    "https://github.com/o~r/x/pull/5",
    "https://github.com/o@r/x/pull/5",
    "https://github.com/o r/x/pull/5",
])
def test_a_repo_that_would_break_the_encoding_is_not_accepted(url):
    assert core.extract_pr_repo_from_url(url) == "", url


def test_a_hand_written_record_with_a_bad_repo_reads_as_unknown():
    assert core.recorded_pr_repo({"meta": {"pr_repo": "o~r/x"}}) == ""
    assert core.recorded_pr_repo({"meta": {"pr_repo": "o/r"}}) == "o/r"


def test_the_filename_builder_refuses_a_repo_that_breaks_the_encoding():
    assert cs.review_due_filename("ax", "5", "o~r/x") == "ax-review-due-5.json"
    assert cs.review_due_filename("ax", "5", "o/r") == "ax-review-due-5@o~r.json"


def test_the_gate_sees_the_triggers_it_just_fired(tmp_path, monkeypatch):
    triggers = tmp_path / "triggers"
    monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(triggers))
    monkeypatch.setattr(cs, "_review_done_dir",
                        lambda: (str(tmp_path / "ledger"), True))
    url = "https://github.com/o~r/x/pull/5"
    repo = core.extract_pr_repo_from_url(url)
    cs._fire_review_due_for_pr("ax", "ax", "5", "t", url, pr_repo=repo)
    with redirect_stderr(io.StringIO()):
        assert cs._pr_open_review_nudge_pending_types("5", repo) == ["ax"], (
            "発火したトリガーが自分の関門から見えない")
        assert cs._pr_open_review_nudge_pending_types("5", "o~r/x") == ["ax"]


def test_a_non_digit_pr_number_is_not_written_as_a_trigger(tmp_path, monkeypatch):
    triggers = tmp_path / "triggers"
    monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(triggers))
    err = io.StringIO()
    with redirect_stderr(err):
        cs._fire_review_due_for_pr("ax", "ax", "5-review-due-9", "t", "u",
                                   pr_repo="o/r")
    assert not triggers.exists() or list(triggers.iterdir()) == []
    assert "数字ではない" in err.getvalue(), err.getvalue()


def test_a_malformed_filename_is_rejected_not_misattributed():
    assert cs.parse_review_due_filename(
        "ax-review-due-5-review-due-9@o~r.json") is None
    assert cs.parse_review_due_filename("ax-review-due-5@o~r.json") == (
        "ax", "5", "o/r")
    assert cs.parse_review_due_filename("ax-review-due-5.json") == (
        "ax", "5", "")
    assert cs.parse_review_due_filename("ax-review-due-abc.json") is None


@pytest.mark.parametrize("verb,env", [
    ("cmd_review_done", "BEACON_PR_NUMBER"),
    ("cmd_review_skip", "BEACON_PR_NUMBER"),
])
def test_a_non_digit_pr_is_refused_at_the_user_facing_entrance(
        verb, env, monkeypatch):
    import commands
    monkeypatch.setenv("BEACON_REVIEW_TYPE", "ax")
    monkeypatch.setenv(env, "5-review-due-9")
    monkeypatch.setenv("BEACON_REASON", "r")
    monkeypatch.delenv("BEACON_PR_REPO", raising=False)
    monkeypatch.delenv("BEACON_TARGET_ID", raising=False)
    err = io.StringIO()
    with pytest.raises(SystemExit) as ei:
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            getattr(commands, verb)()
    assert ei.value.code == 1
    assert "--pr は PR 番号 (数字)" in err.getvalue(), err.getvalue()


def test_the_reviewed_marker_addresses_are_enumerated_in_one_place():
    import ast as _ast
    import importlib
    offenders = []
    for modname in ("commands", "commands_shared", "cmd_pr", "cmd_trigger"):
        mod = importlib.import_module(modname)
        tree = _ast.parse(inspect.getsource(mod))
        enumerator = [(n.lineno, getattr(n, "end_lineno", n.lineno))
                      for n in _ast.walk(tree)
                      if isinstance(n, _ast.FunctionDef)
                      and n.name == "reviewed_marker_paths"]
        calls = [n for n in _ast.walk(tree) if isinstance(n, _ast.Call)
                 and (getattr(n.func, "id", None)
                      or getattr(n.func, "attr", ""))
                 == "_pr_open_reviewed_marker_path"]
        for c in calls:
            if not any(a <= c.lineno <= b for a, b in enumerator):
                offenders.append(f"{modname}:{c.lineno}")
    assert len(offenders) <= 1, (
        "マーカー住所の列挙が複数箇所で手組みされている: " + repr(offenders))


def test_a_url_whose_repo_cannot_be_read_is_refused(monkeypatch):
    assert core.url_has_unparseable_repo(
        "https://github.com/org/team/subproj/pull/42")
    assert not core.url_has_unparseable_repo("https://github.com/o/r/pull/3")
    assert not core.url_has_unparseable_repo("772")

    data = _data()
    code, err, saved = _run_pr_add(
        monkeypatch, data, "https://github.com/org/team/subproj/pull/42")
    assert code == 1, f"段数の違う URL を受け付けた (exit={code})"
    assert saved is None
    assert "PR の URL の形" in err, err


def test_the_anchor_does_not_treat_a_repo_less_trigger_as_a_wildcard():
    import ast as _ast
    import cmd_trigger
    tree = _ast.parse(inspect.getsource(cmd_trigger))
    fn = next(n for n in _ast.walk(tree)
              if isinstance(n, _ast.FunctionDef)
              and n.name == "_auto_fire_pr_open_review_triggers_for_open_prs")
    code = _ast.unparse(fn)
    assert "not p[2]" not in code and "not _repo" not in code, (
        "repo 無しをワイルドカードとして扱う形が残っている:\n" + code)
    assert "p[2] == _repo" in code, "完全一致で見ていない"


def test_a_never_reviewed_pr_keeps_its_gate_shut(tmp_path, monkeypatch):
    import commands
    triggers = tmp_path / "triggers"
    triggers.mkdir()
    ledger = tmp_path / "ledger"
    for mod in (cs, commands):
        monkeypatch.setattr(mod, "_get_triggers_dir", lambda: str(triggers),
                            raising=False)
    monkeypatch.setattr(cs, "_review_done_dir", lambda: (str(ledger), True))
    monkeypatch.setattr(commands, "_record_review_adjudication_decision",
                        lambda *a, **k: None)
    monkeypatch.setattr(commands, "_ci_flip_review_gate_success",
                        lambda *a, **k: None)
    (triggers / cs.review_due_filename("ax", "9")).write_text(
        json.dumps({"review": "ax"}), encoding="utf-8")
    monkeypatch.setattr(commands, "_resolve_review_pr_repo",
                        lambda explicit, gaps: explicit or "repoA/x")
    monkeypatch.setenv("BEACON_REVIEW_TYPE", "ax")
    monkeypatch.setenv("BEACON_PR_NUMBER", "9")
    monkeypatch.delenv("BEACON_PR_REPO", raising=False)
    for k in ("BEACON_REVIEW_ADJUDICATION_SUMMARY", "BEACON_REVIEW_ADJUDICATIONS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEACON_REVIEW_NO_FINDINGS", "1")
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        try:
            commands.cmd_review_done()
        except SystemExit:
            pass
    with redirect_stderr(io.StringIO()):
        assert cs._pr_open_review_nudge_pending_types("9", "repoB/y") == ["ax"], (
            "一度もレビューしていない repoB の PR#9 の関門が開いた")


def test_skip_finds_the_obligation_without_an_explicit_repo(
        tmp_path, monkeypatch):
    import commands
    triggers = tmp_path / "triggers"
    triggers.mkdir()
    (triggers / cs.review_due_filename("ax", "3", "o/r")).write_text(
        json.dumps({"review": "ax"}), encoding="utf-8")
    for mod in (cs, commands):
        monkeypatch.setattr(mod, "_get_triggers_dir", lambda: str(triggers),
                            raising=False)
    monkeypatch.setattr(commands, "_resolve_review_pr_repo",
                        lambda explicit, gaps: explicit or "o/r")
    monkeypatch.setattr(commands, "_review_skips_log_path",
                        lambda: str(tmp_path / "skips.jsonl"))
    monkeypatch.setenv("BEACON_REVIEW_TYPE", "ax")
    monkeypatch.setenv("BEACON_PR_NUMBER", "3")
    monkeypatch.delenv("BEACON_PR_REPO", raising=False)
    monkeypatch.delenv("BEACON_TARGET_ID", raising=False)
    monkeypatch.setenv("BEACON_REASON", "理由")
    monkeypatch.setenv("BEACON_JSON", "1")
    _gh_head_stub.install(monkeypatch, {"3": "a" * 40})
    out, err = io.StringIO(), io.StringIO()
    code = None
    try:
        with redirect_stdout(out), redirect_stderr(err):
            commands.cmd_review_skip()
    except SystemExit as e:
        code = e.code
    combined = out.getvalue() + err.getvalue()
    assert code is None, (
        "--repo を省いただけで『一致する review-due が無い』と返した "
        f"(exit={code}):\n" + combined)
    record = json.loads((tmp_path / "skips.jsonl").read_text(encoding="utf-8")
                        .strip().splitlines()[-1])
    assert record["waived_obligation"] is True, (
        "実在する義務を見つけられていない: " + repr(record))
    assert record.get("repo") == "o/r", record


def test_review_done_exits_non_zero_when_nothing_was_owed(
        tmp_path, monkeypatch):
    _out, _err, code = _run_review_done(tmp_path, monkeypatch, pr="3",
                                        repo="o/r", triggers_seed=[])
    assert code == 3, f"義務ゼロなのに exit={code}"


def test_an_idempotent_re_run_still_exits_zero(tmp_path, monkeypatch):
    out, err, code = _run_review_done(tmp_path, monkeypatch, pr="3",
                                      repo="o/r",
                                      triggers_seed=[("ax", "o/r")],
                                      seed_other_types_done=True)
    assert "独立レビューは全て" in (out + err)
    assert code is None, code
    out2, err2, code2 = _run_review_done(tmp_path, monkeypatch, pr="3",
                                         repo="o/r", triggers_seed=[])
    assert "元から在りませんでした" in (out2 + err2)
    assert code2 is None, f"冪等な打ち直しが失敗扱いになった (exit={code2})"
