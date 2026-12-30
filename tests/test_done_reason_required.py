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
def project_dir(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        beacon_dir = Path(tmp) / ".beacon"
        beacon_dir.mkdir()
        project_file = beacon_dir / "project.json"
        project_file.write_text(
            json.dumps({"name": "test", "milestones": []}),
            encoding="utf-8",
        )
        monkeypatch.setenv("BEACON_PROJECT_FILE", str(project_file))
        monkeypatch.delenv("BEACON_CLOUD", raising=False)
        monkeypatch.setenv("BEACON_OPERATIONS_BACKEND", "local")
        if "firestore_client" in sys.modules:
            monkeypatch.delitem(sys.modules, "firestore_client")
        yield Path(tmp)


def _write_project(project_dir: Path, data: dict) -> None:
    (project_dir / ".beacon" / "project.json").write_text(
        json.dumps(data), encoding="utf-8"
    )


def _read_project(project_dir: Path) -> dict:
    return json.loads(
        (project_dir / ".beacon" / "project.json").read_text(encoding="utf-8")
    )


def _ms_with_task(ms_id: str, task_id: str, status: str = "in_progress") -> dict:
    return {
        "id": ms_id,
        "title": f"MS {ms_id}",
        "status": status,
        "target_date": "",
        "commits": [],
        "entries": [
            {
                "id": task_id,
                "type": "task",
                "description": "do the thing",
                "status": "todo",
                "created_at": "2026-06-01",
            }
        ],
    }


class TestTaskDoneReason:
    def test_unset_env_refuses(self, project_dir, monkeypatch, capsys):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [_ms_with_task("ms-1", "e-1")],
        })
        monkeypatch.setenv("BEACON_ENTRY_ID", "e-1")
        monkeypatch.setenv("BEACON_PROGRESS", "")
        monkeypatch.delenv("BEACON_REASON", raising=False)

        import commands
        with pytest.raises(SystemExit) as ei:
            commands.cmd_task_done()
        assert ei.value.code == 1
        err = capsys.readouterr().err
        assert "--reason" in err
        assert "task done" in err
        data = _read_project(project_dir)
        assert data["milestones"][0]["entries"][0]["status"] == "todo"

    def test_explicit_empty_rejected(self, project_dir, monkeypatch, capsys):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [_ms_with_task("ms-1", "e-2")],
        })
        monkeypatch.setenv("BEACON_ENTRY_ID", "e-2")
        monkeypatch.setenv("BEACON_PROGRESS", "")
        monkeypatch.setenv("BEACON_REASON", "")
        monkeypatch.delenv("BEACON_ACKNOWLEDGE", raising=False)

        import commands
        with pytest.raises(SystemExit):
            commands.cmd_task_done()

        data = _read_project(project_dir)
        assert data["milestones"][0]["entries"][0]["status"] != "done"

    def test_acknowledge_waives_and_is_recorded(self, project_dir, monkeypatch):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [_ms_with_task("ms-1", "e-2")],
        })
        monkeypatch.setenv("BEACON_ENTRY_ID", "e-2")
        monkeypatch.setenv("BEACON_PROGRESS", "")
        monkeypatch.delenv("BEACON_REASON", raising=False)
        monkeypatch.setenv("BEACON_ACKNOWLEDGE", "1")

        import commands
        commands.cmd_task_done()

        data = _read_project(project_dir)
        entry = data["milestones"][0]["entries"][0]
        assert entry["status"] == "done"
        assert "acknowledged" in entry["meta"].get("done_reason", "").lower()

    def test_non_empty_records_reason(self, project_dir, monkeypatch, capsys):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [_ms_with_task("ms-1", "e-3")],
        })
        monkeypatch.setenv("BEACON_ENTRY_ID", "e-3")
        monkeypatch.setenv("BEACON_PROGRESS", "")
        monkeypatch.setenv("BEACON_REASON", "AC1/2 satisfied, see PR #100")

        import commands
        commands.cmd_task_done()

        data = _read_project(project_dir)
        entry = data["milestones"][0]["entries"][0]
        assert entry["status"] == "done"
        assert entry["meta"]["done_reason"] == "AC1/2 satisfied, see PR #100"


