from __future__ import annotations

import os
import sys

import pytest

_LIB = os.path.join(os.path.dirname(__file__), "..", "lib")
sys.path.insert(0, _LIB)

import root_target


def _data():
    return {
        "name": "demo",
        "summary": "",
        "milestones": [
            {"id": "ms-1", "title": "one", "status": "in_progress",
             "progress": 0, "entries": []},
            {"id": "ms-2", "title": "two", "status": "todo",
             "progress": 0, "entries": []},
            {"id": "ms-9", "title": "gone", "status": "cancelled",
             "progress": 0, "entries": []},
        ],
        "operations": [],
    }


def test_child_target_ids_excludes_cancelled():
    ids = root_target.child_target_ids(_data())
    assert "ms-1" in ids and "ms-2" in ids
    assert "ms-9" not in ids


@pytest.mark.parametrize("meta,expected", [
    ({"target": "ms-1"}, True),
    ({"target": "ms-2"}, True),
    ({"target": "root"}, True),
    ({"target": ""}, True),
    ({}, True),
    ({"milestone": "ms-1"}, True),
    ({"target": "ms-9"}, False),
    ({"target": "ms-404"}, False),
    ({"target": "tk-3"}, False),
])
def test_doc_rolls_up_to_root(meta, expected):
    child_ids = root_target.child_target_ids(_data())
    assert root_target.doc_rolls_up_to_root(meta, child_ids) is expected


def test_doc_rolls_up_to_root_derives_children_when_not_passed():
    assert root_target.doc_rolls_up_to_root({"target": "ms-1"}, data=_data()) is True
    assert root_target.doc_rolls_up_to_root({"target": "ms-9"}, data=_data()) is False


def test_doc_rolls_up_to_root_requires_child_ids_or_data():
    assert root_target.doc_rolls_up_to_root({"target": "root"}) is True
    assert root_target.doc_rolls_up_to_root({}) is True
    with pytest.raises(ValueError):
        root_target.doc_rolls_up_to_root({"target": "ms-1"})


def test_cmd_doc_list_target_root_rollup(monkeypatch, capsys):
    import cmd_doc

    docs = [
        {"doc_id": "d1", "scope": "spec", "title": "child", "target": "ms-1"},
        {"doc_id": "d2", "scope": "memo", "title": "project", "target": "root"},
        {"doc_id": "d3", "scope": "spec", "title": "bare", "target": ""},
        {"doc_id": "d4", "scope": "spec", "title": "gone", "target": "ms-9"},
        {"doc_id": "d5", "scope": "spec", "title": "trek", "target": "tk-3"},
    ]

    class _Store:
        def list_documents(self):
            return list(docs)

    monkeypatch.setattr(cmd_doc, "get_store", lambda: _Store())
    monkeypatch.setattr(cmd_doc, "load_project", lambda: _data())
    monkeypatch.setenv("BEACON_JSON", "1")
    monkeypatch.setenv("BEACON_TARGET", "root")

    cmd_doc.cmd_doc_list()
    import json
    out = json.loads(capsys.readouterr().out)
    got = {d["doc_id"] for d in out}
    assert got == {"d1", "d2", "d3"}


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
