from __future__ import annotations

import io
import os
import re
import sys
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import cmd_pr
import core


def test_identify_pr_takes_a_url_and_a_bare_number():
    assert core.identify_pr("https://github.com/o/r/pull/12") == (
        12, "https://github.com/o/r/pull/12")
    assert core.identify_pr("772") == (772, None)


def test_canonical_url_is_normalised_to_the_minimal_form():
    base = "https://github.com/o/r/pull/12"
    for suffix in ("/files", "/commits", "?diff=split", "#issuecomment-1", "/"):
        n, url = core.identify_pr(base + suffix)
        assert (n, url) == (12, base), (suffix, n, url)


def test_identify_pr_refuses_what_it_cannot_identify():
    for junk in ("", "abc", "0", "-3", "not-a-pr",
                 "https://github.com/o/r/pull/12x"):
        assert core.identify_pr(junk) == (None, None), junk


def test_pr_add_does_not_keep_its_own_pr_number_regex():
    src = open(os.path.join(os.path.dirname(__file__), "..", "lib", "core.py"),
               encoding="utf-8").read()
    start = src.index("def pr_add(")
    body = src[start:src.index("\ndef ", start + 10)]
    assert not re.search(r"_?re\.(search|match|findall)\(\s*r?['\"][^'\"]*/pull/", body), (
        "pr_add が PR 番号の抽出を自前で持っている。identify_pr に寄せること:\n" + body)
    assert "identify_pr(" in body, "pr_add が identify_pr を通っていない"


def _entry(eid, url, pr_number=None, status="in_review"):
    return {"id": eid, "type": "pr", "status": status,
            "meta": {"url": url, "pr_number": pr_number}}


def _data(*entries):
    return {"milestones": [{"id": "ms-1", "entries": list(entries)}]}


def test_an_unidentifiable_entry_is_reported_not_silently_skipped():
    data = _data(_entry("e-5", "not-a-pr"))
    actions = core.plan_pr_sync(data, [{"number": 9, "state": "OPEN"}])
    kinds = {a["action"] for a in actions}
    assert "unreadable" in kinds, (
        "どの PR か判別できない記録を無言で飛ばしている: " + repr(actions))
    bad = [a for a in actions if a["action"] == "unreadable"]
    assert bad[0]["entry_id"] == "e-5"
    assert "not-a-pr" in bad[0]["reason"], "理由にその値を含めていない"


def test_an_entry_github_does_not_know_is_reported_not_silently_skipped():
    data = _data(_entry("e-6", "https://github.com/o/r/pull/999"))
    actions = core.plan_pr_sync(data, [{"number": 9, "state": "OPEN"}])
    assert "unmatched" in {a["action"] for a in actions}, repr(actions)


def test_the_all_aligned_line_cannot_appear_while_something_was_not_looked_at():
    data = _data(_entry("e-5", "not-a-pr"))
    actions = core.plan_pr_sync(data, [{"number": 9, "state": "OPEN"}])
    buf = io.StringIO()
    with redirect_stdout(buf):
        cmd_pr._print_pr_sync_plan(actions)
    out = buf.getvalue()
    assert "整合しています" not in out, (
        "見ていない記録があるのに整合を名乗っている:\n" + out)
    assert "判別できない" in out and "e-5" in out, (
        "判別できなかった記録の件数と ID を出していない:\n" + out)


def test_the_all_aligned_line_does_appear_when_everything_was_checked():
    data = _data(_entry("e-7", "https://github.com/o/r/pull/9", 9, status="in_review"))
    actions = core.plan_pr_sync(
        data, [{"number": 9, "state": "OPEN", "url": "https://github.com/o/r/pull/9"}])
    buf = io.StringIO()
    with redirect_stdout(buf):
        cmd_pr._print_pr_sync_plan(actions)
    out = buf.getvalue()
    assert "整合しています" in out, out
    assert "判別できなかった記録 0 件" in out, "見た件数を言っていない:\n" + out
    assert "照合した記録 1 件" in out, (
        "見た件数が実際と合っていない (OPEN な記録を数えていない):\n" + out)


