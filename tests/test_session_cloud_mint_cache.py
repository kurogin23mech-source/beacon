import json
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "lib"))

import session


@pytest.fixture
def isolated_project(tmp_path, monkeypatch):
    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    (project_dir / ".beacon").mkdir()
    (project_dir / ".beacon" / "cloud.json").write_text(
        json.dumps({"project_id": "test-project-xyz"}), encoding="utf-8",
    )
    monkeypatch.chdir(project_dir)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    yield project_dir


def _iso(delta_seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=delta_seconds)).strftime(
        "%Y-%m-%dT%H:%M:%SZ",
    )


def _write_session_file(project_dir: Path, **overrides):
    payload = {
        "session_id": "sv-cached-1234",
        "actor": {"machine": "test-mac", "agent": "test-agent"},
        "created_at": _iso(-3600),
        "last_active": _iso(-60),
        "last_cloud_heartbeat_sent_at": _iso(-60),
        "harness": "test",
        "source": "server_minted",
        "machine_id": "mc-abc-def",
        "parent_pid": 42424,
    }
    payload.update(overrides)
    (project_dir / ".beacon" / "session.json").write_text(
        json.dumps(payload), encoding="utf-8",
    )
    return payload


def _stub_pid(monkeypatch, pid=42424):
    monkeypatch.setattr(session, "_resolve_parent_pid", lambda: pid)


def _stub_machine_cache(monkeypatch, machine_id="mc-abc-def", fingerprint="test-mac"):
    monkeypatch.setattr(
        session, "_read_machine_cache",
        lambda: {"machine_id": machine_id, "fingerprint": fingerprint},
    )


def _fail_if_heartbeat_called(monkeypatch):
    def _boom_client_factory():
        class _Boom:
            def me_upsert_machine(self, *a, **k):
                pytest.fail("me_upsert_machine should NOT be called on cache hit")

            def me_heartbeat(self, *a, **k):
                pytest.fail("me_heartbeat should NOT be called on cache hit")
        return _Boom(), {}

    import commands as _commands
    monkeypatch.setattr(_commands, "_get_api_client", _boom_client_factory)


def test_cache_hit_returns_cached_sid_without_heartbeat(
    isolated_project, monkeypatch,
):
    _write_session_file(isolated_project)
    _stub_pid(monkeypatch, 42424)
    _stub_machine_cache(monkeypatch)
    monkeypatch.setattr(
        session._agent, "get_actor",
        lambda: {"machine": "test-mac", "agent": "test-agent"},
    )
    _fail_if_heartbeat_called(monkeypatch)

    result = session.get_or_mint_session_via_server()

    assert result["session_id"] == "sv-cached-1234"
    assert result["minted"] is False
    assert result["source"] == "server_minted"


def test_cache_miss_when_pid_differs_calls_heartbeat(
    isolated_project, monkeypatch,
):
    _write_session_file(isolated_project, parent_pid=99999)
    _stub_pid(monkeypatch, 42424)
    _stub_machine_cache(monkeypatch)
    monkeypatch.setattr(
        session._agent, "get_actor",
        lambda: {"machine": "test-mac", "agent": "test-agent"},
    )

    calls = {"heartbeat": 0}

    def _client_factory():
        class _Client:
            def me_upsert_machine(self, *a, **k):
                return {"machine_id": "mc-abc-def"}

            def me_heartbeat(self, *a, **k):
                calls["heartbeat"] += 1
                return {
                    "session_id": "sv-newly-minted",
                    "minted": True,
                    "created_at": _iso(0),
                }
        return _Client(), {}

    import commands as _commands
    monkeypatch.setattr(_commands, "_get_api_client", _client_factory)

    result = session.get_or_mint_session_via_server()

    assert calls["heartbeat"] == 1
    assert result["session_id"] == "sv-newly-minted"
    assert result["minted"] is True


def test_mint_writes_the_throttle_stamp_into_session_json(
    isolated_project, monkeypatch,
):
    p = _write_session_file(isolated_project)
    del p["last_cloud_heartbeat_sent_at"]
    (isolated_project / ".beacon" / "session.json").write_text(
        json.dumps(p), encoding="utf-8")
    _stub_pid(monkeypatch, 42424)
    _stub_machine_cache(monkeypatch)
    monkeypatch.setattr(
        session._agent, "get_actor",
        lambda: {"machine": "test-mac", "agent": "test-agent"},
    )

    def _client_factory():
        class _Client:
            def me_upsert_machine(self, *a, **k):
                return {"machine_id": "mc-abc-def"}

            def me_heartbeat(self, *a, **k):
                return {"session_id": "sv-minted-9999", "minted": True}
        return _Client(), {}

    monkeypatch.setattr(session, "_commands", None, raising=False)
    import commands as _commands
    monkeypatch.setattr(_commands, "_get_api_client", _client_factory)

    result = session.get_or_mint_session_via_server()
    assert result["session_id"] == "sv-minted-9999"

    written = json.loads(
        (isolated_project / ".beacon" / "session.json").read_text(encoding="utf-8"))
    assert written.get("last_cloud_heartbeat_sent_at"), (
        "心拍を送ったのに throttle の時計を書いていない — gate が永久に miss する")
    assert "last_active" in written
    assert written["last_cloud_heartbeat_sent_at"] != "" 


