from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import cmd_note


def _write_local(beacon_dir, *notes):
    (beacon_dir / "session_notes.jsonl").write_text(
        "".join(json.dumps(n, ensure_ascii=False) + "\n" for n in notes),
        encoding="utf-8",
    )


MINE = {"ts": "2026-09-29T10:00:00+0900", "text": "mine", "session_id": "sv-child"}
PARENT = {"ts": "2026-09-29T09:00:00+0900", "text": "parent handoff",
          "session_id": "sv-parent"}


@pytest.fixture(autouse=True)
def _read_the_whole_store(monkeypatch):
    monkeypatch.setenv("BEACON_NOTE_LIST_ALL", "1")


@pytest.fixture
def local_only(tmp_path, monkeypatch):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir()
    (beacon_dir / "project.json").write_text(json.dumps({"name": "t", "milestones": []}))
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(beacon_dir / "project.json"))
    monkeypatch.delenv("BEACON_JSON", raising=False)
    return beacon_dir


def _stub_cloud(monkeypatch, notes, error=""):
    calls = []

    def _fake(project_id):
        calls.append(project_id)
        return list(notes), error

    monkeypatch.setattr(cmd_note, "_fetch_cloud_notes", _fake)
    return calls


def test_local_mode_does_not_call_cloud(local_only, monkeypatch, capsys):
    _write_local(local_only, MINE)
    calls = _stub_cloud(monkeypatch, [PARENT])
    cmd_note.cmd_note_list()
    out = capsys.readouterr()
    assert calls == [], "local mode reached for cloud notes"
    assert "mine" in out.out
    assert "parent handoff" not in out.out
    assert out.err == ""


def test_cloud_mode_surfaces_parent_note(fake_cloud_config, monkeypatch, capsys):
    _write_local(fake_cloud_config, MINE)
    _stub_cloud(monkeypatch, [PARENT, MINE])
    monkeypatch.delenv("BEACON_JSON", raising=False)
    cmd_note.cmd_note_list()
    out = capsys.readouterr().out
    assert "parent handoff" in out, out
    assert "(他セッション)" in out, "parent's note was not marked as another session's"


def test_same_note_in_both_stores_is_not_duplicated(fake_cloud_config, monkeypatch, capsys):
    _write_local(fake_cloud_config, MINE)
    _stub_cloud(monkeypatch, [MINE])
    monkeypatch.setenv("BEACON_JSON", "1")
    cmd_note.cmd_note_list()
    notes = json.loads(capsys.readouterr().out)
    assert len(notes) == 1, notes
    assert notes[0]["origin"] == "both", notes


def test_json_origin_tags_each_note(fake_cloud_config, monkeypatch, capsys):
    _write_local(fake_cloud_config, MINE)
    _stub_cloud(monkeypatch, [PARENT])
    monkeypatch.setenv("BEACON_JSON", "1")
    cmd_note.cmd_note_list()
    notes = json.loads(capsys.readouterr().out)
    by_text = {n["text"]: n["origin"] for n in notes}
    assert by_text == {"mine": "local", "parent handoff": "cloud"}, by_text


def test_merged_notes_are_time_ordered(fake_cloud_config, monkeypatch, capsys):
    _write_local(fake_cloud_config, MINE)
    _stub_cloud(monkeypatch, [PARENT])
    monkeypatch.setenv("BEACON_JSON", "1")
    cmd_note.cmd_note_list()
    notes = json.loads(capsys.readouterr().out)
    assert [n["text"] for n in notes] == ["parent handoff", "mine"]


def test_empty_local_says_notes_are_from_elsewhere(fake_cloud_config, monkeypatch, capsys):
    _stub_cloud(monkeypatch, [PARENT])
    monkeypatch.delenv("BEACON_JSON", raising=False)
    cmd_note.cmd_note_list()
    out = capsys.readouterr().out
    assert "この作業フォルダのメモはありません" in out, out
    assert "parent handoff" in out


def test_cloud_failure_is_surfaced_not_rendered_as_empty(fake_cloud_config, monkeypatch, capsys):
    _stub_cloud(monkeypatch, [], error="ConnectionError: boom")
    monkeypatch.delenv("BEACON_JSON", raising=False)
    cmd_note.cmd_note_list()
    out = capsys.readouterr()
    assert "cloud のメモを取得できませんでした" in out.err, out.err
    assert "存在しない、とは判断できません" in out.err, out.err


def test_cloud_failure_warns_even_in_json_mode(fake_cloud_config, monkeypatch, capsys):
    _write_local(fake_cloud_config, MINE)
    _stub_cloud(monkeypatch, [], error="HTTPError: 500")
    monkeypatch.setenv("BEACON_JSON", "1")
    cmd_note.cmd_note_list()
    out = capsys.readouterr()
    assert json.loads(out.out) == [dict(MINE, origin="local")]
    assert "取得できませんでした" in out.err


def test_genuinely_empty_both_stores_is_stated_as_such(fake_cloud_config, monkeypatch, capsys):
    _stub_cloud(monkeypatch, [])
    monkeypatch.delenv("BEACON_JSON", raising=False)
    cmd_note.cmd_note_list()
    out = capsys.readouterr().out
    assert "cloud も空です" in out, out


class _RaisingClient:
    def __init__(self, exc):
        self._exc = exc

    def list_notes(self, project_id):
        raise self._exc


def test_a_raising_client_becomes_a_non_empty_error(fake_cloud_config, monkeypatch):
    monkeypatch.setattr(cmd_note, "_note_api_client",
                        lambda: (_RaisingClient(RuntimeError("boom")), ""))
    notes, error = cmd_note._fetch_cloud_notes("proj-1")
    assert notes == []
    assert error, "an exception was swallowed into an empty error string"
    assert "RuntimeError" in error and "boom" in error, error


def test_a_genuinely_empty_cloud_keeps_the_error_empty(fake_cloud_config, monkeypatch):
    class _EmptyClient:
        def list_notes(self, project_id):
            return []

    monkeypatch.setattr(cmd_note, "_note_api_client",
                        lambda: (_EmptyClient(), ""))
    assert cmd_note._fetch_cloud_notes("proj-1") == ([], "")


def test_note_key_joins_on_ts_text_session():
    assert cmd_note._note_key(MINE) == cmd_note._note_key(dict(MINE))
    assert cmd_note._note_key(MINE) != cmd_note._note_key(PARENT)
    assert cmd_note._note_key(MINE) != cmd_note._note_key(
        dict(MINE, session_id="sv-other"))


def test_local_read_tolerates_corrupt_lines(local_only):
    (local_only / "session_notes.jsonl").write_text(
        json.dumps(MINE) + "\n{broken\n" + json.dumps(PARENT) + "\n", encoding="utf-8")
    got = cmd_note._read_local_notes(str(local_only / "session_notes.jsonl"))
    assert [n["text"] for n in got] == ["mine", "parent handoff"]
