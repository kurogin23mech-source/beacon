from __future__ import annotations

import json
import os
import socket
import ssl
import sys
import urllib.error

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import commands
import cmd_bus


class _ScriptedApiClient:
    def __init__(self, script):
        self.script = list(script)
        self.calls = 0
        self.cursors: dict[str, str] = {}

    def list_unread_bus_events(self, project_id, recipient_id, *,
                               channel="", limit=100):
        self.calls += 1
        if not self.script:
            raise RuntimeError("scripted client exhausted")
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def advance_bus_cursor(self, project_id, recipient_id, last_seen_at):
        self.cursors[recipient_id] = last_seen_at
        return {"last_seen_at": last_seen_at}


def _clear_bus_env(monkeypatch):
    for key in ("BEACON_BUS_CHANNEL", "BEACON_BUS_ONCE", "BEACON_BUS_AUTO_ACK",
                "BEACON_BUS_INTERVAL", "BEACON_BUS_RECIPIENT"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def listen_env(monkeypatch):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_RECIPIENT", "R1")
    monkeypatch.setenv("BEACON_BUS_INTERVAL", "0.25")
    monkeypatch.setenv("BEACON_BUS_ONCE", "1")

    sleeps: list[float] = []

    def _record_sleep(seconds):
        sleeps.append(seconds)

    import time as _time
    monkeypatch.setattr(_time, "sleep", _record_sleep)

    return {"sleeps": sleeps}


def test_single_url_error_recovers_and_streams_event(
    monkeypatch, capsys, listen_env
):
    monkeypatch.setenv("BEACON_BUS_AUTO_ACK", "1")
    event = {
        "event_id": "ev-recover",
        "channel": "dm",
        "sender_session_id": "S",
        "payload": {"text": "hello"},
        "delivery": "propose-to-ai",
        "created_at": "2026-06-11T02:00:00.000000Z",
    }
    stub = _ScriptedApiClient([
        urllib.error.URLError("ssl handshake timeout"),
        [event],
    ])
    monkeypatch.setattr(
        cmd_bus, "_get_api_client",
        lambda: (stub, {"project_id": "proj-1"}),
    )
    monkeypatch.setattr(cmd_bus, "_fetch_pending_dm_lookup", lambda c, p: {})

    cmd_bus.cmd_bus_listen()

    out_lines = capsys.readouterr().out.strip().splitlines()
    assert len(out_lines) == 1
    parsed = json.loads(out_lines[0])
    assert parsed["event_id"] == "ev-recover"
    assert stub.cursors.get("R1") == "2026-06-11T02:00:00.000000Z"
    assert listen_env["sleeps"][0] == 1


def test_persistent_errors_grow_backoff_and_reset_on_success(
    monkeypatch, capsys, listen_env
):
    errs = [
        ssl.SSLError("handshake timeout"),
        urllib.error.URLError("temporary failure in name resolution"),
        TimeoutError("read timeout"),
        socket.timeout("recv timeout"),
        urllib.error.URLError("connection reset by peer"),
    ]
    event = {
        "event_id": "ev-after-storm",
        "channel": "dm",
        "sender_session_id": "S",
        "payload": {},
        "delivery": "propose-to-ai",
        "created_at": "2026-06-11T02:01:00.000000Z",
    }
    stub = _ScriptedApiClient(
        list(errs) + [[event], urllib.error.URLError("late blip"), [event]],
    )
    monkeypatch.setattr(
        cmd_bus, "_get_api_client",
        lambda: (stub, {"project_id": "proj-1"}),
    )
    monkeypatch.setattr(cmd_bus, "_fetch_pending_dm_lookup", lambda c, p: {})

    monkeypatch.delenv("BEACON_BUS_ONCE", raising=False)
    monkeypatch.setenv("BEACON_BUS_AUTO_ACK", "1")

    with pytest.raises(RuntimeError, match="exhausted"):
        cmd_bus.cmd_bus_listen()

    retry_sleeps = [s for s in listen_env["sleeps"] if s != 0.25]
    assert retry_sleeps == [1, 2, 4, 8, 16, 1]


def test_backoff_caps_at_thirty_seconds(monkeypatch, capsys, listen_env):
    errs = [urllib.error.URLError(f"err-{i}") for i in range(8)]
    stub = _ScriptedApiClient(list(errs))
    monkeypatch.setattr(
        cmd_bus, "_get_api_client",
        lambda: (stub, {"project_id": "proj-1"}),
    )
    monkeypatch.setattr(cmd_bus, "_fetch_pending_dm_lookup", lambda c, p: {})
    monkeypatch.delenv("BEACON_BUS_ONCE", raising=False)

    with pytest.raises(RuntimeError, match="exhausted"):
        cmd_bus.cmd_bus_listen()

    retry_sleeps = [s for s in listen_env["sleeps"] if s != 0.25]
    assert retry_sleeps == [1, 2, 4, 8, 16, 30, 30, 30]


def test_value_error_propagates_unchanged(monkeypatch, capsys, listen_env):
    stub = _ScriptedApiClient([ValueError("unexpected payload shape")])
    monkeypatch.setattr(
        cmd_bus, "_get_api_client",
        lambda: (stub, {"project_id": "proj-1"}),
    )
    monkeypatch.setattr(cmd_bus, "_fetch_pending_dm_lookup", lambda c, p: {})

    with pytest.raises(ValueError, match="unexpected payload shape"):
        cmd_bus.cmd_bus_listen()

    retry_sleeps = [s for s in listen_env["sleeps"] if s != 0.25]
    assert retry_sleeps == []


def test_keyboard_interrupt_still_clean_exit(monkeypatch, capsys, listen_env):
    stub = _ScriptedApiClient([KeyboardInterrupt()])
    monkeypatch.setattr(
        cmd_bus, "_get_api_client",
        lambda: (stub, {"project_id": "proj-1"}),
    )
    monkeypatch.setattr(cmd_bus, "_fetch_pending_dm_lookup", lambda c, p: {})

    result = cmd_bus.cmd_bus_listen()
    assert result is None


def test_transient_error_logged_to_stderr(monkeypatch, capsys, listen_env):
    event = {
        "event_id": "ev-after",
        "channel": "dm",
        "sender_session_id": "",
        "payload": {},
        "delivery": "propose-to-ai",
        "created_at": "2026-06-11T02:02:00.000000Z",
    }
    stub = _ScriptedApiClient([
        ssl.SSLError("handshake timeout"),
        [event],
    ])
    monkeypatch.setattr(
        cmd_bus, "_get_api_client",
        lambda: (stub, {"project_id": "proj-1"}),
    )
    monkeypatch.setattr(cmd_bus, "_fetch_pending_dm_lookup", lambda c, p: {})

    cmd_bus.cmd_bus_listen()

    err = capsys.readouterr().err
    assert "[bus listen] transient network error" in err
    assert "SSLError" in err
    assert "handshake timeout" in err