class TestMilestoneDoneReason:
    def test_unset_env_refuses(self, project_dir, monkeypatch, capsys):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [{
                "id": "ms-2", "title": "x", "status": "in_progress",
                "target_date": "", "commits": [], "entries": [],
            }],
        })
        monkeypatch.setenv("BEACON_MS_ID", "ms-2")
        monkeypatch.delenv("BEACON_REASON", raising=False)

        import commands
        with pytest.raises(SystemExit) as ei:
            commands.cmd_milestone_done()
        assert ei.value.code == 1
        err = capsys.readouterr().err
        assert "--reason" in err
        assert "milestone done" in err
        assert _read_project(project_dir)["milestones"][0]["status"] == "in_progress"

    def test_explicit_empty_rejected(self, project_dir, monkeypatch):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [{
                "id": "ms-3", "title": "y", "status": "in_progress",
                "target_date": "", "commits": [], "entries": [],
            }],
        })
        monkeypatch.setenv("BEACON_MS_ID", "ms-3")
        monkeypatch.setenv("BEACON_REASON", "")
        monkeypatch.delenv("BEACON_ACKNOWLEDGE", raising=False)

        import commands
        with pytest.raises(SystemExit):
            commands.cmd_milestone_done()

        assert _read_project(project_dir)["milestones"][0]["status"] == "in_progress"

    def test_acknowledge_waives(self, project_dir, monkeypatch):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [{
                "id": "ms-3", "title": "y", "status": "in_progress",
                "target_date": "", "commits": [], "entries": [],
            }],
        })
        monkeypatch.setenv("BEACON_MS_ID", "ms-3")
        monkeypatch.delenv("BEACON_REASON", raising=False)
        monkeypatch.setenv("BEACON_ACKNOWLEDGE", "1")

        import commands
        commands.cmd_milestone_done()

        ms = _read_project(project_dir)["milestones"][0]
        assert ms["status"] == "done"
        assert "acknowledged" in ms["meta"].get("done_reason", "").lower()

    def test_non_empty_records_reason(self, project_dir, monkeypatch):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [{
                "id": "ms-4", "title": "z", "status": "in_progress",
                "target_date": "", "commits": [], "entries": [],
            }],
        })
        monkeypatch.setenv("BEACON_MS_ID", "ms-4")
        monkeypatch.setenv("BEACON_REASON", "shipped via PR #42")

        import commands
        commands.cmd_milestone_done()

        ms = _read_project(project_dir)["milestones"][0]
        assert ms["status"] == "done"
        assert ms["meta"]["done_reason"] == "shipped via PR #42"


class TestMilestoneObserveReason:
    def test_unset_env_refuses(self, project_dir, monkeypatch, capsys):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [{
                "id": "ms-5", "title": "p", "status": "in_progress",
                "target_date": "", "commits": [], "entries": [],
            }],
        })
        monkeypatch.setenv("BEACON_MS_ID", "ms-5")
        monkeypatch.delenv("BEACON_REASON", raising=False)

        import commands
        with pytest.raises(SystemExit) as ei:
            commands.cmd_milestone_observe()
        assert ei.value.code == 1
        err = capsys.readouterr().err
        assert "--reason" in err
        assert "milestone observe" in err
        assert _read_project(project_dir)["milestones"][0]["status"] == "in_progress"

    def test_explicit_empty_rejected(self, project_dir, monkeypatch):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [{
                "id": "ms-6", "title": "q", "status": "in_progress",
                "target_date": "", "commits": [], "entries": [],
            }],
        })
        monkeypatch.setenv("BEACON_MS_ID", "ms-6")
        monkeypatch.setenv("BEACON_REASON", "")
        monkeypatch.delenv("BEACON_ACKNOWLEDGE", raising=False)

        import commands
        with pytest.raises(SystemExit):
            commands.cmd_milestone_observe()

        assert _read_project(project_dir)["milestones"][0]["status"] == "in_progress"

    def test_acknowledge_waives(self, project_dir, monkeypatch):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [{
                "id": "ms-6", "title": "q", "status": "in_progress",
                "target_date": "", "commits": [], "entries": [],
            }],
        })
        monkeypatch.setenv("BEACON_MS_ID", "ms-6")
        monkeypatch.delenv("BEACON_REASON", raising=False)
        monkeypatch.setenv("BEACON_ACKNOWLEDGE", "1")

        import commands
        commands.cmd_milestone_observe()

        ms = _read_project(project_dir)["milestones"][0]
        assert ms["status"] == "observing"

    def test_non_empty_records_reason(self, project_dir, monkeypatch):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [{
                "id": "ms-7", "title": "r", "status": "in_progress",
                "target_date": "", "commits": [], "entries": [],
            }],
        })
        monkeypatch.setenv("BEACON_MS_ID", "ms-7")
        monkeypatch.setenv("BEACON_REASON", "paused for upstream API freeze")

        import commands
        commands.cmd_milestone_observe()

        ms = _read_project(project_dir)["milestones"][0]
        assert ms["status"] == "observing"
        assert ms["meta"]["observing_reason"] == "paused for upstream API freeze"