def test_a_bare_number_entry_is_picked_up_and_aligned():
    data = _data(_entry("e-6725", "772"))
    gh = [{"number": 772, "state": "MERGED",
           "url": "https://github.com/o/r/pull/772"}]
    actions = core.plan_pr_sync(data, gh)
    assert any(a["action"] == "merge" and a["entry_id"] == "e-6725"
               for a in actions), repr(actions)
    summary = core.apply_pr_sync(data, actions)
    meta = data["milestones"][0]["entries"][0]["meta"]
    assert meta["pr_number"] == 772, meta
    assert meta["url"] == "https://github.com/o/r/pull/772", meta
    assert summary["repaired"] >= 1, summary
    assert data["milestones"][0]["entries"][0]["status"] == "done"


def test_repair_does_not_invent_a_repository_when_github_is_silent():
    data = _data(_entry("e-1", "772"))
    gh = [{"number": 772, "state": "MERGED"}]
    core.apply_pr_sync(data, core.plan_pr_sync(data, gh))
    meta = data["milestones"][0]["entries"][0]["meta"]
    assert meta["pr_number"] == 772
    assert meta["url"] == "772", "URL を捏造している: " + repr(meta)


def test_two_entries_pointing_at_the_same_pr_are_reported():
    data = _data(_entry("e-6748", "775", status="done"),
                 _entry("e-6751", "775", status="in_review"))
    actions = core.plan_pr_sync(
        data, [{"number": 775, "state": "MERGED",
                "url": "https://github.com/o/r/pull/775"}])
    dups = [a for a in actions if a["action"] == "duplicate"]
    assert dups, "同じ PR を指す 2 件を報告していない: " + repr(actions)
    assert set(dups[0]["duplicate_entry_ids"]) == {"e-6748", "e-6751"}
    buf = io.StringIO()
    with redirect_stdout(buf):
        cmd_pr._print_pr_sync_plan(actions)
    assert "同じ PR を指す記録が複数" in buf.getvalue(), buf.getvalue()


def test_sync_does_not_resurrect_a_duplicate_someone_cancelled():
    data = _data(
        _entry("e-805", "https://github.com/o/r/pull/16", 16, status="done"),
        _entry("e-884", "https://github.com/o/r/pull/16", 16, status="cancelled"),
    )
    gh = [{"number": 16, "state": "MERGED", "url": "https://github.com/o/r/pull/16"}]
    actions = core.plan_pr_sync(data, gh, fetched_floor=1)
    assert not any(a["action"] in ("merge", "close") and a["entry_id"] == "e-884"
                   for a in actions), (
        "重複として捨てられた記録を自動で動かそうとしている: " + repr(actions))
    reported = [a for a in actions if a["entry_id"] == "e-884"
                and a["action"] in ("duplicate_human_decided",
                                    "blocked_by_duplicate")]
    assert reported, "止めたことを報告していない: " + repr(actions)
    assert reported[0]["action"] == "duplicate_human_decided", (
        "人が理由をつけて取り消した記録を『これから決める必要がある』側に数えている: "
        + repr(reported))
    assert reported[0].get("blocked_reason"), "なぜ動かさないかを言っていない"
    core.apply_pr_sync(data, actions)
    assert data["milestones"][0]["entries"][1]["status"] == "cancelled", (
        "人が cancelled にした記録が done に戻された")


def test_a_record_outside_the_fetched_window_is_not_called_missing():
    data = _data(_entry("e-old", "https://github.com/o/r/pull/2", 2))
    gh = [{"number": 700, "state": "MERGED", "url": "https://github.com/o/r/pull/700"}]
    actions = core.plan_pr_sync(data, gh, fetched_floor=700)
    kinds = {a["action"] for a in actions}
    assert "out_of_window" in kinds, repr(actions)
    assert "unmatched" not in kinds, (
        "窓の外を「見つからない」と報告している: " + repr(actions))
    buf = io.StringIO()
    with redirect_stdout(buf):
        cmd_pr._print_pr_sync_plan(actions)
    out = buf.getvalue()
    assert "⚠" not in out, "事実の報告に警告記号を付けている:\n" + out
    assert "範囲の外" in out, out


