from __future__ import annotations

import io
import json
import os
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands
import cmd_session
import session


class _StubApiClient:
    def __init__(self):
        self.upsert_calls: list[dict] = []

    def upsert_session(self, project_id: str, session_id: str, data: dict) -> dict:
        self.upsert_calls.append({
            "project_id": project_id,
            "session_id": session_id,
            "data": dict(data),
        })
        return {"status": "ok", "session_id": session_id}


class _RaisingApiClient:
    def __init__(self):
        self.calls = 0

    def upsert_session(self, project_id: str, session_id: str, data: dict) -> dict:
        self.calls += 1
        raise RuntimeError("simulated cloud transient failure")


@pytest.fixture
def project_dir(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        beacon_dir = Path(tmp) / ".beacon"
        beacon_dir.mkdir()
        (beacon_dir / "agent.json").write_text(
            json.dumps({"name": "test-agent"}), encoding="utf-8",
        )
        (beacon_dir / "project.json").write_text(
            json.dumps({
                "name": "t",
                "milestones": [{
                    "id": "ms-95",
                    "title": "test",
                    "status": "in_progress",
                    "entries": [],
                    "progress": 0,
                }],
            }),
            encoding="utf-8",
        )
        monkeypatch.chdir(tmp)
        monkeypatch.delenv("BEACON_CLOUD", raising=False)
        monkeypatch.setattr(cmd_session, "_push_session_log_to_cloud", lambda p: False)
        try:
            yield Path(tmp)
        finally:
            os.chdir(tempfile.gettempdir())


def _wire_cloud_mode(monkeypatch, stub_client) -> object:
    import store_local
    import store_sqlite
    monkeypatch.setattr(store_local.LocalStore, "is_cloud", lambda self: True)
    monkeypatch.setattr(store_sqlite.SqliteStore, "is_cloud", lambda self: True)
    monkeypatch.setattr(
        cmd_session, "_get_api_client",
        lambda: (stub_client, {"project_id": "proj-1"}),
    )
    import auth
    monkeypatch.setattr(auth, "load_credentials", lambda: {"token": "stub"})
    return stub_client


def test_stamp_helper_writes_shutdown_true_with_last_poll_at(project_dir, monkeypatch):
    stub = _wire_cloud_mode(monkeypatch, _StubApiClient())

    ok = commands._stamp_cloud_session_shutdown("sv-test-123")

    assert ok is True
    assert len(stub.upsert_calls) == 1
    call = stub.upsert_calls[0]
    assert call["project_id"] == "proj-1"
    assert call["session_id"] == "sv-test-123"
    body = call["data"]
    assert body["shutdown"] is True
    assert body["last_poll_at"]
    assert body["last_active"]
    assert body["last_active"] == body["last_poll_at"]


def test_stamp_helper_is_noop_in_local_mode(project_dir, monkeypatch):
    def _fail(*_a, **_kw):
        raise AssertionError("local mode must not call _get_api_client")
    monkeypatch.setattr(cmd_session, "_get_api_client", _fail)

    ok = commands._stamp_cloud_session_shutdown("sv-test-123")
    assert ok is False


def test_stamp_helper_swallows_transport_failure(project_dir, monkeypatch):
    stub = _wire_cloud_mode(monkeypatch, _RaisingApiClient())

    ok = commands._stamp_cloud_session_shutdown("sv-test-123")

    assert ok is False
    assert stub.calls == 1


def test_stamp_helper_returns_false_on_empty_session_id(project_dir, monkeypatch):
    import store_local
    import store_sqlite
    monkeypatch.setattr(store_local.LocalStore, "is_cloud", lambda self: True)
    monkeypatch.setattr(store_sqlite.SqliteStore, "is_cloud", lambda self: True)

    def _fail(*_a, **_kw):
        raise AssertionError("empty sid must short-circuit before client mint")
    monkeypatch.setattr(cmd_session, "_get_api_client", _fail)

    assert commands._stamp_cloud_session_shutdown("") is False


def test_session_end_stamps_shutdown_for_current_session(project_dir, monkeypatch):
    sid = session.get_session_id()
    stub = _wire_cloud_mode(monkeypatch, _StubApiClient())
    monkeypatch.setenv("BEACON_JSON", "1")

    with redirect_stdout(io.StringIO()):
        commands.cmd_session_end()

    assert len(stub.upsert_calls) == 1, stub.upsert_calls
    call = stub.upsert_calls[0]
    assert call["session_id"] == sid
    assert call["data"]["shutdown"] is True


def test_session_end_succeeds_when_cloud_stamp_fails(project_dir, monkeypatch):
    sid = session.get_session_id()
    _wire_cloud_mode(monkeypatch, _RaisingApiClient())
    monkeypatch.setenv("BEACON_JSON", "1")

    buf = io.StringIO()
    with redirect_stdout(buf):
        commands.cmd_session_end()
    payload = json.loads(buf.getvalue())
    assert payload["session_id"] == sid

    cache_path = project_dir / ".beacon" / "session_logs" / f"{sid}.json"
    assert cache_path.exists()


def test_session_rescue_stamps_shutdown_for_each_orphan(project_dir, monkeypatch):
    pf = project_dir / ".beacon" / "project.json"
    data = json.loads(pf.read_text(encoding="utf-8"))
    data["milestones"][0]["entries"].extend([
        {"id": "e-101", "type": "commit", "description": "x",
         "status": "done",
         "meta": {"hash": "aaa1111", "session_id": "orphan-A"}},
        {"id": "e-102", "type": "commit", "description": "y",
         "status": "done",
         "meta": {"hash": "bbb2222", "session_id": "orphan-B"}},
    ])
    pf.write_text(json.dumps(data), encoding="utf-8")

    stub = _wire_cloud_mode(monkeypatch, _StubApiClient())
    monkeypatch.setenv("BEACON_JSON", "1")
    with redirect_stdout(io.StringIO()):
        commands.cmd_session_rescue()

    stamped_sids = sorted(c["session_id"] for c in stub.upsert_calls)
    assert "orphan-A" in stamped_sids
    assert "orphan-B" in stamped_sids
    assert all(c["data"]["shutdown"] is True for c in stub.upsert_calls)


def test_session_end_in_local_mode_does_not_attempt_cloud_call(project_dir, monkeypatch):
    def _fail(*_a, **_kw):
        raise AssertionError("local mode must not call _get_api_client")
    monkeypatch.setattr(cmd_session, "_get_api_client", _fail)

    monkeypatch.setenv("BEACON_JSON", "1")
    with redirect_stdout(io.StringIO()):
        commands.cmd_session_end()
