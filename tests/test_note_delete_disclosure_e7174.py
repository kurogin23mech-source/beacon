from __future__ import annotations

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

import cmd_note

BOTH = {"ts": "2026-10-01T00:00:00+0900", "text": "in both stores",
        "session_id": "sv-DEAD"}
LOCAL_ONLY = {"ts": "2026-10-02T00:00:00+0900", "text": "local only",
              "session_id": "sv-DEAD"}
CLOUD_ONLY_A = {"ts": "2026-10-03T00:00:00+0900", "text": "cloud only A",
                "session_id": "sv-DEAD"}
CLOUD_ONLY_B = {"ts": "2026-10-05T00:00:00+0900", "text": "cloud only B",
                "session_id": "sv-DEAD"}
CLOUD_ONLY_C = {"ts": "2026-10-06T00:00:00+0900", "text": "cloud only C",
                "session_id": "sv-DEAD"}
KEPT = {"ts": "2026-10-04T00:00:00+0900", "text": "live session's",
        "session_id": "sv-LIVE"}

EXPECTED_NET = 5


@pytest.fixture
def stores(tmp_path, monkeypatch):
    beacon = tmp_path / ".beacon"
    beacon.mkdir()
    (beacon / "project.json").write_text('{"name":"t","milestones":[]}',
                                         encoding="utf-8")
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(beacon / "project.json"))
    monkeypatch.chdir(tmp_path)
    (beacon / "session_notes.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n"
                for r in (BOTH, LOCAL_ONLY, KEPT)), encoding="utf-8")
    monkeypatch.setattr(cmd_note, "_cloud_project_id", lambda: "proj-1")
    monkeypatch.setattr(
        cmd_note, "_fetch_cloud_notes",
        lambda pid: ([BOTH, CLOUD_ONLY_A, CLOUD_ONLY_B, CLOUD_ONLY_C,
                      KEPT], ""))
    return beacon


def _doomed(note):
    return (note.get("session_id") or "") == "sv-DEAD"


def _refuse(scope_sentence="このテストの対象"):
    with pytest.raises(SystemExit):
        cmd_note._selective_delete(
            _doomed, label="テスト対象", write_backups=lambda *a: "b",
            confirm=False, rerun_hint="h",
            on_unconfirmed=cmd_note.UNCONFIRMED_REFUSE,
            scope_sentence=scope_sentence)


def test_headline_count_is_the_net_not_one_store(stores, capsys):
    _refuse()
    err = capsys.readouterr().err
    assert "Refusing to clear %d session note(s)" % EXPECTED_NET in err, err
    assert "clear 6 session" not in err, "2 ストアを足して重複を二重に数えている"
    assert "clear 2 session" not in err, "local の数しか出していない"
    assert "clear 4 session" not in err, "cloud の数しか出していない"


def test_per_store_counts_are_still_shown(stores, capsys):
    _refuse()
    err = capsys.readouterr().err
    assert "の 2 件 (moved to" in err, "local 行が local の件数でない: %s" % err
    assert "— 4 件。退避は" in err, "cloud 行が cloud の件数でない: %s" % err


def test_net_equals_distinct_doomed_notes(stores, capsys):
    local = cmd_note._read_local_notes(str(stores / "session_notes.jsonl"))
    cloud, _ = cmd_note._fetch_cloud_notes("proj-1")
    def _own_key(n):
        return (n.get("ts"), n.get("text"), n.get("session_id"))

    local_doomed = [n for n in local if _doomed(n)]
    local_keys = {_own_key(n) for n in local}
    expected = len(local_doomed) + sum(
        1 for n in cloud if _doomed(n) and _own_key(n) not in local_keys)
    assert expected == EXPECTED_NET, (expected, EXPECTED_NET)

    _refuse()
    err = capsys.readouterr().err
    assert "Refusing to clear %d session note(s)" % expected in err, (expected, err)


