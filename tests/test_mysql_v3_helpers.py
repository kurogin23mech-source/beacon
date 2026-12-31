import os
import sys

import pytest

THIS = os.path.dirname(__file__)
SERVER = os.path.normpath(os.path.join(THIS, "..", "server"))
if SERVER not in sys.path:
    sys.path.insert(0, SERVER)


@pytest.fixture
def unified_project():
    return {
        "project_id": "sample-p123",
        "name": "Sample",
        "summary": "テスト用の project",
        "owner": "uid-A",
        "schema_version": 3,
        "milestones": [
            {
                "id": "ms-1",
                "title": "First",
                "status": "done",
                "progress": 100,
                "entries": [
                    {"id": "e-1", "type": "task", "status": "done",
                     "created_at": "2026-05-01T00:00:00Z", "description": "first task"},
                    {"id": "e-2", "type": "commit", "status": "done",
                     "created_at": "2026-05-02T00:00:00Z", "description": "first commit"},
                ],
            },
            {
                "id": "ms-2",
                "title": "Second",
                "status": "in_progress",
                "progress": 50,
                "entries": [
                    {"id": "e-3", "type": "task", "status": "in_progress",
                     "created_at": "2026-05-10T00:00:00Z",
                     "description": "task with children",
                     "entries": [
                         {"id": "e-4", "type": "commit", "status": "done",
                          "created_at": "2026-05-11T00:00:00Z",
                          "description": "child commit 1"},
                         {"id": "e-5", "type": "commit", "status": "done",
                          "created_at": "2026-05-12T00:00:00Z",
                          "description": "child commit 2"},
                     ]},
                ],
            },
            {
                "id": "ms-10",
                "title": "Later (numeric sort test)",
                "status": "todo",
                "progress": 0,
                "entries": [],
            },
        ],
    }


def test_v3_decompose_splits_meta_ms_entries(unified_project):
    from mysql_client import _v3_decompose, SCHEMA_V3_ENTRY

    meta, ms_map, entry_map = _v3_decompose(unified_project)

    assert "milestones" not in meta
    assert meta["schema_version"] == SCHEMA_V3_ENTRY
    assert meta["name"] == "Sample"
    assert meta["owner"] == "uid-A"

    assert set(ms_map.keys()) == {"ms-1", "ms-2", "ms-10"}
    for ms_id, ms_data in ms_map.items():
        assert "entries" not in ms_data, f"ms {ms_id} still has entries[]"
        assert ms_data["id"] == ms_id
        assert "title" in ms_data

    assert set(entry_map.keys()) == {
        "ms-1#e-1", "ms-1#e-2",
        "ms-2#e-3",
    }
    parent_task = entry_map["ms-2#e-3"]
    assert parent_task["id"] == "e-3"
    assert isinstance(parent_task.get("entries"), list)
    assert {c["id"] for c in parent_task["entries"]} == {"e-4", "e-5"}


def test_v3_assemble_hydrates_back_to_unified_shape(unified_project):
    from mysql_client import _v3_assemble, _v3_decompose

    meta, ms_map, entry_map = _v3_decompose(unified_project)

    ms_rows = list(ms_map.items())
    entry_rows = list(entry_map.items())

    rebuilt = _v3_assemble(meta, ms_rows, entry_rows)

    assert rebuilt["project_id"] == "sample-p123"
    assert rebuilt["name"] == "Sample"
    assert rebuilt["owner"] == "uid-A"
    assert rebuilt["schema_version"] == 3

    assert [m["id"] for m in rebuilt["milestones"]] == ["ms-1", "ms-2", "ms-10"]

    ms1 = rebuilt["milestones"][0]
    assert [e["id"] for e in ms1["entries"]] == ["e-1", "e-2"]

    ms2 = rebuilt["milestones"][1]
    assert len(ms2["entries"]) == 1
    parent = ms2["entries"][0]
    assert parent["id"] == "e-3"
    assert [c["id"] for c in parent.get("entries", [])] == ["e-4", "e-5"]

    ms10 = rebuilt["milestones"][2]
    assert ms10["entries"] == []


def test_v3_sig_stable_for_equivalent_dicts():
    from mysql_client import _v3_sig

    a = {"id": "ms-1", "title": "X", "status": "done"}
    b = {"status": "done", "title": "X", "id": "ms-1"}

    assert _v3_sig(a) == _v3_sig(b)


def test_v3_sig_changes_when_content_differs():
    from mysql_client import _v3_sig

    a = {"id": "ms-1", "status": "todo"}
    b = {"id": "ms-1", "status": "done"}

    assert _v3_sig(a) != _v3_sig(b)


def test_v3_entry_sort_key_orders_by_created_at_then_id():
    from mysql_client import _v3_entry_sort_key

    e_early = {"id": "e-100", "created_at": "2026-01-01T00:00:00Z"}
    e_late = {"id": "e-2", "created_at": "2026-02-01T00:00:00Z"}
    e_no_ts = {"id": "e-99"}

    ordered = sorted([e_late, e_early, e_no_ts], key=_v3_entry_sort_key)
    assert [e["id"] for e in ordered] == ["e-100", "e-2", "e-99"]


def test_v3_decompose_drops_empty_or_invalid_ids():
    from mysql_client import _v3_decompose

    bad = {
        "milestones": [
            {"id": "ms-1", "title": "OK", "entries": [
                {"id": "e-1", "description": "OK"},
                {"description": "no id, dropped"},
            ]},
            {"title": "no id milestone, dropped"},
        ],
    }
    meta, ms_map, entry_map = _v3_decompose(bad)
    assert list(ms_map.keys()) == ["ms-1"]
    assert list(entry_map.keys()) == ["ms-1#e-1"]


def test_v3_assemble_defends_against_legacy_milestones_in_meta():
    from mysql_client import _v3_assemble

    meta_with_residue = {
        "project_id": "p",
        "name": "N",
        "milestones": [
            {"id": "OLD-msX", "title": "should not appear"},
        ],
    }
    ms_rows = [("ms-1", {"id": "ms-1", "title": "Fresh"})]
    entry_rows: list = []

    result = _v3_assemble(meta_with_residue, ms_rows, entry_rows)
    assert [m["id"] for m in result["milestones"]] == ["ms-1"]
    assert result["milestones"][0]["title"] == "Fresh"
