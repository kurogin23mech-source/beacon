from __future__ import annotations

import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import commands
import core


def _write_project(path):
    (path / ".beacon").mkdir(parents=True, exist_ok=True)
    data = {
        "name": "test",
        "milestones": [
            {
                "id": "ms-1",
                "title": "Sample",
                "status": "in_progress",
                "priority": core.UNTRIAGED_PRIORITY,
                "progress": 0,
                "target_date": "",
                "entries": [
                    {
                        "id": "e-1",
                        "type": "task",
                        "description": "machine-imported task",
                        "status": "todo",
                        "meta": {"priority": core.UNTRIAGED_PRIORITY},
                    },
                ],
                "commits": [],
            }
        ],
        "operations": [],
    }
    (path / ".beacon" / "project.json").write_text(json.dumps(data))


@pytest.fixture
def project_dir(tmp_path, monkeypatch):
    _write_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    for var in (
        "BEACON_ALLOW_UNTRIAGED",
        "BEACON_SESSION_KIND",
        "BEACON_USER_ID",
        "BEACON_USER_EMAIL",
        "BEACON_DISPLAY_NAME",
        "BEACON_PRIORITY",
        "BEACON_STATUS",
        "BEACON_MS_ID",
        "BEACON_ENTRY_ID",
        "BEACON_DESCRIPTION",
        "BEACON_REASON",
        "BEACON_JSON",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("BEACON_HOME", str(tmp_path / ".beacon_home"))
    return tmp_path


def _load(pd):
    return json.loads((pd / ".beacon" / "project.json").read_text())


class TestCliTaskRecovery:
    def test_update_priority_clears_task_sentinel_and_drops_debt(
        self, project_dir, monkeypatch
    ):
        before = commands._count_untriaged_active(_load(project_dir))
        assert before == (1, 1)

        monkeypatch.setenv("BEACON_ENTRY_ID", "e-1")
        monkeypatch.setenv("BEACON_PRIORITY", "high")
        commands.cmd_task_update()

        data = _load(project_dir)
        entry = data["milestones"][0]["entries"][0]
        assert entry["meta"]["priority"] == "high"
        assert commands._count_untriaged_active(data) == (1, 0)

    def test_human_cannot_transition_triaged_task_to_untriaged(
        self, project_dir, monkeypatch, capsys
    ):
        monkeypatch.setenv("BEACON_ENTRY_ID", "e-1")
        monkeypatch.setenv("BEACON_PRIORITY", "high")
        commands.cmd_task_update()
        assert _load(project_dir)["milestones"][0]["entries"][0]["meta"]["priority"] == "high"

        monkeypatch.setenv("BEACON_PRIORITY", core.UNTRIAGED_PRIORITY)
        with pytest.raises(SystemExit) as exc:
            commands.cmd_task_update()
        assert exc.value.code == 1
        assert "sentinel, not a severity" in capsys.readouterr().out
        assert (
            _load(project_dir)["milestones"][0]["entries"][0]["meta"]["priority"] == "high"
        )

    def test_omitting_priority_leaves_untriaged_unchanged(
        self, project_dir, monkeypatch
    ):
        before = commands._count_untriaged_active(_load(project_dir))
        monkeypatch.setenv("BEACON_ENTRY_ID", "e-1")
        monkeypatch.delenv("BEACON_PRIORITY", raising=False)
        monkeypatch.setenv("BEACON_STATUS", "in_progress")
        commands.cmd_task_update()
        data = _load(project_dir)
        entry = data["milestones"][0]["entries"][0]
        assert entry["status"] == "in_progress"
        assert entry["meta"]["priority"] == core.UNTRIAGED_PRIORITY
        assert commands._count_untriaged_active(data) == before

    def test_echoing_untriaged_is_rejected_state_independently(
        self, project_dir, monkeypatch, capsys
    ):
        monkeypatch.setenv("BEACON_ENTRY_ID", "e-1")
        monkeypatch.setenv("BEACON_PRIORITY", core.UNTRIAGED_PRIORITY)
        with pytest.raises(SystemExit) as exc:
            commands.cmd_task_update()
        assert exc.value.code == 1
        assert "sentinel, not a severity" in capsys.readouterr().out
        assert (
            _load(project_dir)["milestones"][0]["entries"][0]["meta"]["priority"]
            == core.UNTRIAGED_PRIORITY
        )


class TestCliMilestoneRecovery:
    def test_update_priority_clears_ms_sentinel_and_drops_debt(
        self, project_dir, monkeypatch
    ):
        assert commands._count_untriaged_active(_load(project_dir)) == (1, 1)

        monkeypatch.setenv("BEACON_MS_ID", "ms-1")
        monkeypatch.setenv("BEACON_PRIORITY", "medium")
        commands.cmd_milestone_update()

        data = _load(project_dir)
        assert data["milestones"][0]["priority"] == "medium"
        assert commands._count_untriaged_active(data) == (0, 1)


os.environ["BEACON_OPERATIONS_BACKEND"] = "mock"

import firestore_client
import app as app_module
from fastapi.testclient import TestClient

_store: dict[str, dict] = {}


def _mock_get_project(project_id: str):
    data = _store.get(project_id)
    return copy.deepcopy(data) if data else None


def _mock_save_project(project_id: str, data: dict):
    _store[project_id] = copy.deepcopy(data)


@pytest.fixture
def web(monkeypatch):
    import store_router

    monkeypatch.setattr(firestore_client, "get_project", _mock_get_project)
    monkeypatch.setattr(firestore_client, "save_project", _mock_save_project)
    monkeypatch.setattr(store_router, "get_project", _mock_get_project)
    monkeypatch.setattr(store_router, "save_project", _mock_save_project)
    monkeypatch.setattr(app_module, "_start_watcher", lambda pid: None)
    monkeypatch.setattr(app_module, "_stop_watcher", lambda pid: None)
    monkeypatch.setattr(app_module, "_auth_enabled", False)
    _store.clear()
    yield TestClient(app_module.app)
    _store.clear()


def _seed(pid: str, milestones: list[dict] | None = None) -> None:
    _store[pid] = {
        "name": "test project",
        "summary": "",
        "owner": "",
        "members": [],
        "milestones": milestones or [],
        "operations": [],
        "schema_version": 1,
    }


def _active_ms(ms_id="ms-1", **extra):
    base = {
        "id": ms_id, "title": "MS", "status": "in_progress",
        "progress": 0, "target_date": "", "entries": [], "commits": [],
    }
    base.update(extra)
    return base


class TestWebCreateRequiresPriority:
    def test_create_task_without_priority_is_400(self, web):
        pid = "p-create-task"
        _seed(pid, milestones=[_active_ms()])
        r = web.post(
            f"/api/projects/{pid}/milestones/ms-1/entries",
            json={"description": "web task, no priority", "type": "task"},
        )
        assert r.status_code == 400, r.text
        assert "Priority is required" in r.text
        assert _store[pid]["milestones"][0]["entries"] == []

    def test_create_milestone_without_priority_is_400(self, web):
        pid = "p-create-ms"
        _seed(pid, milestones=[])
        r = web.post(
            f"/api/projects/{pid}/milestones",
            json={"title": "web MS, no priority"},
        )
        assert r.status_code == 400, r.text
        assert "Priority is required" in r.text
        assert _store[pid]["milestones"] == []

    def test_create_commit_entry_needs_no_priority(self, web):
        pid = "p-create-commit"
        _seed(pid, milestones=[_active_ms()])
        r = web.post(
            f"/api/projects/{pid}/milestones/ms-1/entries",
            json={"description": "a commit", "type": "commit"},
        )
        assert r.status_code == 200, r.text
        entry = _store[pid]["milestones"][0]["entries"][0]
        assert "priority" not in entry.get("meta", {})


class TestWebRecovery:
    def test_patch_task_priority_clears_untriaged_sentinel(self, web):
        pid = "p-recover-task"
        _seed(pid, milestones=[_active_ms(entries=[
            {"id": "e-1", "type": "task", "description": "imported",
             "status": "todo", "meta": {"priority": core.UNTRIAGED_PRIORITY}},
        ])])
        assert commands._count_untriaged_active(_store[pid]) == (0, 1)

        r = web.patch(
            f"/api/projects/{pid}/entries/e-1",
            json={"priority": "high"},
        )
        assert r.status_code == 200, r.text
        entry = _store[pid]["milestones"][0]["entries"][0]
        assert entry["meta"]["priority"] == "high"
        assert commands._count_untriaged_active(_store[pid]) == (0, 0)

    def test_patch_task_transition_to_untriaged_rejected(self, web):
        pid = "p-recover-task-guard"
        _seed(pid, milestones=[_active_ms(entries=[
            {"id": "e-1", "type": "task", "description": "triaged",
             "status": "todo", "meta": {"priority": "low"}},
        ])])
        r = web.patch(
            f"/api/projects/{pid}/entries/e-1",
            json={"priority": core.UNTRIAGED_PRIORITY},
        )
        assert r.status_code == 400, r.text
        assert "sentinel, not a severity" in r.text
        assert _store[pid]["milestones"][0]["entries"][0]["meta"]["priority"] == "low"

    def test_patch_untriaged_task_omit_priority_is_noop(self, web):
        pid = "p-recover-task-omit"
        _seed(pid, milestones=[_active_ms(entries=[
            {"id": "e-1", "type": "task", "description": "imported",
             "status": "todo", "meta": {"priority": core.UNTRIAGED_PRIORITY}},
        ])])
        r = web.patch(
            f"/api/projects/{pid}/entries/e-1",
            json={"status": "in_progress"},
        )
        assert r.status_code == 200, r.text
        entry = _store[pid]["milestones"][0]["entries"][0]
        assert entry["status"] == "in_progress"
        assert entry["meta"]["priority"] == core.UNTRIAGED_PRIORITY
        assert commands._count_untriaged_active(_store[pid]) == (0, 1)

    def test_patch_untriaged_task_explicit_untriaged_is_rejected(self, web):
        pid = "p-recover-task-echo"
        _seed(pid, milestones=[_active_ms(entries=[
            {"id": "e-1", "type": "task", "description": "imported",
             "status": "todo", "meta": {"priority": core.UNTRIAGED_PRIORITY}},
        ])])
        r = web.patch(
            f"/api/projects/{pid}/entries/e-1",
            json={"status": "in_progress", "priority": core.UNTRIAGED_PRIORITY},
        )
        assert r.status_code == 400, r.text
        assert "sentinel, not a severity" in r.text
        entry = _store[pid]["milestones"][0]["entries"][0]
        assert entry["status"] == "todo"
        assert entry["meta"]["priority"] == core.UNTRIAGED_PRIORITY

    def test_patch_task_status_only_leaves_priority_untouched(self, web):
        pid = "p-recover-task-noop"
        _seed(pid, milestones=[_active_ms(entries=[
            {"id": "e-1", "type": "task", "description": "triaged",
             "status": "todo", "meta": {"priority": "low"}},
        ])])
        r = web.patch(
            f"/api/projects/{pid}/entries/e-1",
            json={"status": "in_progress"},
        )
        assert r.status_code == 200, r.text
        entry = _store[pid]["milestones"][0]["entries"][0]
        assert entry["status"] == "in_progress"
        assert entry["meta"]["priority"] == "low"

    def test_patch_milestone_priority_clears_untriaged_sentinel(self, web):
        pid = "p-recover-ms"
        _seed(pid, milestones=[_active_ms(priority=core.UNTRIAGED_PRIORITY)])
        assert commands._count_untriaged_active(_store[pid]) == (1, 0)

        r = web.patch(
            f"/api/projects/{pid}/milestones/ms-1",
            json={"priority": "medium"},
        )
        assert r.status_code == 200, r.text
        assert _store[pid]["milestones"][0]["priority"] == "medium"
        assert commands._count_untriaged_active(_store[pid]) == (0, 0)
