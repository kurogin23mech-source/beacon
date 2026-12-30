import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import commands
import cmd_trigger
import commands_shared
import cmd_pr


def test_pr_number_from_url_parses_github_pr():
    assert cmd_pr._pr_number_from_url("https://github.com/o/r/pull/477") == "477"
    assert cmd_pr._pr_number_from_url("https://github.com/o/r/pull/1?x=1") == "1"
    assert cmd_pr._pr_number_from_url("") == ""
    assert cmd_pr._pr_number_from_url("https://github.com/o/r/issues/5") == ""


def test_fire_writes_ax_review_due_trigger(tmp_path, monkeypatch):
    tdir = tmp_path / "triggers"
    monkeypatch.setattr(commands_shared, "_get_triggers_dir", lambda: str(tdir))
    monkeypatch.setattr(commands, "_get_triggers_dir", lambda: str(tdir))
    commands._fire_ax_review_due_trigger("477", "fix: something", "https://github.com/o/r/pull/477")
    path = tdir / "ax-review-due-477.json"
    assert path.exists()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["kind"] == "ax-review-due"
    assert data["pr_number"] == "477"
    assert data["review"] == "ax"
    assert "--type ax --pr 477" in data["message"]


def test_fire_is_noop_without_pr_number(tmp_path, monkeypatch):
    tdir = tmp_path / "triggers"
    monkeypatch.setattr(commands_shared, "_get_triggers_dir", lambda: str(tdir))
    monkeypatch.setattr(commands, "_get_triggers_dir", lambda: str(tdir))
    commands._fire_ax_review_due_trigger("", "t", "not-a-pr-url")
    assert not (tdir / "ax-review-due-.json").exists()


def test_clear_removes_ax_review_due_trigger(tmp_path, monkeypatch):
    tdir = tmp_path / "triggers"
    monkeypatch.setattr(commands_shared, "_get_triggers_dir", lambda: str(tdir))
    monkeypatch.setattr(commands, "_get_triggers_dir", lambda: str(tdir))
    commands._fire_ax_review_due_trigger("500", "t", "https://github.com/o/r/pull/500")
    assert (tdir / "ax-review-due-500.json").exists()
    commands._clear_ax_review_due_trigger("500")
    assert not (tdir / "ax-review-due-500.json").exists()
    commands._clear_ax_review_due_trigger("500")
    commands._clear_ax_review_due_trigger("")


def test_trigger_check_surfaces_ax_review_due(tmp_path, monkeypatch, capsys):
    tdir = tmp_path / "triggers"
    monkeypatch.setattr(commands_shared, "_get_triggers_dir", lambda: str(tdir))
    monkeypatch.setattr(commands, "_get_triggers_dir", lambda: str(tdir))
    monkeypatch.setattr(cmd_trigger, "_get_triggers_dir", lambda: str(tdir))
    monkeypatch.setattr(commands, "_maybe_auto_tick", lambda: None)
    monkeypatch.setattr(cmd_trigger, "_maybe_auto_tick", lambda: None)
    commands._fire_ax_review_due_trigger("42", "feat: x", "https://github.com/o/r/pull/42")
    commands.cmd_trigger_check()
    out = capsys.readouterr().out
    payload = json.loads(out)
    kinds = [t.get("kind") for t in payload]
    assert "ax-review-due" in kinds
