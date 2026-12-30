import os
import sys

import json

import pytest

THIS = os.path.dirname(__file__)
SERVER = os.path.normpath(os.path.join(THIS, "..", "server"))
if SERVER not in sys.path:
    sys.path.insert(0, SERVER)

import dynamodb_client as ddb
import mysql_client as mc
import decision_event


def _events():
    rows = []
    for i in range(300):
        rows.append({
            "decision_id": f"dec-old-{i:04d}",
            "kind": "dm-send",
            "decision": "sent",
            "created_at": f"2026-07-{(i % 27) + 1:02d}T00:00:{i % 60:02d}.000000Z",
        })
    recent = [
        ("review-adjudication", "finding A を却下"),
        ("completion-verdict", "ms-X を attained と判定"),
        ("review-adjudication", "finding B を採用"),
        ("log-backstop", "commit の判断を記録"),
    ]
    for j, (kind, what) in enumerate(recent):
        rows.append({
            "decision_id": f"dec-new-{j:04d}",
            "kind": kind,
            "decision": what,
            "created_at": f"2026-09-01T10:00:{j:02d}.000000Z",
        })
    return rows


@pytest.fixture
def ddb_stream():
    ddb._DECISION_EVENTS_FALLBACK.clear()
    ddb._DECISION_EVENTS_FALLBACK["p1"] = list(_events())
    yield
    ddb._DECISION_EVENTS_FALLBACK.clear()


@pytest.fixture
def mysql_stream(monkeypatch):
    events = list(_events())

    class _Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def execute(self, sql, params=()):
            rows = decision_event.mysql_window_eval(events, sql, list(params[1:]))
            self._rows = [{"sk": r.get("decision_id", ""),
                           "data": json.dumps(r, ensure_ascii=False)}
                          for r in rows]

        def fetchall(self):
            return list(self._rows)

    class _Conn:
        def cursor(self):
            return _Cursor()

    monkeypatch.setattr(mc, "_conn", lambda: _Conn())


def test_window_helper_最新側の窓():
    rows = decision_event.window_decision_events(_events(), limit=100)
    assert len(rows) == 100
    assert rows[-1]["decision_id"] == "dec-new-0003"
    assert "review-adjudication" in {r["kind"] for r in rows}


def test_window_helper_kindはlimitの前に絞る():
    rows = decision_event.window_decision_events(
        _events(), kind="review-adjudication", limit=100)
    assert [r["decision_id"] for r in rows] == ["dec-new-0000", "dec-new-0002"]


def test_window_helper_sinceは下限():
    rows = decision_event.window_decision_events(
        _events(), since="2026-09-01T00:00:00.000000Z")
    assert rows and all(r["created_at"] > "2026-09-01T00:00:00.000000Z" for r in rows)


def test_window_helper_入力listを変更しない():
    src = _events()
    before = list(src)
    decision_event.window_decision_events(src, kind="dm-send", limit=5)
    assert src == before


def test_ddb_既定は最新側の窓を返す(ddb_stream):
    rows = ddb.list_decision_events("p1", limit=100)
    assert len(rows) == 100
    kinds = {r["kind"] for r in rows}
    assert "review-adjudication" in kinds
    assert rows[-1]["decision_id"] == "dec-new-0003"


def test_ddb_kindはlimitの前に絞る(ddb_stream):
    rows = ddb.list_decision_events("p1", kind="review-adjudication", limit=100)
    assert [r["decision_id"] for r in rows] == ["dec-new-0000", "dec-new-0002"]


def test_ddb_旗艦回帰_client_write_kindが見える(ddb_stream):
    for k in ("completion-verdict", "log-backstop"):
        rows = ddb.list_decision_events("p1", kind=k, limit=100)
        assert len(rows) == 1, f"{k} が read から欠落 (= e-5970 回帰)"
        assert rows[0]["kind"] == k


def test_mysql_既定は最新側の窓を返す(mysql_stream):
    rows = mc.list_decision_events("p1", limit=100)
    assert len(rows) == 100
    assert rows[-1]["decision_id"] == "dec-new-0003"
    assert {r["kind"] for r in rows} & {"review-adjudication", "log-backstop"}


def test_mysql_kindはlimitの前に絞る(mysql_stream):
    rows = mc.list_decision_events("p1", kind="review-adjudication", limit=100)
    assert [r["decision_id"] for r in rows] == ["dec-new-0000", "dec-new-0002"]


def test_mysql_sinceは下限として効く(mysql_stream):
    rows = mc.list_decision_events("p1", since="2026-09-01T00:00:00.000000Z")
    assert rows and all(r["created_at"] > "2026-09-01T00:00:00.000000Z" for r in rows)
    assert all(r["kind"] != "dm-send" for r in rows)
