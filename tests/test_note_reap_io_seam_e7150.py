from __future__ import annotations

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

import cmd_note
import note_reap
import session as S

ORPHAN = {"ts": "2026-10-01T00:00:00+00:00", "text": "orphan",
          "session_id": "sv-DEAD"}
MINE = {"ts": "2026-10-25T00:00:00+00:00", "text": "mine",
        "session_id": "sv-ME"}


@pytest.fixture
def project(tmp_path, monkeypatch):
    beacon = tmp_path / ".beacon"
    beacon.mkdir()
    (beacon / "project.json").write_text('{"name":"t","milestones":[]}',
                                         encoding="utf-8")
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(beacon / "project.json"))
    monkeypatch.chdir(tmp_path)
    for var in ("BEACON_NOTE_REAP_YES", "BEACON_NOTE_REAP_UNTAGGED",
                "BEACON_NOTE_REAP_SINCE_MIN", "BEACON_JSON"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(cmd_note, "_resolve_session_id", lambda: "sv-ME")
    monkeypatch.setattr(S, "read_session", lambda: {"session_id": "sv-ME"})
    monkeypatch.setattr(S, "read_all_bridge_claims", lambda: [])
    notes = beacon / "session_notes.jsonl"
    notes.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in (ORPHAN, MINE)),
        encoding="utf-8")
    return beacon


class _FakeClient:
    def __init__(self, live_sids=(), notes=None):
        self.live_sids = list(live_sids)
        self.notes = list(notes or [])
        self.session_query = {}

    def list_sessions(self, project_id, **kw):
        self.session_query.update(kw)
        return [{"session_id": sid} for sid in self.live_sids]

    def list_notes(self, project_id):
        return list(self.notes)

    def add_note(self, project_id, note):
        self.notes.append(note)

    def clear_notes(self, project_id):
        self.notes = []


def _go_cloud(beacon, project_id="proj-1"):
    (beacon / "cloud.json").write_text(
        json.dumps({"api_url": "https://api.test", "project_id": project_id}),
        encoding="utf-8")


def _read(beacon):
    p = beacon / "session_notes.jsonl"
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def test_cloud_mode_is_detected_from_the_project(project):
    assert cmd_note._collect_live_session_ids(5)["cloud_mode"] is False

    _go_cloud(project)
    assert cmd_note._collect_live_session_ids(5)["cloud_mode"] is True


def test_cloud_mode_abort_is_reached_end_to_end(project, monkeypatch):
    _go_cloud(project)
    monkeypatch.setattr(cmd_note, "_note_api_client",
                        lambda: (None, "connection refused"))
    monkeypatch.setenv("BEACON_NOTE_REAP_YES", "1")

    with pytest.raises(SystemExit) as exc:
        cmd_note.cmd_note_reap()
    assert exc.value.code == 1
    assert len(_read(project)) == 2, "中止したのにメモが消えている"
    assert not (project / "session_notes.jsonl.bak").exists(), \
        "中止したのに退避を取っている (退避が取れたら消す設計なので危険)"


def test_unwritable_backup_aborts_the_reap_end_to_end(project, monkeypatch):
    _go_cloud(project)
    client = _FakeClient(live_sids=["sv-ME"], notes=[ORPHAN, MINE])
    monkeypatch.setattr(cmd_note, "_note_api_client", lambda: (client, ""))

    def _boom(local, cloud, project_id):
        raise OSError("no space left on device")

    monkeypatch.setattr(cmd_note, "_clear_backup_desc", _boom)
    monkeypatch.setenv("BEACON_NOTE_REAP_YES", "1")

    with pytest.raises(SystemExit) as exc:
        cmd_note.cmd_note_reap()
    assert exc.value.code == 1
    assert len(_read(project)) == 2, "退避が取れていないのに local を消している"
    assert {n["text"] for n in client.notes} == {"orphan", "mine"}, \
        "退避が取れていないのに cloud を消している"


