from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

_LIB = os.path.join(os.path.dirname(__file__), "..", "lib")
sys.path.insert(0, _LIB)


@pytest.fixture
def local_project(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        beacon_dir = Path(tmp) / ".beacon"
        beacon_dir.mkdir()
        project = {
            "name": "demo",
            "summary": "initial",
            "milestones": [
                {"id": "ms-1", "title": "first", "status": "in_progress",
                 "progress": 0, "entries": []},
            ],
            "operations": [],
        }
        (beacon_dir / "project.json").write_text(
            json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        monkeypatch.setenv("BEACON_PROJECT_FILE", str(beacon_dir / "project.json"))
        monkeypatch.delenv("BEACON_CLOUD", raising=False)
        monkeypatch.delenv("BEACON_LOCAL_BACKEND", raising=False)
        monkeypatch.setenv("BEACON_OPERATIONS_BACKEND", "local")
        monkeypatch.delitem(sys.modules, "firestore_client", raising=False)
        from store_sqlite import SqliteStore, sqlite_db_path_for
        SqliteStore._save_baseline.pop(
            os.path.abspath(sqlite_db_path_for(str(beacon_dir / "project.json"))),
            None,
        )
        yield beacon_dir


def _run_dump(monkeypatch, capsys) -> dict:
    if "commands" in sys.modules:
        del sys.modules["commands"]
    import commands
    commands.cmd_project_dump()
    out = capsys.readouterr().out
    return json.loads(out)


def test_dump_emits_full_project_as_json(local_project, monkeypatch, capsys):
    dumped = _run_dump(monkeypatch, capsys)
    assert dumped["name"] == "demo"
    assert [m["id"] for m in dumped["milestones"]] == ["ms-1"]


def test_dump_reads_sqlite_source_of_truth_not_stale_mirror(
    local_project, monkeypatch, capsys
):
    beacon_dir = local_project
    project_file = beacon_dir / "project.json"

    sys.path.insert(0, _LIB)
    from commands_shared import get_store

    def _add_ms(cur):
        cur = dict(cur)
        cur["milestones"] = list(cur.get("milestones", [])) + [
            {"id": "ms-2", "title": "second", "status": "todo",
             "progress": 0, "entries": []},
        ]
        return cur, None

    get_store().apply(_add_ms, validate=True)

    stale = {
        "name": "STALE-should-not-be-read",
        "summary": "stale",
        "milestones": [
            {"id": "ms-1", "title": "first", "status": "in_progress",
             "progress": 0, "entries": []},
        ],
        "operations": [],
    }
    project_file.write_text(
        json.dumps(stale, ensure_ascii=False, indent=2), encoding="utf-8",
    )

    dumped = _run_dump(monkeypatch, capsys)

    assert dumped["name"] == "demo"
    assert [m["id"] for m in dumped["milestones"]] == ["ms-1", "ms-2"]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
