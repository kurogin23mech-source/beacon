import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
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
                "progress": 0,
                "target_date": "",
                "entries": [],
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
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("BEACON_HOME", str(tmp_path / ".beacon_home"))
    return tmp_path


def _load(pd):
    return json.loads((pd / ".beacon" / "project.json").read_text())


class TestHumanUntriagedBypassRefusedHelper:
    def test_human_plus_untriaged_is_refused(self, monkeypatch):
        monkeypatch.setenv("BEACON_ALLOW_UNTRIAGED", "1")
        monkeypatch.setenv("BEACON_SESSION_KIND", "human")
        assert commands._human_untriaged_bypass_refused() is True

    def test_machine_session_untriaged_is_allowed(self, monkeypatch):
        monkeypatch.setenv("BEACON_ALLOW_UNTRIAGED", "1")
        monkeypatch.delenv("BEACON_SESSION_KIND", raising=False)
        assert commands._human_untriaged_bypass_refused() is False

    def test_explicit_ai_session_untriaged_is_allowed(self, monkeypatch):
        monkeypatch.setenv("BEACON_ALLOW_UNTRIAGED", "1")
        monkeypatch.setenv("BEACON_SESSION_KIND", "ai")
        assert commands._human_untriaged_bypass_refused() is False

    def test_human_without_untriaged_is_not_refused(self, monkeypatch):
        monkeypatch.delenv("BEACON_ALLOW_UNTRIAGED", raising=False)
        monkeypatch.setenv("BEACON_SESSION_KIND", "human")
        assert commands._human_untriaged_bypass_refused() is False

    def test_human_is_case_insensitive(self, monkeypatch):
        monkeypatch.setenv("BEACON_ALLOW_UNTRIAGED", "1")
        monkeypatch.setenv("BEACON_SESSION_KIND", "Human")
        assert commands._human_untriaged_bypass_refused() is True

    def _set_isatty(self, monkeypatch, value):
        import types
        monkeypatch.setattr(commands.sys, "stdin",
                            types.SimpleNamespace(isatty=lambda: value))

    def test_undeclared_interactive_terminal_is_refused(self, monkeypatch):
        monkeypatch.delenv("BEACON_SESSION_KIND", raising=False)
        monkeypatch.setenv("BEACON_ALLOW_UNTRIAGED", "1")
        self._set_isatty(monkeypatch, True)
        assert commands._human_untriaged_bypass_refused() is True

    def test_undeclared_non_interactive_is_allowed(self, monkeypatch):
        monkeypatch.delenv("BEACON_SESSION_KIND", raising=False)
        monkeypatch.setenv("BEACON_ALLOW_UNTRIAGED", "1")
        self._set_isatty(monkeypatch, False)
        assert commands._human_untriaged_bypass_refused() is False

    def test_explicit_ai_overrides_interactive_tty(self, monkeypatch):
        monkeypatch.setenv("BEACON_SESSION_KIND", "ai")
        monkeypatch.setenv("BEACON_ALLOW_UNTRIAGED", "1")
        self._set_isatty(monkeypatch, True)
        assert commands._human_untriaged_bypass_refused() is False

    def test_no_bypass_attempt_is_never_refused_even_on_tty(self, monkeypatch):
        monkeypatch.delenv("BEACON_SESSION_KIND", raising=False)
        monkeypatch.delenv("BEACON_ALLOW_UNTRIAGED", raising=False)
        self._set_isatty(monkeypatch, True)
        assert commands._human_untriaged_bypass_refused() is False