def test_server_live_ids_reach_the_decision(project, monkeypatch):
    _go_cloud(project)

    client = _FakeClient(live_sids=["sv-DEAD"])
    monkeypatch.setattr(cmd_note, "_note_api_client", lambda: (client, ""))
    monkeypatch.setenv("BEACON_NOTE_REAP_YES", "1")

    cmd_note.cmd_note_reap()
    left = {n["text"] for n in _read(project)}
    assert left == {"orphan", "mine"}, \
        "サーバが生きていると答えた sid のメモが刈られた"


def test_liveness_window_is_passed_to_the_server(project, monkeypatch):
    _go_cloud(project)
    client = _FakeClient()
    monkeypatch.setattr(cmd_note, "_note_api_client", lambda: (client, ""))
    monkeypatch.setenv("BEACON_NOTE_REAP_SINCE_MIN", "99")
    monkeypatch.setenv("BEACON_NOTE_REAP_YES", "1")

    cmd_note.cmd_note_reap()
    assert client.session_query.get("since_minutes") == 99
    assert client.session_query.get("live_only") is True


def test_default_liveness_window_comes_from_the_constant(project, monkeypatch):
    _go_cloud(project)
    client = _FakeClient()
    monkeypatch.setattr(cmd_note, "_note_api_client", lambda: (client, ""))
    monkeypatch.setenv("BEACON_NOTE_REAP_YES", "1")
    cmd_note.cmd_note_reap()
    assert client.session_query.get("since_minutes") == \
        cmd_note.DEFAULT_REAP_LIVENESS_WINDOW_MIN


def test_local_bridge_read_failure_aborts(project, monkeypatch):
    def _boom():
        raise OSError("permission denied")

    monkeypatch.setattr(S, "read_all_bridge_claims", _boom)
    monkeypatch.setenv("BEACON_NOTE_REAP_YES", "1")

    with pytest.raises(SystemExit) as exc:
        cmd_note.cmd_note_reap()
    assert exc.value.code == 1
    assert len(_read(project)) == 2
    assert not (project / "session_notes.jsonl.bak").exists()


def test_bridge_error_is_reported_not_swallowed(project, monkeypatch):
    def _boom():
        raise OSError("permission denied")

    monkeypatch.setattr(S, "read_all_bridge_claims", _boom)
    sources = cmd_note._collect_live_session_ids(5)
    assert "permission denied" in sources["bridge_error"]
    _, refusal = note_reap.resolve_live_ids(**sources)
    assert refusal == note_reap.REFUSE_BRIDGE_UNREADABLE


def test_cloud_mode_tolerates_a_bridge_failure(project, monkeypatch):
    _go_cloud(project)

    def _boom():
        raise OSError("permission denied")

    monkeypatch.setattr(S, "read_all_bridge_claims", _boom)
    monkeypatch.setattr(cmd_note, "_note_api_client",
                        lambda: (_FakeClient(live_sids=["sv-ME"]), ""))
    monkeypatch.setenv("BEACON_NOTE_REAP_YES", "1")

    cmd_note.cmd_note_reap()
    assert [n["text"] for n in _read(project)] == ["mine"]


def test_alive_bridge_claims_are_kept(project, monkeypatch):
    monkeypatch.setattr(S, "read_all_bridge_claims",
                        lambda: [{"session_id": "sv-DEAD", "pid": 4242}])
    monkeypatch.setattr(S, "_pid_alive", lambda pid: pid == 4242)
    monkeypatch.setenv("BEACON_NOTE_REAP_YES", "1")

    cmd_note.cmd_note_reap()
    assert {n["text"] for n in _read(project)} == {"orphan", "mine"}


def test_dead_bridge_claims_do_not_keep_notes_alive(project, monkeypatch):
    monkeypatch.setattr(S, "read_all_bridge_claims",
                        lambda: [{"session_id": "sv-DEAD", "pid": 4242}])
    monkeypatch.setattr(S, "_pid_alive", lambda pid: False)
    monkeypatch.setenv("BEACON_NOTE_REAP_YES", "1")

    cmd_note.cmd_note_reap()
    assert [n["text"] for n in _read(project)] == ["mine"]