def test_long_listings_are_capped_but_counts_stay_exact():
    entries = [_entry(f"e-{i}", f"https://github.com/o/r/pull/{i}", i)
               for i in range(100, 130)]
    data = _data(*entries)
    gh = [{"number": i, "state": "MERGED",
           "url": f"https://github.com/o/r/pull/{i}"} for i in range(100, 130)]
    actions = core.plan_pr_sync(data, gh, fetched_floor=100)
    buf = io.StringIO()
    with redirect_stdout(buf):
        cmd_pr._print_pr_sync_plan(actions)
    out = buf.getvalue()
    assert "(30 件)" in out, "件数が正確でない:\n" + out
    assert "他 20 件" in out, "残りの件数を言っていない:\n" + out
    listed = [ln for ln in out.splitlines() if ln.startswith("  [e-")]
    assert len(listed) <= 10, (
        f"列挙を打ち切っていない ({len(listed)} 行出ている):\n" + out)


def test_every_action_kind_is_known_to_the_printer():
    import inspect
    src = inspect.getsource(cmd_pr._print_pr_sync_plan)
    shown = {k for k in core.PR_SYNC_ACTION_KINDS if f'"{k}"' in src}
    silent = set(cmd_pr._SILENT_ACTION_KINDS)
    missing = sorted(core.PR_SYNC_ACTION_KINDS - shown - silent)
    assert not missing, (
        "表示側が知らない action 種別があります — 既存バケツが空なら「整合しています」"
        "が出て、その種別の記録が黙って落ちます。出すか、意図して出さないなら "
        "cmd_pr._SILENT_ACTION_KINDS に理由付きで足してください: " + repr(missing))
    assert silent <= core.PR_SYNC_ACTION_KINDS, sorted(silent - core.PR_SYNC_ACTION_KINDS)


def test_an_unknown_action_kind_is_not_silently_absorbed_by_apply():
    import pytest as _pytest
    data = _data(_entry("e-1", "https://github.com/o/r/pull/9", 9))
    bogus = [{"entry_id": "e-1", "pr_number": 9, "action": "teleport",
              "from_status": "in_review", "to_status": "done", "reason": "x"}]
    summary = core.apply_pr_sync(data, bogus)
    assert summary["errors"], (
        "未知の種別が黙って飲まれています (summary=" + repr(summary) + ")")
    assert "teleport" in str(summary["errors"]), summary["errors"]
    assert summary["skipped"] == 0, (
        "未知の種別を skipped に数えています: " + repr(summary))


def test_the_builder_refuses_a_kind_outside_the_catalog():
    import pytest as _pytest
    with _pytest.raises(ValueError) as ei:
        core._pr_sync_action("teleport", entry_id="e-1", pr_number=1,
                             from_status="a", to_status="b", reason="x")
    assert "PR_SYNC_ACTION_KINDS" in str(ei.value)


def test_actionable_tells_a_consumer_what_to_do_without_the_catalog():
    data = _data(_entry("e-1", "772"), _entry("e-2", "not-a-pr"))
    gh = [{"number": 772, "state": "MERGED",
           "url": "https://github.com/o/r/pull/772"}]
    actions = core.plan_pr_sync(data, gh, fetched_floor=1)
    for a in actions:
        assert "actionable" in a, "actionable が無い種別があります: " + repr(a)
        assert a["actionable"] == (a["action"] in core.PR_SYNC_TRANSITION_KINDS), a
    assert [a["action"] for a in actions if a["actionable"]] == ["merge"], (
        [a["action"] for a in actions if a["actionable"]])


def test_a_pending_duplicate_is_still_reported_as_needing_a_decision():
    data = _data(
        _entry("e-900", "https://github.com/o/r/pull/77", 77, status="in_review"),
        _entry("e-901", "https://github.com/o/r/pull/77", 77, status="in_review"),
    )
    gh = [{"number": 77, "state": "MERGED", "url": "https://github.com/o/r/pull/77"}]
    actions = core.plan_pr_sync(data, gh, fetched_floor=1)
    kinds = {a["entry_id"]: a["action"] for a in actions
             if a["entry_id"] in ("e-900", "e-901")
             and a["action"] != "duplicate"}
    assert set(kinds.values()) == {"blocked_by_duplicate"}, (
        "判断待ちの二重登録が『判断済み』側に落ちた: " + repr(actions))
    assert not any(a["action"] == "duplicate_human_decided" for a in actions), (
        "誰も取り消していないのに解決済みと報告した: " + repr(actions))