class TestCmdTaskAddHumanGate:
    def test_human_untriaged_rejected(self, project_dir, monkeypatch, capsys):
        monkeypatch.setenv("BEACON_SESSION_KIND", "human")
        monkeypatch.setenv("BEACON_ALLOW_UNTRIAGED", "1")
        monkeypatch.setenv("BEACON_DESCRIPTION", "sneaky task")
        monkeypatch.setenv("BEACON_MS_ID", "ms-1")
        with pytest.raises(SystemExit) as exc:
            commands.cmd_task_add()
        assert exc.value.code == 1
        err = capsys.readouterr().err
        assert "machine-only" in err
        assert "Priority is required" in err
        assert _load(project_dir)["milestones"][0]["entries"] == []

    def test_human_export_of_env_also_rejected(
        self, project_dir, monkeypatch, capsys
    ):
        monkeypatch.setenv("BEACON_SESSION_KIND", "human")
        monkeypatch.setenv("BEACON_ALLOW_UNTRIAGED", "1")
        monkeypatch.setenv("BEACON_DESCRIPTION", "env-export task")
        monkeypatch.setenv("BEACON_MS_ID", "ms-1")
        with pytest.raises(SystemExit) as exc:
            commands.cmd_task_add()
        assert exc.value.code == 1
        assert _load(project_dir)["milestones"][0]["entries"] == []

    def test_machine_untriaged_still_creates_task(
        self, project_dir, monkeypatch
    ):
        monkeypatch.delenv("BEACON_SESSION_KIND", raising=False)
        monkeypatch.setenv("BEACON_ALLOW_UNTRIAGED", "1")
        monkeypatch.setenv("BEACON_DESCRIPTION", "machine task")
        monkeypatch.setenv("BEACON_MS_ID", "ms-1")
        commands.cmd_task_add()
        entries = _load(project_dir)["milestones"][0]["entries"]
        assert len(entries) == 1
        assert entries[0]["meta"]["priority"] == core.UNTRIAGED_PRIORITY

    def test_human_with_real_priority_still_works(
        self, project_dir, monkeypatch
    ):
        monkeypatch.setenv("BEACON_SESSION_KIND", "human")
        monkeypatch.setenv("BEACON_DESCRIPTION", "real task")
        monkeypatch.setenv("BEACON_MS_ID", "ms-1")
        monkeypatch.setenv("BEACON_PRIORITY", "high")
        commands.cmd_task_add()
        entries = _load(project_dir)["milestones"][0]["entries"]
        assert len(entries) == 1
        assert entries[0]["meta"]["priority"] == "high"


class TestCmdMilestoneAddHumanGate:
    def test_human_untriaged_rejected(self, project_dir, monkeypatch, capsys):
        monkeypatch.setenv("BEACON_SESSION_KIND", "human")
        monkeypatch.setenv("BEACON_ALLOW_UNTRIAGED", "1")
        monkeypatch.setenv("BEACON_TITLE", "sneaky MS")
        before = len(_load(project_dir)["milestones"])
        with pytest.raises(SystemExit) as exc:
            commands.cmd_milestone_add()
        assert exc.value.code == 1
        err = capsys.readouterr().err
        assert "machine-only" in err
        assert "Priority is required" in err
        assert len(_load(project_dir)["milestones"]) == before

    def test_machine_untriaged_still_creates_milestone(
        self, project_dir, monkeypatch
    ):
        monkeypatch.delenv("BEACON_SESSION_KIND", raising=False)
        monkeypatch.setenv("BEACON_ALLOW_UNTRIAGED", "1")
        monkeypatch.setenv("BEACON_TITLE", "machine MS")
        commands.cmd_milestone_add()
        ms = next(
            m for m in _load(project_dir)["milestones"] if m["title"] == "machine MS"
        )
        assert ms["priority"] == core.UNTRIAGED_PRIORITY

    def test_human_with_real_priority_still_works(
        self, project_dir, monkeypatch
    ):
        monkeypatch.setenv("BEACON_SESSION_KIND", "human")
        monkeypatch.setenv("BEACON_TITLE", "real MS")
        monkeypatch.setenv("BEACON_PRIORITY", "medium")
        commands.cmd_milestone_add()
        ms = next(
            m for m in _load(project_dir)["milestones"] if m["title"] == "real MS"
        )
        assert ms["priority"] == "medium"


class TestCoreMachineCapabilityUntouched:
    def test_core_task_add_untriaged_unaffected_by_session_kind(
        self, monkeypatch
    ):
        monkeypatch.setenv("BEACON_SESSION_KIND", "human")
        data = {
            "name": "t",
            "milestones": [
                {"id": "ms-1", "status": "in_progress", "entries": []}
            ],
        }
        core.task_add(data, "ms-1", "T", allow_untriaged=True)
        meta = data["milestones"][0]["entries"][0]["meta"]
        assert meta["priority"] == core.UNTRIAGED_PRIORITY

    def test_core_issue_import_untriaged_unaffected(self, monkeypatch):
        monkeypatch.setenv("BEACON_SESSION_KIND", "human")
        data = {
            "name": "t",
            "milestones": [
                {"id": "ms-1", "status": "in_progress", "entries": []}
            ],
        }
        core.issue_import(
            data, ms_id="ms-1", number=7, url="http://x",
            title="Fix", body="b",
        )
        entry = data["milestones"][0]["entries"][0]
        assert entry["meta"]["priority"] == core.UNTRIAGED_PRIORITY
