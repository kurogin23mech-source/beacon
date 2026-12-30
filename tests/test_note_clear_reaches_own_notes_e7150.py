from __future__ import annotations

import itertools
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

import cmd_note
import session as S

SID = "852017d9-bdb9-4b72-b432-b66d2e06cc79"


class _TupleMintingServer:
    def __init__(self):
        self.rows: dict[str, str] = {}
        self.heartbeats = 0

    def me_upsert_machine(self, *a, **k):
        return {"machine_id": "mc-test"}

    def me_heartbeat(self, project_id, machine_id, parent_pid, **k):
        self.heartbeats += 1
        key = "%s_%s" % (machine_id, parent_pid)
        minted = key not in self.rows
        if minted:
            self.rows[key] = "sv-%s-%04d" % (machine_id, len(self.rows) + 1)
        return {"session_id": self.rows[key], "minted": minted}


@pytest.fixture
def store(tmp_path, monkeypatch):
    beacon = tmp_path / ".beacon"
    beacon.mkdir()
    (beacon / "project.json").write_text('{"name":"t","milestones":[]}', encoding="utf-8")
    (beacon / "cloud.json").write_text(
        json.dumps({"project_id": "proj-1", "api_url": "https://api.test"}),
        encoding="utf-8")
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(beacon / "project.json"))
    monkeypatch.setenv(S.ENV_USE_CLOUD_FIRST, "1")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    for var in ("BEACON_JSON", "BEACON_NOTE_LIST_ALL", "BEACON_NOTE_LIST_LIMIT",
                "BEACON_NOTE_LIST_SINCE_DAYS", "BEACON_NOTE_CLEAR_ALL"):
        monkeypatch.delenv(var, raising=False)

    monkeypatch.delenv(S.ENV_PARENT_PID, raising=False)
    monkeypatch.setenv(S.ENV_SESSION_ID, SID)
    monkeypatch.setattr(S.os, "getppid", lambda c=itertools.count(50000): next(c))
    monkeypatch.setattr(S, "read_bridge_session", lambda: {})
    monkeypatch.setattr(S, "read_codex_session_pointer", lambda: "")
    server = _TupleMintingServer()
    import commands as _commands
    monkeypatch.setattr(_commands, "_get_api_client", lambda: (server, {}))
    monkeypatch.setattr(S, "_read_machine_cache",
                        lambda: {"machine_id": "mc-test",
                                 "fingerprint": S._agent.get_actor().get("machine")})
    monkeypatch.setattr(cmd_note, "_cloud_project_id", lambda: "")
    monkeypatch.setattr(cmd_note, "resolve_worked_target_ids", lambda *a, **k: [])
    monkeypatch.setattr(cmd_note, "load_project",
                        lambda *a, **k: {"name": "t", "milestones": []})

    path = beacon / "session_notes.jsonl"
    return type("Store", (), {"path": path, "server": server})()


def _read(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in
            path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _write_note(monkeypatch, text):
    monkeypatch.setenv("BEACON_NOTE_TEXT", text)
    monkeypatch.setenv("BEACON_NOTE_CONTEXT", "")
    cmd_note.cmd_note_add()


def test_two_resolutions_in_one_session_agree(store):
    at_write = S.resolve_active_session_id()
    at_clear = S.resolve_active_session_id()
    assert at_write and at_write == at_clear


def test_notes_written_in_one_session_share_one_id(store, monkeypatch):
    for i in range(3):
        _write_note(monkeypatch, "note %d" % i)
    ids = {n.get("session_id") for n in _read(store.path)}
    assert len(ids) == 1, ids
    assert ids != {None}


def test_server_sees_one_session_not_one_per_call(store, monkeypatch):
    for i in range(4):
        _write_note(monkeypatch, "note %d" % i)
    assert len(store.server.rows) == 1, store.server.rows


def test_clear_removes_exactly_this_sessions_notes(store, monkeypatch):
    for i in range(2):
        _write_note(monkeypatch, "mine %d" % i)
    rows = _read(store.path)
    rows.append({"ts": "zzz", "text": "someone else", "session_id": "sv-OTHER"})
    store.path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8")

    monkeypatch.setenv("BEACON_NOTE_CLEAR_YES", "1")
    cmd_note.cmd_note_clear()

    assert [n["text"] for n in _read(store.path)] == ["someone else"]


def test_session_end_leaves_this_session_with_zero_notes(store, monkeypatch):
    for i in range(4):
        _write_note(monkeypatch, "n%d" % i)
    written = _read(store.path)
    ids_at_write = {(n.get("session_id") or "") for n in written}
    assert written, "前提: メモが書かれている"

    monkeypatch.setenv("BEACON_NOTE_CLEAR_YES", "1")
    cmd_note.cmd_note_clear()

    left = _read(store.path)
    survivors = [n for n in left
                 if (n.get("session_id") or "") in ids_at_write]
    assert survivors == [], (
        "session-end 後に自分のメモが残っている "
        "(書き込み時の id=%s / 残存=%d 件)" % (ids_at_write, len(survivors)))


def test_backup_is_written_so_the_clear_is_recoverable(store, monkeypatch):
    _write_note(monkeypatch, "recoverable")
    monkeypatch.setenv("BEACON_NOTE_CLEAR_YES", "1")
    cmd_note.cmd_note_clear()

    backup = pathlib.Path(str(store.path) + ".bak")
    assert backup.exists()
    assert "recoverable" in backup.read_text(encoding="utf-8")
