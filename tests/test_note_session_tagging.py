from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands
import cmd_note
import session


@pytest.fixture
def project_dir(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        beacon_dir = Path(tmp) / ".beacon"
        beacon_dir.mkdir()
        (beacon_dir / "agent.json").write_text(
            json.dumps({"name": "test-agent"}), encoding="utf-8"
        )
        (beacon_dir / "project.json").write_text(
            json.dumps({"name": "t", "milestones": []}), encoding="utf-8"
        )
        monkeypatch.chdir(tmp)
        monkeypatch.delenv("BEACON_NOTE_TEXT", raising=False)
        monkeypatch.delenv("BEACON_NOTE_CONTEXT", raising=False)
        monkeypatch.delenv("BEACON_CLOUD", raising=False)
        try:
            yield Path(tmp)
        finally:
            os.chdir(tempfile.gettempdir())


def _read_notes(project_dir: Path) -> list[dict]:
    path = project_dir / ".beacon" / "session_notes.jsonl"
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_note_add_writes_session_id(project_dir, monkeypatch, capsys):
    monkeypatch.setenv("BEACON_NOTE_TEXT", "first note")
    commands.cmd_note_add()
    notes = _read_notes(project_dir)
    assert len(notes) == 1
    assert notes[0]["text"] == "first note"
    assert notes[0]["session_id"]
    assert notes[0]["session_id"] == session.get_session_id()


def test_note_add_with_context_preserves_both_fields(project_dir, monkeypatch):
    monkeypatch.setenv("BEACON_NOTE_TEXT", "with context")
    monkeypatch.setenv("BEACON_NOTE_CONTEXT", "design-decision")
    commands.cmd_note_add()
    note = _read_notes(project_dir)[0]
    assert note["context"] == "design-decision"
    assert note["session_id"]


def test_note_add_omits_session_id_when_resolver_returns_empty(project_dir, monkeypatch):
    monkeypatch.setattr(cmd_note, "_resolve_session_id", lambda: "")
    monkeypatch.setenv("BEACON_NOTE_TEXT", "no session")
    commands.cmd_note_add()
    note = _read_notes(project_dir)[0]
    assert "session_id" not in note


def test_note_add_multiple_notes_share_session_id(project_dir, monkeypatch):
    monkeypatch.setenv("BEACON_NOTE_TEXT", "one")
    commands.cmd_note_add()
    monkeypatch.setenv("BEACON_NOTE_TEXT", "two")
    commands.cmd_note_add()
    notes = _read_notes(project_dir)
    assert len(notes) == 2
    assert notes[0]["session_id"] == notes[1]["session_id"]


def test_note_add_swallows_session_module_failure(project_dir, monkeypatch):
    def _boom():
        raise RuntimeError("simulated session module failure")
    monkeypatch.setattr(session, "get_session_id", _boom)
    monkeypatch.setenv("BEACON_NOTE_TEXT", "still recorded")
    commands.cmd_note_add()
    note = _read_notes(project_dir)[0]
    assert note["text"] == "still recorded"
    assert "session_id" not in note


def _write_project(project_dir: Path, milestones: list) -> None:
    (project_dir / ".beacon" / "project.json").write_text(
        json.dumps({"name": "t", "milestones": milestones}), encoding="utf-8")


def test_note_add_attributes_to_active_target(project_dir, monkeypatch):
    _write_project(project_dir, [
        {"id": "ms-1", "status": "done"},
        {"id": "ms-2", "status": "in_progress"},
    ])
    monkeypatch.setenv("BEACON_NOTE_TEXT", "mid-session thought")
    commands.cmd_note_add()
    note = _read_notes(project_dir)[0]
    assert note["target_ids"] == ["ms-2"]
    assert note["target_id"] == "ms-2"


def test_note_add_attributes_to_fork_target(project_dir, monkeypatch):
    _write_project(project_dir, [{"id": "ms-9", "status": "todo"}])
    (project_dir / ".beacon" / "fork.json").write_text(
        json.dumps({"target_ms_id": "ms-9", "child_branch": "x"}), encoding="utf-8")
    monkeypatch.setenv("BEACON_NOTE_TEXT", "fork note")
    commands.cmd_note_add()
    note = _read_notes(project_dir)[0]
    assert note["target_ids"] == ["ms-9"]


def test_note_add_no_target_when_none_active_no_fork(project_dir, monkeypatch):
    _write_project(project_dir, [{"id": "ms-1", "status": "done"}])
    monkeypatch.setenv("BEACON_NOTE_TEXT", "unattributed")
    commands.cmd_note_add()
    note = _read_notes(project_dir)[0]
    assert "target_ids" not in note
    assert "target_id" not in note


def test_note_add_swallows_attribution_failure(project_dir, monkeypatch):
    monkeypatch.setattr(cmd_note, "resolve_worked_target_ids",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setenv("BEACON_NOTE_TEXT", "still recorded")
    commands.cmd_note_add()
    note = _read_notes(project_dir)[0]
    assert note["text"] == "still recorded"
    assert "target_ids" not in note
