from __future__ import annotations

import json
import os
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import session


def test_guard_default_is_false():
    assert session._in_cloud_first_mint.get() is False


def test_resolve_active_session_id_returns_empty_when_guard_set():
    token = session._in_cloud_first_mint.set(True)
    try:
        assert session.resolve_active_session_id() == ""
    finally:
        session._in_cloud_first_mint.reset(token)
    assert session._in_cloud_first_mint.get() is False


def test_resolve_active_session_id_still_delegates_when_guard_off(monkeypatch):
    monkeypatch.setattr(
        session, "read_bridge_session", lambda: {"session_id": "sv-bridge-42"},
    )
    assert session.resolve_active_session_id() == "sv-bridge-42"


@pytest.fixture
def project_root(tmp_path, monkeypatch):
    proj = tmp_path / "myproj"
    proj.mkdir()
    (proj / ".beacon").mkdir()
    cloud = {"project_id": "proj-cloud-1", "api_url": "https://test.example"}
    (proj / ".beacon" / "cloud.json").write_text(json.dumps(cloud))
    monkeypatch.chdir(proj)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    return proj


class _ReentrantResolverClient:
    def __init__(self, *, sid="sv-test-1", machine_id="mc-test"):
        self.sid = sid
        self.machine_id = machine_id
        self.heartbeat_calls = 0
        self.resolver_return_during_call: str | None = None

    def me_upsert_machine(self, fingerprint, *, hostname="", agent=""):
        return {"machine_id": self.machine_id, "minted": True}

    def me_heartbeat(self, project_id, machine_id, parent_pid, *,
                     cwd="", agent=None):
        self.heartbeat_calls += 1
        self.resolver_return_during_call = session.resolve_active_session_id()
        return {"session_id": self.sid, "minted": True, "created_at": ""}


def _patch_commands(monkeypatch, fake_client):
    fake_mod = types.ModuleType("commands")
    fake_mod._get_api_client = lambda: (fake_client, {})
    monkeypatch.setitem(sys.modules, "commands", fake_mod)


def _patch_parent_pid(monkeypatch, pid=12345):
    monkeypatch.setattr(session, "_resolve_parent_pid", lambda: pid)


def test_mint_via_server_completes_without_recursion(
    project_root, monkeypatch,
):
    client = _ReentrantResolverClient()
    _patch_commands(monkeypatch, client)
    _patch_parent_pid(monkeypatch)

    result = session.get_or_mint_session_via_server()

    assert result["session_id"] == "sv-test-1"
    assert client.heartbeat_calls == 1
    assert client.resolver_return_during_call == ""
    assert session._in_cloud_first_mint.get() is False


def test_guard_resets_on_exception_path(project_root, monkeypatch):
    class _RaisingClient:
        def me_upsert_machine(self, *_a, **_kw):
            raise RuntimeError("simulated network error")

        def me_heartbeat(self, *_a, **_kw):
            raise AssertionError("should not be called")

    _patch_commands(monkeypatch, _RaisingClient())
    _patch_parent_pid(monkeypatch)

    with pytest.raises(RuntimeError, match="simulated network error"):
        session.get_or_mint_session_via_server()

    assert session._in_cloud_first_mint.get() is False


def test_get_or_mint_session_falls_back_to_legacy_on_server_error(
    project_root, monkeypatch,
):
    class _RaisingClient:
        def me_upsert_machine(self, *_a, **_kw):
            raise RuntimeError("boom")

        def me_heartbeat(self, *_a, **_kw):
            raise AssertionError("should not reach heartbeat")

    _patch_commands(monkeypatch, _RaisingClient())
    _patch_parent_pid(monkeypatch)
    monkeypatch.setenv(session.ENV_USE_CLOUD_FIRST, "1")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("BEACON_SESSION_ID", raising=False)

    payload = session.get_or_mint_session()
    assert payload["session_id"]
    assert session._in_cloud_first_mint.get() is False