def test_resolving_a_duplicate_actually_reduces_the_pending_count():
    def plan(second_status):
        data = _data(
            _entry("e-910", "https://github.com/o/r/pull/88", 88, status="done"),
            _entry("e-911", "https://github.com/o/r/pull/88", 88,
                   status=second_status),
        )
        gh = [{"number": 88, "state": "MERGED",
               "url": "https://github.com/o/r/pull/88"}]
        acts = core.plan_pr_sync(data, gh, fetched_floor=1)
        return sum(1 for a in acts if a["action"] == "blocked_by_duplicate")

    before = plan("in_review")
    after = plan("cancelled")
    assert before == 1, f"判断待ちが 1 件であるべき: {before}"
    assert after == 0, (
        f"取り消しても判断待ちが減っていない ({before} → {after})")


def _pr_entries_for(entries, number, repo="o/r"):
    from cmd_pr import _entries_for_pr_identity
    return _entries_for_pr_identity(_data(*entries), number, repo)


def test_an_existing_record_for_the_same_pr_is_found():
    found = _pr_entries_for(
        [_entry("e-700", "https://github.com/o/r/pull/55", 55, status="done")],
        "55")
    assert [f["eid"] for f in found] == ["e-700"], found


def test_a_cancelled_record_does_not_block_recording_the_survivor():
    found = _pr_entries_for(
        [_entry("e-701", "https://github.com/o/r/pull/56", 56,
                status="cancelled")],
        "56")
    assert found == [], (
        "取り消し済みの記録が新規登録を塞いでいる: " + repr(found))


def test_a_different_pr_number_is_not_treated_as_a_duplicate():
    found = _pr_entries_for(
        [_entry("e-702", "https://github.com/o/r/pull/57", 57, status="done")],
        "58")
    assert found == [], found


def test_the_number_is_parsed_not_string_matched():
    found = _pr_entries_for(
        [_entry("e-703", "https://github.com/o/r/pull/59", 59, status="done")],
        "59")
    assert [f["eid"] for f in found] == ["e-703"], found
    broken = _pr_entries_for(
        [_entry("e-704", "--intent-stdin", None, status="in_review")], "59")
    assert broken == [], broken


def test_pr_add_actually_routes_through_the_duplicate_check():
    import ast

    from _ast_structural import called_names_in_function

    import inspect
    src = inspect.getsource(cmd_pr)
    called = called_names_in_function(ast.parse(src), "cmd_pr_add")
    assert "_entries_for_pr_identity" in called, (
        "pr add が二重登録の検知を通っていない — 50 組が作られた経路がそのまま "
        "開いている。実際に呼ばれている名前: " + repr(sorted(called)))


def test_the_duplicate_check_runs_before_the_write():
    import ast

    import inspect
    tree = ast.parse(inspect.getsource(cmd_pr))
    fn = next((n for n in ast.walk(tree)
               if isinstance(n, ast.FunctionDef) and n.name == "cmd_pr_add"),
              None)
    assert fn is not None, "cmd_pr_add が見つからない"
    check_at = save_at = None
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", None) or getattr(node.func, "attr", "")
        if name == "_entries_for_pr_identity" and check_at is None:
            check_at = node.lineno
        if name == "save_project" and save_at is None:
            save_at = node.lineno
    assert check_at is not None, "検知の呼び出しが無い"
    assert save_at is not None, "save_project の呼び出しが無い"
    assert check_at < save_at, (
        f"検知 (行 {check_at}) が保存 (行 {save_at}) より後に走っている — "
        "作られてから気づく形に戻っている")


def test_the_duplicate_check_reads_the_structured_number_first():
    for url in ("https://github.com/o/r/pull/60.diff",
                "https://github.com/o/r/pull/60.patch",
                "https://api.github.com/repos/o/r/pulls/60",
                "--intent-stdin"):
        data = _data(_entry("e-900", url, None, status="done"))
        data["milestones"][0]["entries"][0].setdefault(
            "meta", {})["pr_number"] = 60
        found = cmd_pr._entries_for_pr_identity(data, "60", "o/r")
        assert [f["eid"] for f in found] == ["e-900"], (
            f"url={url!r} で見逃した (meta.pr_number=60 は入っている)")


def test_the_url_parse_is_still_a_fallback():
    data = _data(_entry("e-901", "https://github.com/o/r/pull/61", None,
                        status="done"))
    data["milestones"][0]["entries"][0]["meta"].pop("pr_number", None)
    assert [f["eid"] for f in cmd_pr._entries_for_pr_identity(data, "61", "o/r")] == [
        "e-901"], "構造化フィールドが無い古い記録を url から読めていない"