class TestMilestoneObserveCompletionGate:
    def test_ai_session_bare_observe_refused(self, project_dir, monkeypatch, capsys):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [{
                "id": "ms-5", "title": "p", "status": "in_progress",
                "target_date": "", "commits": [], "entries": [],
            }],
        })
        monkeypatch.setenv("BEACON_MS_ID", "ms-5")
        monkeypatch.setenv("BEACON_REASON", "運用に回す")
        monkeypatch.setenv("BEACON_SESSION_KIND", "claude")
        monkeypatch.delenv("BEACON_TARGET_COMPLETE_USER_OVERRIDE", raising=False)
        monkeypatch.delenv("BEACON_REVIEW", raising=False)

        import commands
        with pytest.raises(SystemExit) as ei:
            commands.cmd_milestone_observe()
        assert ei.value.code == 2
        err = capsys.readouterr().err
        assert "e-4008" in err
        assert _read_project(project_dir)["milestones"][0]["status"] == "in_progress"

    def test_user_override_allows_direct_observe(self, project_dir, monkeypatch):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [{
                "id": "ms-5", "title": "p", "status": "in_progress",
                "target_date": "", "commits": [], "entries": [],
            }],
        })
        monkeypatch.setenv("BEACON_MS_ID", "ms-5")
        monkeypatch.setenv("BEACON_REASON", "運用に回す")
        monkeypatch.setenv("BEACON_SESSION_KIND", "claude")
        monkeypatch.setenv("BEACON_TARGET_COMPLETE_USER_OVERRIDE", "1")

        import commands
        commands.cmd_milestone_observe()
        assert _read_project(project_dir)["milestones"][0]["status"] == "observing"

    def test_review_routes_to_approval_gate_not_direct(self, project_dir, monkeypatch, capsys):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [{
                "id": "ms-5", "title": "p", "status": "in_progress",
                "target_date": "", "commits": [], "entries": [],
            }],
        })
        monkeypatch.setenv("BEACON_MS_ID", "ms-5")
        monkeypatch.setenv("BEACON_REASON", "運用に回す")
        monkeypatch.setenv("BEACON_SESSION_KIND", "claude")
        monkeypatch.setenv("BEACON_REVIEW", "1")

        import commands
        commands.cmd_milestone_observe()
        assert _read_project(project_dir)["milestones"][0]["status"] == "in_progress"
        out = capsys.readouterr().out
        assert "承認待ち" in out


class TestMilestoneDeleteUnchanged:
    def test_empty_reason_still_refuses(self, project_dir, monkeypatch, capsys):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [{
                "id": "ms-8", "title": "s", "status": "in_progress",
                "target_date": "", "commits": [], "entries": [],
            }],
        })
        monkeypatch.setenv("BEACON_MS_ID", "ms-8")
        monkeypatch.setenv("BEACON_REASON", "")

        import commands
        with pytest.raises(SystemExit) as ei:
            commands.cmd_milestone_delete()
        assert ei.value.code == 1
        out = capsys.readouterr().out + capsys.readouterr().err
        assert _read_project(project_dir)["milestones"][0]["status"] == "in_progress"

    def test_non_empty_proceeds(self, project_dir, monkeypatch):
        _write_project(project_dir, {
            "name": "t",
            "milestones": [{
                "id": "ms-9", "title": "t", "status": "in_progress",
                "target_date": "", "commits": [], "entries": [],
            }],
        })
        monkeypatch.setenv("BEACON_MS_ID", "ms-9")
        monkeypatch.setenv("BEACON_REASON", "scope-out: merged into ms-10")

        import commands
        commands.cmd_milestone_delete()

        ms = _read_project(project_dir)["milestones"][0]
        assert ms["status"] == "cancelled"
