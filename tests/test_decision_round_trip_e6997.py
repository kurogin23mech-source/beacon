import json
import os
import sys

import pytest

THIS = os.path.dirname(__file__)
SERVER = os.path.normpath(os.path.join(THIS, "..", "server"))
LIB = os.path.normpath(os.path.join(THIS, "..", "lib"))
for _p in (SERVER, LIB):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import capability_ledger as cl
import decision_event
import dynamodb_client as ddb
import mysql_client as mc

DEFAULT_LIMIT = 100
BACKLOG = DEFAULT_LIMIT * 3


def _kinds_under_audit() -> list:
    kinds = set(cl.DECISION_CAPTURE_PRODUCERS) | set(decision_event.KNOWN_DECISION_KINDS)
    return sorted(kinds)


def _visible_kinds() -> list:
    return [k for k in _kinds_under_audit()
            if k not in decision_event.NON_DECISION_KINDS]


def _pad_kind_for(kind_under_test: str) -> str:
    for k in _visible_kinds():
        if k != kind_under_test:
            return k
    raise AssertionError("読みに載る種別が 1 つしか無い (母集団の導出が壊れている)")


def _backlog_rows(pad_kind: str) -> list:
    return [{"decision_id": f"dec-pad-{i:05d}", "kind": pad_kind,
             "decision": "pad",
             "created_at": f"2026-07-{(i % 27) + 1:02d}T00:00:{i % 60:02d}.000000Z"}
            for i in range(BACKLOG)]


@pytest.fixture
def ddb_store(request):
    pad = _pad_kind_for(getattr(request, "param", ""))
    ddb._DECISION_EVENTS_FALLBACK.clear()
    ddb._DECISION_EVENTS_FALLBACK["p1"] = list(_backlog_rows(pad))
    yield ddb._DECISION_EVENTS_FALLBACK["p1"]
    ddb._DECISION_EVENTS_FALLBACK.clear()


@pytest.fixture
def mysql_store(request, monkeypatch):
    rows = list(_backlog_rows(_pad_kind_for(getattr(request, "param", ""))))

    class _Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def execute(self, sql, params=()):
            if sql.strip().upper().startswith("INSERT"):
                payload = None
                for v in params:
                    if isinstance(v, str) and v.lstrip().startswith("{"):
                        try:
                            payload = json.loads(v)
                        except ValueError:
                            payload = None
                if payload is not None:
                    rows.append(payload)
                self._rows = []
                return
            evaluated = decision_event.mysql_window_eval(rows, sql, list(params[1:]))
            self._rows = [{"sk": r.get("decision_id", ""),
                           "data": json.dumps(r, ensure_ascii=False)}
                          for r in evaluated]

        def fetchall(self):
            return list(self._rows)

    class _Conn:
        def cursor(self):
            return _Cursor()

        def commit(self):
            return None

    monkeypatch.setattr(mc, "_conn", lambda: _Conn())
    yield rows


def test_the_audited_population_is_derived_not_hand_listed():
    kinds = _kinds_under_audit()
    assert kinds, "母集団が空 (導出が壊れている) — 以下の往復は 1 件も測っていない"
    visible = _visible_kinds()
    assert len(visible) >= 2, (
        f"読みに載る種別が {len(visible)} 個しか無い — 背景を積めないので窓が "
        f"一度も働かず、往復テストが緑のまま何も測らない状態になる: {kinds}")
    assert set(cl.DECISION_CAPTURE_PRODUCERS) <= set(kinds)
    assert set(decision_event.KNOWN_DECISION_KINDS) <= set(kinds)


@pytest.mark.parametrize("kind,ddb_store", [(k, k) for k in _visible_kinds()],
                         indirect=["ddb_store"])
def test_ddb_a_written_decision_shows_up_in_the_default_read(kind, ddb_store):
    new_id = ddb.append_decision_event("p1", {
        "kind": kind, "decision": f"{kind} を記録した",
        "created_at": "2026-09-30T23:59:59.000000Z"})

    rows = ddb.list_decision_events("p1", limit=DEFAULT_LIMIT,
                                    exclude_kinds=decision_event.NON_DECISION_KINDS)

    ids = [r.get("decision_id") for r in rows]
    assert new_id in ids, (
        f"kind={kind} を書いたのに既定の読みに載っていない "
        f"(背景 {BACKLOG} 件 / 窓 {DEFAULT_LIMIT} 件)。これが e-5970 の形。")


