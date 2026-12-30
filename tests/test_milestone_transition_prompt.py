import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import commands
import cmd_milestone
import core


@pytest.fixture
def project_dir(tmp_path, monkeypatch):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(
        '{"name": "test", "milestones": [{"id": "ms-1", "title": "Sample", '
        '"status": "done", "progress": 100, "target_date": "", "entries": [], '
        '"commits": []}], "operations": []}'
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BEACON_DESCRIPTION", "follow-up task")
    monkeypatch.setenv("BEACON_MS_ID", "ms-1")
    monkeypatch.setenv("BEACON_TYPE", "task")
    monkeypatch.setenv("BEACON_ALLOW_UNTRIAGED", "1")
    monkeypatch.setenv("BEACON_SESSION_KIND", "ai")
    return tmp_path


class TestDoneMSReopenPrompt:
    def test_non_interactive_warns_and_proceeds(
        self, project_dir, monkeypatch, capsys
    ):
        monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
        commands.cmd_task_add()
        captured = capsys.readouterr()
        assert "[ms-81 re-open warning]" in captured.err
        assert "Re-open with" in captured.err
        assert "Added task" in captured.out

    def test_interactive_abort_default(self, project_dir, monkeypatch, capsys):
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
        monkeypatch.setattr("builtins.input", lambda _prompt: "")
        with pytest.raises(SystemExit):
            commands.cmd_task_add()
        assert "aborted" in capsys.readouterr().err

    def test_interactive_observe_reopens(
        self, project_dir, monkeypatch, capsys
    ):
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
        monkeypatch.setattr("builtins.input", lambda _prompt: "o")
        commands.cmd_task_add()
        data = commands.load_project()
        ms = next(m for m in data["milestones"] if m["id"] == "ms-1")
        assert ms["status"] == "observing"
        err = capsys.readouterr().err
        assert "re-opened ms-1 as observing" in err

    def test_interactive_active_reopens(
        self, project_dir, monkeypatch, capsys
    ):
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
        monkeypatch.setattr("builtins.input", lambda _prompt: "a")
        monkeypatch.setenv("BEACON_NO_BRANCH", "1")
        monkeypatch.setenv("BEACON_NO_ASSIGNEE", "1")
        commands.cmd_task_add()
        data = commands.load_project()
        ms = next(m for m in data["milestones"] if m["id"] == "ms-1")
        assert ms["status"] == "in_progress"

    def test_interactive_skip_adds_without_reopen(
        self, project_dir, monkeypatch, capsys
    ):
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
        monkeypatch.setattr("builtins.input", lambda _prompt: "s")
        commands.cmd_task_add()
        data = commands.load_project()
        ms = next(m for m in data["milestones"] if m["id"] == "ms-1")
        assert ms["status"] == "done"


class TestLeftoverWorktreePrompt:
    def test_no_worktree_no_warning(self, project_dir, monkeypatch, capsys):
        cmd_milestone._prompt_close_leftover_worktree("ms-1", "done")
        assert capsys.readouterr().err == ""

    def test_leftover_worktree_emits_warning(
        self, project_dir, monkeypatch, capsys
    ):
        import branch as _branch
        ms_title = "Sample"
        branch_name = _branch.ms_branch_name("ms-1", ms_title)
        worktree_dir = project_dir / ".worktrees" / branch_name
        worktree_dir.mkdir(parents=True)
        monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
        cmd_milestone._prompt_close_leftover_worktree("ms-1", "done")
        err = capsys.readouterr().err
        assert "[ms-81 transition prompt]" in err
        assert str(worktree_dir) in err or branch_name in err
        assert "non-interactive" in err

    def test_unknown_ms_silent(self, project_dir, capsys):
        cmd_milestone._prompt_close_leftover_worktree("ms-99", "done")
        assert capsys.readouterr().err == ""
