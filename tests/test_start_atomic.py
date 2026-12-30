import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import commands
import cmd_milestone
import core


def _project():
    return {
        "name": "test",
        "milestones": [
            {
                "id": "ms-1", "title": "Sample MS", "status": "todo",
                "progress": 0, "target_date": "",
                "entries": [], "commits": [],
            }
        ],
    }


class TestProjectTypeDetection:
    def test_is_git_project_true_when_dot_git_exists(self, tmp_path, monkeypatch):
        (tmp_path / ".git").mkdir()
        monkeypatch.chdir(tmp_path)
        assert cmd_milestone._is_git_project() is True

    def test_is_git_project_false_in_plain_dir(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("BEACON_ROOT", raising=False)
        import subprocess as _sp

        def _fake_run(*args, **kwargs):
            raise FileNotFoundError()

        monkeypatch.setattr(_sp, "run", _fake_run)
        assert cmd_milestone._is_git_project() is False


class TestMilestoneStartAtomic:
    def test_core_milestone_start_flips_status(self):
        data = _project()
        ms = core.milestone_start(data, "ms-1")
        assert ms["status"] == "in_progress"

    def test_core_milestone_start_not_found_raises(self):
        data = _project()
        with pytest.raises(ValueError, match="not found"):
            core.milestone_start(data, "ms-99")

    def test_assignee_add_idempotent(self):
        data = _project()
        core.milestone_start(data, "ms-1")
        _ms1, added1 = core.milestone_assignee_add(data, "ms-1", "alice")
        _ms2, added2 = core.milestone_assignee_add(data, "ms-1", "alice")
        assert added1 is True
        assert added2 is False


class TestNonGitProjectDegrade:
    def test_cmd_milestone_start_in_non_git_does_not_raise(
        self, tmp_path, monkeypatch, capsys
    ):
        (tmp_path / ".beacon").mkdir()
        (tmp_path / ".beacon" / "project.json").write_text(
            '{"name": "test", "milestones": [{"id": "ms-1", "title": "Sample", '
            '"status": "todo", "progress": 0, "target_date": "", "entries": [], '
            '"commits": []}], "operations": []}'
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("BEACON_MS_ID", "ms-1")
        monkeypatch.setenv("BEACON_NO_ASSIGNEE", "1")

        monkeypatch.setattr(cmd_milestone, "_is_git_project", lambda: False)

        commands.cmd_milestone_start()
        out = capsys.readouterr().out
        assert "non-git project" in out
        assert "worktree step skipped" in out
