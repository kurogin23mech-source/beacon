from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))


@pytest.fixture
def cloud_project_dir(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        beacon_dir = Path(tmp) / ".beacon"
        beacon_dir.mkdir()
        (beacon_dir / "project.json").write_text(
            json.dumps({"name": "stub", "milestones": []}), encoding="utf-8"
        )
        monkeypatch.setenv("BEACON_PROJECT_FILE", str(beacon_dir / "project.json"))
        monkeypatch.setenv("BEACON_CLOUD", "1")
        monkeypatch.setenv("BEACON_OPERATIONS_BACKEND", "local")
        if "firestore_client" in sys.modules:
            monkeypatch.delitem(sys.modules, "firestore_client")
        yield Path(tmp)


def _stub_client(monkeypatch, *, project_data: dict,
                  purge_milestone=None, purge_entry=None, purge_operation=None):
    import commands
    import cmd_task
    import cmd_operation
    import cmd_milestone
    import store_api

    fake = MagicMock()
    fake.get_project.return_value = project_data
    fake.purge_milestone = purge_milestone or MagicMock(
        return_value={"id": "ms-1", "title": "stub", "purged": True})
    fake.purge_entry = purge_entry or MagicMock(
        return_value={"entry_id": "e-1", "description": "stub", "purged": True})
    fake.purge_operation = purge_operation or MagicMock(
        return_value={"id": "op-1", "title": "stub", "purged": True})

    config = {"project_id": "p-cloud"}

    def _fake_get_api_client():
        return fake, config

    def _fake_get_store():
        import threading
        store = store_api.StoreApi.__new__(store_api.StoreApi)
        store._client = fake
        store._project_id = "p-cloud"
        store._ws_lock = threading.Lock()
        store._ws_data = None
        store._ws_client = None
        store._last_hash = None
        return store

    monkeypatch.setattr(commands, "_get_api_client", _fake_get_api_client)
    monkeypatch.setattr(commands, "get_store", _fake_get_store)
    monkeypatch.setattr(cmd_operation, "_get_api_client", _fake_get_api_client)
    monkeypatch.setattr(cmd_operation, "get_store", _fake_get_store)
    monkeypatch.setattr(cmd_task, "get_store", _fake_get_store)
    monkeypatch.setattr(cmd_milestone, "get_store", _fake_get_store)
    return fake


def test_cloud_milestone_purge_calls_api(cloud_project_dir, monkeypatch, capsys):
    project_data = {
        "name": "Cloud", "milestones": [
            {"id": "ms-1", "title": "Solo", "status": "in_progress",
             "progress": 0, "target_date": "", "entries": []},
        ],
    }
    fake = _stub_client(monkeypatch, project_data=project_data)

    monkeypatch.setenv("BEACON_MS_ID", "ms-1")
    monkeypatch.setenv("BEACON_REASON", "test recovery")
    monkeypatch.delenv("BEACON_INDEX", raising=False)

    import commands
    commands.cmd_milestone_purge()

    fake.purge_milestone.assert_called_once_with(
        "p-cloud", "ms-1", reason="test recovery", index=None,
    )
    out = capsys.readouterr().out
    assert "Purged" in out


def test_cloud_milestone_purge_passes_index_through(cloud_project_dir,
                                                     monkeypatch, capsys):
    project_data = {
        "name": "Cloud", "milestones": [
            {"id": "ms-99", "title": "first", "status": "todo",
             "progress": 0, "target_date": "", "entries": []},
            {"id": "ms-99", "title": "second", "status": "todo",
             "progress": 0, "target_date": "", "entries": []},
        ],
    }
    fake = _stub_client(monkeypatch, project_data=project_data)

    monkeypatch.setenv("BEACON_MS_ID", "ms-99")
    monkeypatch.setenv("BEACON_REASON", "dup recovery")
    monkeypatch.setenv("BEACON_INDEX", "2")

    import commands
    commands.cmd_milestone_purge()

    fake.purge_milestone.assert_called_once_with(
        "p-cloud", "ms-99", reason="dup recovery", index=2,
    )


def test_cloud_milestone_purge_duplicate_without_index_exits_with_listing(
        cloud_project_dir, monkeypatch, capsys):
    project_data = {
        "name": "Cloud", "milestones": [
            {"id": "ms-99", "title": "First", "status": "todo",
             "progress": 0, "target_date": "", "entries": []},
            {"id": "ms-99", "title": "Second", "status": "todo",
             "progress": 0, "target_date": "", "entries": []},
        ],
    }
    fake = _stub_client(monkeypatch, project_data=project_data)

    monkeypatch.setenv("BEACON_MS_ID", "ms-99")
    monkeypatch.setenv("BEACON_REASON", "ambiguous")
    monkeypatch.delenv("BEACON_INDEX", raising=False)

    import commands
    with pytest.raises(SystemExit) as ei:
        commands.cmd_milestone_purge()
    assert ei.value.code == 1
    err = capsys.readouterr().err
    assert "--index 1" in err and "--index 2" in err
    fake.purge_milestone.assert_not_called()


def test_cloud_milestone_purge_translates_403(cloud_project_dir, monkeypatch,
                                                capsys):
    project_data = {
        "name": "Cloud", "milestones": [
            {"id": "ms-1", "title": "Solo", "status": "in_progress",
             "progress": 0, "target_date": "", "entries": []},
        ],
    }
    fake = _stub_client(
        monkeypatch, project_data=project_data,
        purge_milestone=MagicMock(side_effect=RuntimeError(
            "API error 403: Owner access required")),
    )

    monkeypatch.setenv("BEACON_MS_ID", "ms-1")
    monkeypatch.setenv("BEACON_REASON", "editor try")

    import commands
    with pytest.raises(SystemExit) as ei:
        commands.cmd_milestone_purge()
    assert ei.value.code == 1
    err = capsys.readouterr().err
    assert "owner" in err.lower()
    fake.purge_milestone.assert_called_once()


def test_cloud_milestone_purge_requires_reason(cloud_project_dir, monkeypatch,
                                                capsys):
    monkeypatch.setenv("BEACON_MS_ID", "ms-1")
    monkeypatch.setenv("BEACON_REASON", "")

    import commands
    with pytest.raises(SystemExit) as ei:
        commands.cmd_milestone_purge()
    assert ei.value.code == 1
    assert "--reason" in capsys.readouterr().err


def test_cloud_entry_purge_calls_api(cloud_project_dir, monkeypatch, capsys):
    project_data = {
        "name": "Cloud", "milestones": [
            {"id": "ms-1", "title": "Solo", "status": "in_progress",
             "progress": 0, "target_date": "", "entries": [
                 {"id": "e-1", "type": "task", "description": "x",
                  "status": "todo"},
             ]},
        ],
    }
    fake = _stub_client(monkeypatch, project_data=project_data)

    monkeypatch.setenv("BEACON_ENTRY_ID", "e-1")
    monkeypatch.setenv("BEACON_REASON", "test entry purge")
    monkeypatch.delenv("BEACON_INDEX", raising=False)

    import commands
    commands.cmd_entry_purge()

    fake.purge_entry.assert_called_once_with(
        "p-cloud", "e-1", reason="test entry purge", index=None,
    )


def test_cloud_entry_purge_translates_403(cloud_project_dir, monkeypatch,
                                            capsys):
    project_data = {
        "name": "Cloud", "milestones": [
            {"id": "ms-1", "title": "Solo", "status": "in_progress",
             "progress": 0, "target_date": "", "entries": [
                 {"id": "e-1", "type": "task", "description": "x",
                  "status": "todo"},
             ]},
        ],
    }
    fake = _stub_client(
        monkeypatch, project_data=project_data,
        purge_entry=MagicMock(side_effect=RuntimeError(
            "API error 403: Owner access required")),
    )

    monkeypatch.setenv("BEACON_ENTRY_ID", "e-1")
    monkeypatch.setenv("BEACON_REASON", "editor try")

    import commands
    with pytest.raises(SystemExit) as ei:
        commands.cmd_entry_purge()
    assert ei.value.code == 1
    assert "owner" in capsys.readouterr().err.lower()


def test_cloud_operation_purge_calls_api(cloud_project_dir, monkeypatch,
                                          capsys):
    project_data = {
        "name": "Cloud", "milestones": [],
        "operations": [
            {"id": "op-1", "status": "open", "title": "Solo", "entries": []},
        ],
    }
    fake = _stub_client(monkeypatch, project_data=project_data)

    monkeypatch.setenv("BEACON_OP_ID", "op-1")
    monkeypatch.setenv("BEACON_REASON", "test op purge")
    monkeypatch.delenv("BEACON_INDEX", raising=False)

    import commands
    commands.cmd_operation_purge()

    fake.purge_operation.assert_called_once_with(
        "p-cloud", "op-1", reason="test op purge", index=None,
    )


def test_cloud_operation_purge_translates_403(cloud_project_dir, monkeypatch,
                                                capsys):
    project_data = {
        "name": "Cloud", "milestones": [],
        "operations": [
            {"id": "op-1", "status": "open", "title": "Solo", "entries": []},
        ],
    }
    fake = _stub_client(
        monkeypatch, project_data=project_data,
        purge_operation=MagicMock(side_effect=RuntimeError(
            "API error 403: Owner access required")),
    )

    monkeypatch.setenv("BEACON_OP_ID", "op-1")
    monkeypatch.setenv("BEACON_REASON", "editor try")

    import commands
    with pytest.raises(SystemExit) as ei:
        commands.cmd_operation_purge()
    assert ei.value.code == 1
    assert "owner" in capsys.readouterr().err.lower()