@pytest.mark.parametrize("kind,ddb_store", [(k, k) for k in _visible_kinds()],
                         indirect=["ddb_store"])
def test_ddb_a_written_decision_is_findable_by_its_kind(kind, ddb_store):
    new_id = ddb.append_decision_event("p1", {
        "kind": kind, "decision": f"{kind} を記録した",
        "created_at": "2026-09-01T00:00:00.000000Z"})
    pad = _pad_kind_for(kind)
    for i in range(BACKLOG):
        ddb.append_decision_event("p1", {
            "kind": pad, "decision": "later",
            "created_at": f"2026-10-{(i % 28) + 1:02d}T12:00:{i % 60:02d}.000000Z"})

    rows = ddb.list_decision_events("p1", kind=kind, limit=DEFAULT_LIMIT)

    assert new_id in [r.get("decision_id") for r in rows], (
        f"--kind {kind} で引けない。絞り込みが件数制限の **後** に掛かっている形 "
        f"(= 監査が踏んだ『list 0 件』)。")


@pytest.mark.parametrize("kind,mysql_store", [(k, k) for k in _visible_kinds()],
                         indirect=["mysql_store"])
def test_mysql_a_written_decision_shows_up_in_the_default_read(kind, mysql_store):
    new_id = mc.append_decision_event("p1", {
        "kind": kind, "decision": f"{kind} を記録した",
        "created_at": "2026-09-30T23:59:59.000000Z"})

    rows = mc.list_decision_events("p1", limit=DEFAULT_LIMIT,
                                   exclude_kinds=decision_event.NON_DECISION_KINDS)

    assert new_id in [r.get("decision_id") for r in rows], (
        f"kind={kind} を書いたのに既定の読みに載っていない (mysql)。")


@pytest.mark.parametrize("kind,ddb_store",
                         [(k, k) for k in sorted(decision_event.NON_DECISION_KINDS)],
                         indirect=["ddb_store"])
def test_an_excluded_kind_stays_out_of_the_default_read(kind, ddb_store):
    new_id = ddb.append_decision_event("p1", {
        "kind": kind, "decision": "sent",
        "created_at": "2026-09-30T23:59:59.000000Z"})

    default_rows = ddb.list_decision_events(
        "p1", limit=DEFAULT_LIMIT, exclude_kinds=decision_event.NON_DECISION_KINDS)
    assert new_id not in [r.get("decision_id") for r in default_rows], (
        f"{kind} は既定の読みから外す判断なのに載っている")

    named = ddb.list_decision_events("p1", kind=kind, limit=DEFAULT_LIMIT)
    assert new_id in [r.get("decision_id") for r in named], (
        f"{kind} が名指しでも読めない = 隠蔽になっている")


def test_the_real_producer_output_shows_up_in_the_default_read(ddb_store, monkeypatch):
    import core
    import decision_outbox
    import commands_shared

    written = []

    class _Client:
        def record_decision(self, project_id, payload):
            payload = dict(payload)
            payload.setdefault("created_at", "2026-09-01T00:00:00.000000Z")
            written.append(ddb.append_decision_event(project_id, payload))
            return {"decision_id": written[-1]}

    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(commands_shared, "_get_api_client",
                        lambda: (_Client(), {"project_id": "p1"}))

    decision_outbox.discard()
    data = {"name": "p", "summary": "", "milestones": [
        {"id": "ms-9", "title": "t", "status": "in_progress", "progress": 0,
         "entries": [{"id": "e-1", "type": "task", "status": "todo",
                      "description": "a", "date": ""}]}]}
    core.task_done(data, "e-1", reason="実物を通す", capture_decision=True)
    assert decision_outbox.flush(data) == 1, "producer の出力が書かれていない"
    decision_outbox.discard()

    pad = _pad_kind_for("task-done")
    for i in range(BACKLOG):
        ddb.append_decision_event("p1", {
            "kind": pad, "decision": "later",
            "created_at": f"2026-10-{(i % 28) + 1:02d}T12:00:{i % 60:02d}.000000Z"})

    rows = ddb.list_decision_events("p1", kind="task-done", limit=DEFAULT_LIMIT)
    ids = [r.get("decision_id") for r in rows]
    assert written and written[0] in ids, (
        f"実物の producer が書いた task-done が既定の読みで引けない "
        f"(written={written}, got={ids[:5]})")