def test_cache_miss_when_stale_heartbeat_stamp_calls_heartbeat(
    isolated_project, monkeypatch,
):
    _write_session_file(isolated_project,
                        last_cloud_heartbeat_sent_at=_iso(-999999))
    _stub_pid(monkeypatch, 42424)
    _stub_machine_cache(monkeypatch)
    monkeypatch.setattr(
        session._agent, "get_actor",
        lambda: {"machine": "test-mac", "agent": "test-agent"},
    )

    calls = {"heartbeat": 0}

    def _client_factory():
        class _Client:
            def me_upsert_machine(self, *a, **k):
                return {"machine_id": "mc-abc-def"}

            def me_heartbeat(self, *a, **k):
                calls["heartbeat"] += 1
                return {"session_id": "sv-refresh", "minted": False}
        return _Client(), {}

    import commands as _commands
    monkeypatch.setattr(_commands, "_get_api_client", _client_factory)

    result = session.get_or_mint_session_via_server()

    assert calls["heartbeat"] == 1
    assert result["session_id"] == "sv-refresh"


def test_ttl_zero_disables_cache(isolated_project, monkeypatch):
    monkeypatch.setenv("BEACON_SESSION_CLOUD_MINT_TTL_SECONDS", "0")
    _write_session_file(isolated_project)
    _stub_pid(monkeypatch, 42424)
    _stub_machine_cache(monkeypatch)
    monkeypatch.setattr(
        session._agent, "get_actor",
        lambda: {"machine": "test-mac", "agent": "test-agent"},
    )

    calls = {"heartbeat": 0}

    def _client_factory():
        class _Client:
            def me_upsert_machine(self, *a, **k):
                return {"machine_id": "mc-abc-def"}

            def me_heartbeat(self, *a, **k):
                calls["heartbeat"] += 1
                return {"session_id": "sv-forced-refresh", "minted": False}
        return _Client(), {}

    import commands as _commands
    monkeypatch.setattr(_commands, "_get_api_client", _client_factory)

    session.get_or_mint_session_via_server()

    assert calls["heartbeat"] == 1


def test_cache_refuses_non_server_minted_source(
    isolated_project, monkeypatch,
):
    _write_session_file(isolated_project, source="minted")
    _stub_pid(monkeypatch, 42424)
    _stub_machine_cache(monkeypatch)
    monkeypatch.setattr(
        session._agent, "get_actor",
        lambda: {"machine": "test-mac", "agent": "test-agent"},
    )

    calls = {"heartbeat": 0}

    def _client_factory():
        class _Client:
            def me_upsert_machine(self, *a, **k):
                return {"machine_id": "mc-abc-def"}

            def me_heartbeat(self, *a, **k):
                calls["heartbeat"] += 1
                return {"session_id": "sv-server-authoritative", "minted": False}
        return _Client(), {}

    import commands as _commands
    monkeypatch.setattr(_commands, "_get_api_client", _client_factory)

    result = session.get_or_mint_session_via_server()

    assert calls["heartbeat"] == 1
    assert result["session_id"] == "sv-server-authoritative"


def test_twenty_sequential_calls_hit_heartbeat_once(
    isolated_project, monkeypatch,
):
    _stub_pid(monkeypatch, 42424)
    _stub_machine_cache(monkeypatch)
    monkeypatch.setattr(
        session._agent, "get_actor",
        lambda: {"machine": "test-mac", "agent": "test-agent"},
    )

    calls = {"heartbeat": 0}

    def _client_factory():
        class _Client:
            def me_upsert_machine(self, *a, **k):
                return {"machine_id": "mc-abc-def"}

            def me_heartbeat(self, *a, **k):
                calls["heartbeat"] += 1
                return {
                    "session_id": "sv-first-mint",
                    "minted": True,
                    "created_at": _iso(0),
                }
        return _Client(), {}

    import commands as _commands
    monkeypatch.setattr(_commands, "_get_api_client", _client_factory)

    sids = [
        session.get_or_mint_session_via_server()["session_id"] for _ in range(20)
    ]

    assert calls["heartbeat"] == 1
    assert set(sids) == {"sv-first-mint"}