def test_the_live_path_does_not_claim_alignment_while_issues_remain(capsys):
    import io
    from contextlib import redirect_stdout

    data = _data(
        _entry("e-920", "https://github.com/o/r/pull/99", 99,
               status="in_review"),
        _entry("e-921", "https://github.com/o/r/pull/99", 99,
               status="in_review"),
    )
    gh = [{"number": 99, "state": "MERGED",
           "url": "https://github.com/o/r/pull/99"}]
    actions = core.plan_pr_sync(data, gh, fetched_floor=1)
    summary = core.apply_pr_sync(data, actions)
    assert summary["merged"] == 0 and summary["closed"] == 0, (
        "この fixture は状態が動かない前提: " + repr(summary))
    assert any(a["action"] == "blocked_by_duplicate" for a in actions), (
        "判断待ちが報告されていない前提が崩れている")

    buf = io.StringIO()
    with redirect_stdout(buf):
        cmd_pr._print_pr_sync_outcome(actions, summary)
    out = buf.getvalue()
    assert "already aligned with GitHub" not in out, (
        "論点が残っているのに整合を宣言した:\n" + out)
    assert "blocked_by_duplicate" in out or "判断" in out, (
        "何が残っているかを言っていない:\n" + out)


def test_the_live_path_does_claim_alignment_when_nothing_remains(capsys):
    import io
    from contextlib import redirect_stdout

    data = _data(_entry("e-930", "https://github.com/o/r/pull/100", 100,
                        status="done"))
    gh = [{"number": 100, "state": "MERGED",
           "url": "https://github.com/o/r/pull/100"}]
    actions = core.plan_pr_sync(data, gh, fetched_floor=1)
    summary = core.apply_pr_sync(data, actions)
    buf = io.StringIO()
    with redirect_stdout(buf):
        cmd_pr._print_pr_sync_outcome(actions, summary)
    assert "already aligned with GitHub" in buf.getvalue(), buf.getvalue()


def test_the_human_decided_kind_is_not_named_resolved():
    kinds = {k for k in core.PR_SYNC_ACTION_KINDS}
    assert "duplicate_human_decided" in kinds, kinds
    assert not any(k.endswith("_resolved") for k in kinds), (
        "『解消された』と読める種別名が在る: " + repr(sorted(kinds)))


def test_every_report_kind_blocks_the_alignment_claim():
    import io
    from contextlib import redirect_stdout

    kinds = ["unreadable", "unmatched", "duplicate", "blocked_by_duplicate",
             "duplicate_human_decided"]
    zero = {"merged": 0, "closed": 0, "skipped": 0}
    for kind in kinds:
        actions = [{"entry_id": "e-x", "action": kind, "pr_number": 1,
                    "from_status": "in_review", "to_status": "in_review",
                    "reason": "probe", "duplicate_entry_ids": ["e-x", "e-y"]}]
        buf = io.StringIO()
        with redirect_stdout(buf):
            cmd_pr._print_pr_sync_outcome(actions, dict(zero))
        assert "already aligned with GitHub" not in buf.getvalue(), (
            f"種別 {kind!r} が残っているのに整合を宣言した:\n" + buf.getvalue())

    buf = io.StringIO()
    with redirect_stdout(buf):
        cmd_pr._print_pr_sync_outcome(
            [{"entry_id": "e-z", "action": "skip", "pr_number": 2,
              "from_status": "done", "to_status": "done",
              "reason": "already merged in beacon"}], dict(zero))
    assert "already aligned with GitHub" in buf.getvalue(), buf.getvalue()


def test_the_catalog_and_the_alignment_check_cannot_drift():
    import ast
    import inspect

    fn = next((n for n in ast.walk(ast.parse(inspect.getsource(cmd_pr)))
               if isinstance(n, ast.FunctionDef)
               and n.name == "_print_pr_sync_outcome"), None)
    assert fn is not None
    listed = {n.value for n in ast.walk(fn)
              if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    report_only = set(core.PR_SYNC_ACTION_KINDS) - {
        "merge", "close", "skip", "out_of_window"}
    missing = report_only - listed
    assert not missing, (
        "カタログに在るが整合判定が見ていない種別: " + repr(sorted(missing)))
