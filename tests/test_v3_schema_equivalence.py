from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import v3_schema

try:
    import mysql_client
    HAVE_SERVER = True
except Exception:
    HAVE_SERVER = False

server_only = pytest.mark.skipif(
    not HAVE_SERVER, reason="server/mysql_client not importable in this env")


PROJECT = {
    "name": "Fixture",
    "summary": "s",
    "profession": "dev",
    "milestones": [
        {
            "id": "ms-2", "title": "second", "status": "todo", "progress": 0,
            "entries": [
                {"id": "e-9", "type": "task", "description": "b",
                 "status": "todo", "created_at": "2026-01-02T00:00:00Z"},
            ],
        },
        {
            "id": "ms-1", "title": "first", "status": "in_progress",
            "progress": 50,
            "entries": [
                {"id": "e-2", "type": "task", "description": "a2",
                 "status": "done", "created_at": "2026-01-01T00:00:05Z"},
                {"id": "e-1", "type": "task", "description": "a1",
                 "status": "done", "created_at": "2026-01-01T00:00:00Z",
                 "entries": [
                     {"id": "e-100", "type": "commit", "description": "c",
                      "meta": {"hash": "abc"}},
                 ]},
            ],
        },
    ],
}


def test_decompose_round_trips_locally():
    meta, ms_map, entry_map = v3_schema.decompose(PROJECT)
    assert meta["schema_version"] == v3_schema.SCHEMA_V3_ENTRY
    assert "milestones" not in meta
    assert set(ms_map) == {"ms-1", "ms-2"}
    assert set(entry_map) == {"ms-1#e-1", "ms-1#e-2", "ms-2#e-9"}
    assert entry_map["ms-1#e-1"]["entries"][0]["id"] == "e-100"

    ms_rows = list(ms_map.items())
    entry_rows = list(entry_map.items())
    rebuilt = v3_schema.assemble(meta, ms_rows, entry_rows)
    assert [m["id"] for m in rebuilt["milestones"]] == ["ms-1", "ms-2"]
    ms1 = rebuilt["milestones"][0]
    assert [e["id"] for e in ms1["entries"]] == ["e-1", "e-2"]
    assert rebuilt["name"] == "Fixture"
    assert rebuilt["profession"] == "dev"


def test_decompose_matches_frozen_server_snapshot():
    meta, ms_map, entry_map = v3_schema.decompose(PROJECT)
    assert meta == {
        "name": "Fixture", "summary": "s", "profession": "dev",
        "schema_version": 3,
    }
    assert ms_map == {
        "ms-1": {"id": "ms-1", "title": "first", "status": "in_progress",
                 "progress": 50},
        "ms-2": {"id": "ms-2", "title": "second", "status": "todo",
                 "progress": 0},
    }
    assert sorted(entry_map) == ["ms-1#e-1", "ms-1#e-2", "ms-2#e-9"]
    assert entry_map["ms-1#e-1"]["entries"] == [
        {"id": "e-100", "type": "commit", "description": "c",
         "meta": {"hash": "abc"}},
    ]


@server_only
def test_decompose_matches_server_reference():
    my_meta, my_ms, my_entry = v3_schema.decompose(PROJECT)
    sv_meta, sv_ms, sv_entry = mysql_client._v3_decompose(PROJECT)
    assert my_meta == sv_meta
    assert my_ms == sv_ms
    assert my_entry == sv_entry


@server_only
def test_assemble_matches_server_reference():
    _, ms_map, entry_map = v3_schema.decompose(PROJECT)
    ms_rows = list(ms_map.items())
    entry_rows = list(entry_map.items())
    meta = {"name": "Fixture", "summary": "s", "profession": "dev",
            "schema_version": 3}
    mine = v3_schema.assemble(meta, ms_rows, entry_rows)
    theirs = mysql_client._v3_assemble(meta, ms_rows, entry_rows)
    assert mine == theirs
