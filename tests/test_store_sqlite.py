from __future__ import annotations

import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

from store_sqlite import SqliteStore, diff_rows
from store_api import ConflictError


def _new_store(tmp_path):
    db = tmp_path / "project.db"
    SqliteStore._save_baseline.pop(os.path.abspath(str(db)), None)
    s = SqliteStore(str(db))
    s.apply(lambda _c: ({"name": "p", "summary": "", "milestones": []}, None),
            validate=True)
    return s


def test_roundtrip_preserves_milestones_and_entry_order(tmp_path):
    s = _new_store(tmp_path)

    def build(d):
        d["milestones"] = [
            {"id": "ms-1", "title": "first", "status": "in_progress",
             "progress": 0, "entries": [
                 {"id": "e-2", "type": "task", "description": "b",
                  "status": "todo", "created_at": "2026-01-01T00:00:05Z"},
                 {"id": "e-1", "type": "task", "description": "a",
                  "status": "todo", "created_at": "2026-01-01T00:00:00Z"},
             ]},
        ]
        return d, None

    s.apply(build, validate=True)
    got = s.load_project()
    assert [m["id"] for m in got["milestones"]] == ["ms-1"]
    assert [e["id"] for e in got["milestones"][0]["entries"]] == ["e-1", "e-2"]
    assert got["name"] == "p"


def test_child_entry_stays_inline(tmp_path):
    s = _new_store(tmp_path)
    s.apply(lambda d: ({**d, "milestones": [
        {"id": "ms-1", "title": "m", "status": "todo", "entries": [
            {"id": "e-1", "type": "task", "description": "t", "status": "done",
             "entries": [{"id": "e-9", "type": "commit", "description": "c"}]},
        ]},
    ]}, None), validate=True)
    got = s.load_project()
    task = got["milestones"][0]["entries"][0]
    assert task["entries"][0]["id"] == "e-9"


def test_apply_validation_failure_writes_nothing(tmp_path):
    s = _new_store(tmp_path)
    with pytest.raises(ValueError):
        s.apply(lambda d: ({**d, "milestones": [{"id": "BAD"}]}, None),
                validate=True)
    got = s.load_project()
    assert got["milestones"] == []


def test_apply_op_exception_rolls_back(tmp_path):
    s = _new_store(tmp_path)
    s.apply(lambda d: ({**d, "summary": "before"}, None), validate=True)

    def boom(d):
        raise RuntimeError("op failed mid-transaction")

    with pytest.raises(RuntimeError):
        s.apply(boom)
    assert s.load_project()["summary"] == "before"


def test_save_project_detects_concurrent_change(tmp_path):
    s = _new_store(tmp_path)
    data = s.load_project()
    key = os.path.abspath(s.db_path)
    our_baseline = SqliteStore._save_baseline[key]

    other = SqliteStore(s.db_path)
    other.apply(lambda d: ({**d, "summary": "by-other"}, None), validate=True)
    SqliteStore._save_baseline[key] = our_baseline

    data["summary"] = "mine"
    with pytest.raises(ConflictError):
        s.save_project(data)
    assert s.load_project()["summary"] == "by-other"


def test_diff_rows_only_emits_changed_rows():
    old = [
        ("meta", "", '{"name":"p"}'),
        ("milestone", "ms-1", '{"id":"ms-1"}'),
        ("entry", "ms-1#e-1", '{"id":"e-1","status":"todo"}'),
        ("entry", "ms-1#e-2", '{"id":"e-2","status":"todo"}'),
    ]
    new = [
        ("meta", "", '{"name":"p"}'),
        ("milestone", "ms-1", '{"id":"ms-1"}'),
        ("entry", "ms-1#e-1", '{"id":"e-1","status":"done"}'),
        ("entry", "ms-1#e-2", '{"id":"e-2","status":"todo"}'),
    ]
    upserts, deletes = diff_rows(old, new)
    assert upserts == [("entry", "ms-1#e-1", '{"id":"e-1","status":"done"}')]
    assert deletes == []


def test_diff_rows_handles_add_and_remove():
    old = [("entry", "ms-1#e-1", "{}"), ("entry", "ms-1#e-2", "{}")]
    new = [("entry", "ms-1#e-1", "{}"), ("entry", "ms-1#e-3", "{}")]
    upserts, deletes = diff_rows(old, new)
    assert upserts == [("entry", "ms-1#e-3", "{}")]
    assert deletes == [("entry", "ms-1#e-2")]


def test_diff_rows_no_change_emits_nothing():
    rows = [("meta", "", '{"a":1}'), ("milestone", "ms-1", "{}")]
    assert diff_rows(rows, list(rows)) == ([], [])


def test_item_level_change_roundtrips_on_big_doc(tmp_path):
    s = _new_store(tmp_path)
    s.apply(lambda d: ({**d, "milestones": [
        {"id": f"ms-{i}", "title": f"m{i}", "status": "todo", "entries": [
            {"id": f"e-{i}0", "type": "task", "description": "t", "status": "todo"},
        ]} for i in range(1, 6)
    ]}, None), validate=True)

    def mark_done(d):
        d["milestones"][2]["entries"][0]["status"] = "done"
        return d, None

    s.apply(mark_done, validate=True)
    got = s.load_project()
    assert got["milestones"][2]["entries"][0]["status"] == "done"
    assert [m["id"] for m in got["milestones"]] == \
        ["ms-1", "ms-2", "ms-3", "ms-4", "ms-5"]
    assert got["milestones"][0]["entries"][0]["status"] == "todo"


def test_concurrent_apply_no_lost_updates(tmp_path):
    s = _new_store(tmp_path)
    s.apply(lambda d: ({**d, "counter": 0}, None), validate=True)

    N, M = 8, 20

    def worker():
        w = SqliteStore(s.db_path)
        for _ in range(M):
            w.apply(lambda d: ({**d, "counter": d.get("counter", 0) + 1}, None),
                    validate=True)

    threads = [threading.Thread(target=worker) for _ in range(N)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert s.load_project()["counter"] == N * M


def test_concurrent_id_allocation_no_collision(tmp_path):
    s = _new_store(tmp_path)
    s.apply(lambda d: ({**d, "milestones": [
        {"id": "ms-1", "title": "m", "status": "in_progress", "entries": []},
    ]}, None), validate=True)

    N, M = 6, 15

    def add_entry(d):
        ms = d["milestones"][0]
        existing = [int(e["id"].split("-")[1]) for e in ms["entries"]]
        nxt = (max(existing) + 1) if existing else 1
        ms["entries"].append({"id": f"e-{nxt}", "type": "task",
                              "description": "x", "status": "todo"})
        return d, None

    def worker():
        w = SqliteStore(s.db_path)
        for _ in range(M):
            w.apply(add_entry, validate=True)

    threads = [threading.Thread(target=worker) for _ in range(N)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    ids = [e["id"] for e in s.load_project()["milestones"][0]["entries"]]
    assert len(ids) == N * M
    assert len(set(ids)) == N * M, f"id collision: {len(ids)-len(set(ids))} dups"