def test_duplicate_rows_in_one_store_are_counted_as_rows(stores, capsys):
    path = stores / "session_notes.jsonl"
    path.write_text(path.read_text(encoding="utf-8")
                    + json.dumps(LOCAL_ONLY, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    _refuse()
    err = capsys.readouterr().err
    assert "Refusing to clear %d session note(s)" % (EXPECTED_NET + 1) in err, (
        "store 内の重複行が潰れている: %s" % err)


def test_duplicate_rows_really_do_all_disappear(stores, capsys):
    path = stores / "session_notes.jsonl"
    path.write_text(path.read_text(encoding="utf-8")
                    + json.dumps(LOCAL_ONLY, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    before = len([l for l in path.read_text(encoding="utf-8").splitlines() if l.strip()])

    removed = cmd_note._selective_delete(
        _doomed, label="テスト対象", write_backups=lambda *a: "b",
        confirm=True, rerun_hint="h",
        on_unconfirmed=cmd_note.UNCONFIRMED_REFUSE,
        scope_sentence="このテストの対象")
    capsys.readouterr()

    after = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()
             if l.strip()]
    assert before == 4 and len(after) == 1, (before, after)
    assert all(not _doomed(n) for n in after), after
    assert removed >= EXPECTED_NET + 1, removed


def test_unreadable_cloud_is_not_reported_as_zero(stores, monkeypatch, capsys):
    monkeypatch.setattr(cmd_note, "_fetch_cloud_notes",
                        lambda pid: ([], "HTTPError: 500"))
    _refuse()
    err = capsys.readouterr().err
    assert "0 件" not in err, "読めない cloud を 0 件と報告した: %s" % err
    assert "件数不明" in err, err


def test_unreadable_cloud_headline_says_it_is_a_floor(stores, monkeypatch, capsys):
    monkeypatch.setattr(cmd_note, "_fetch_cloud_notes",
                        lambda pid: ([], "HTTPError: 500"))
    _refuse()
    err = capsys.readouterr().err
    assert "at least 2 session note(s)" in err, err
    assert "総数は不明" in err, err


def test_readable_but_empty_cloud_still_says_zero(stores, monkeypatch, capsys):
    monkeypatch.setattr(cmd_note, "_fetch_cloud_notes", lambda pid: ([], ""))
    _refuse()
    err = capsys.readouterr().err
    assert "0 件" in err, err
    assert "件数不明" not in err, err


def test_cloud_line_uses_the_callers_scope_sentence(stores, capsys):
    _refuse(scope_sentence="対象は終了したセッションが書いたメモだけです")
    err = capsys.readouterr().err
    assert "対象は終了したセッションが書いたメモだけです" in err, err


def test_scoped_caller_without_a_scope_sentence_is_refused(stores):
    import inspect
    sig = inspect.signature(cmd_note._selective_delete)
    assert "touches_other_sessions" not in sig.parameters, (
        "scope を 2 引数で表すと (False, \"\") という無効な状態が signature 上"
        "構築できてしまう。1 引数に畳んだはず")
    assert sig.parameters["scope_sentence"].default is None


def test_the_two_real_callers_say_different_things(stores):
    import ast

    tree = ast.parse((ROOT / "lib" / "cmd_note.py").read_text(encoding="utf-8"))
    sentences = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "_selective_delete"):
            for kw in node.keywords:
                if kw.arg == "scope_sentence":
                    sentences.append(ast.literal_eval(kw.value))
    assert len(sentences) == 2, sentences
    assert len(set(sentences)) == 2, (
        "2 つの verb が同じ scope 文を共用している (片方で偽になる): %s" % sentences)
    joined = " ".join(sentences)
    assert "このセッション" in joined and "終了したセッション" in joined, sentences


def test_reap_names_ended_sessions_end_to_end(stores, monkeypatch, capsys):
    import session as S
    monkeypatch.setattr(cmd_note, "_resolve_session_id", lambda: "sv-LIVE")
    monkeypatch.setattr(S, "read_session", lambda: {"session_id": "sv-LIVE"})
    monkeypatch.setattr(S, "read_all_bridge_claims", lambda: [])

    class _Client:
        def list_sessions(self, pid, **kw):
            return [{"session_id": "sv-LIVE"}]

    monkeypatch.setattr(cmd_note, "_note_api_client", lambda: (_Client(), ""))
    monkeypatch.delenv("BEACON_NOTE_REAP_YES", raising=False)

    with pytest.raises(SystemExit):
        cmd_note.cmd_note_reap()
    err = capsys.readouterr().err
    assert "終了したセッション" in err, err
    assert "このセッションが書いたメモだけ" not in err, (
        "reap が note clear 用の文面を出している: %s" % err)
