from __future__ import annotations

import os
import sys
from typing import Any, Callable

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands
import cmd_bus


RECIPIENT = "cfgw5d79ll-1781009858157-94a72e40"
TARGET = "beacon-b95643"
OTHER = "trailnode-cd652b"


class _MockClient:
    def __init__(
        self,
        target_sessions: list | Callable | None = None,
        user_sessions: list | Callable | None = None,
    ):
        self._target = target_sessions if target_sessions is not None else []
        self._user = user_sessions if user_sessions is not None else []

    def list_sessions(self, project_id, *_, **__):
        if callable(self._target):
            return self._target(project_id)
        return self._target

    def list_user_sessions(self, *_, **__):
        if callable(self._user):
            return self._user()
        return self._user


def _stub_client(monkeypatch, target=None, user=None):
    mock = _MockClient(target, user)
    monkeypatch.setattr(cmd_bus, "_get_api_client", lambda: (mock, {}))
    return mock


@pytest.fixture(autouse=True)
def reset_env(monkeypatch):
    monkeypatch.delenv("BEACON_BUS_SKIP_TO_CHECK", raising=False)
    monkeypatch.delenv("BEACON_BUS_NO_AUTO_ROUTE", raising=False)
    monkeypatch.delenv("BEACON_BUS_ALLOW_UNKNOWN", raising=False)


def test_non_dm_channel_skips():
    assert cmd_bus._validate_recipient_project(
        RECIPIENT, TARGET, "session-broadcast"
    ) == TARGET


def test_empty_recipient_skips():
    assert cmd_bus._validate_recipient_project("", TARGET, "dm") == TARGET


def test_skip_env_bypasses(monkeypatch):
    monkeypatch.setenv("BEACON_BUS_SKIP_TO_CHECK", "1")
    assert cmd_bus._validate_recipient_project(
        RECIPIENT, TARGET, "dm"
    ) == TARGET


def test_recipient_in_target_project_unchanged(monkeypatch):
    _stub_client(
        monkeypatch,
        target=[{"session_id": RECIPIENT}],
        user=[],
    )
    assert cmd_bus._validate_recipient_project(
        RECIPIENT, TARGET, "dm"
    ) == TARGET


def test_recipient_in_other_project_auto_routes(monkeypatch, capsys):
    _stub_client(
        monkeypatch,
        target=[],
        user=[{"session_id": RECIPIENT, "project_id": OTHER}],
    )
    routed = cmd_bus._validate_recipient_project(RECIPIENT, TARGET, "dm")
    assert routed == OTHER
    err = capsys.readouterr().err
    assert "Auto-routing" in err
    assert OTHER in err
    assert TARGET in err


def test_auto_route_notice_goes_to_advise_sink_keeps_stderr_clean(
        monkeypatch, capsys):
    _stub_client(
        monkeypatch,
        target=[],
        user=[{"session_id": RECIPIENT, "project_id": OTHER}],
    )
    collected: list[str] = []
    routed = cmd_bus._validate_recipient_project(
        RECIPIENT, TARGET, "dm", advise=collected.append)
    assert routed == OTHER
    assert capsys.readouterr().err == ""
    assert any("Auto-routing" in m for m in collected)


def test_recipient_in_other_project_strict_mode_errors(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_BUS_NO_AUTO_ROUTE", "1")
    _stub_client(
        monkeypatch,
        target=[],
        user=[{"session_id": RECIPIENT, "project_id": OTHER}],
    )
    with pytest.raises(SystemExit) as exc:
        cmd_bus._validate_recipient_project(RECIPIENT, TARGET, "dm")
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "polls project" in err
    assert OTHER in err


def test_recipient_not_found_anywhere_hard_errors_by_default(monkeypatch, capsys):
    _stub_client(monkeypatch, target=[], user=[])
    with pytest.raises(SystemExit) as exc:
        cmd_bus._validate_recipient_project(RECIPIENT, TARGET, "dm")
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "見つかりません" in err
    assert "e-2291" in err
    assert "--to-user" in err


def test_allow_unknown_env_restores_soft_warn(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_BUS_ALLOW_UNKNOWN", "1")
    _stub_client(monkeypatch, target=[], user=[])
    routed = cmd_bus._validate_recipient_project(RECIPIENT, TARGET, "dm")
    assert routed == TARGET
    err = capsys.readouterr().err
    assert "not visible" in err
    assert "BEACON_BUS_ALLOW_UNKNOWN" in err


def test_target_lookup_api_failure_bypasses(monkeypatch, capsys):
    def _raise(_pid):
        raise RuntimeError("simulated network failure")

    _stub_client(monkeypatch, target=_raise, user=[])

    routed = cmd_bus._validate_recipient_project(RECIPIENT, TARGET, "dm")
    assert routed == TARGET
    err = capsys.readouterr().err
    assert "API 経由で失敗" in err


def test_user_sessions_api_failure_bypasses(monkeypatch, capsys):
    def _raise():
        raise RuntimeError("simulated failure")

    _stub_client(monkeypatch, target=[], user=_raise)

    routed = cmd_bus._validate_recipient_project(RECIPIENT, TARGET, "dm")
    assert routed == TARGET
    err = capsys.readouterr().err
    assert "API 経由で失敗" in err


def test_target_match_wins_over_user_sessions_match(monkeypatch, capsys):
    _stub_client(
        monkeypatch,
        target=[{"session_id": RECIPIENT}],
        user=[{"session_id": RECIPIENT, "project_id": OTHER}],
    )
    routed = cmd_bus._validate_recipient_project(RECIPIENT, TARGET, "dm")
    assert routed == TARGET
    err = capsys.readouterr().err
    assert "Auto-routing" not in err
