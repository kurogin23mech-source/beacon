from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands


LIVE_SID = "cfgw5d79ll-1781054714814-869d1ee0"
DEAD_SID = "cfgw5d79ll-1781049495026-6f24fc57"


def _stub_discover(rows):
    class _M:
        discover_and_aggregate = staticmethod(lambda **kw: list(rows))
    return _M


def _stub_discover_raising(exc: Exception):
    class _M:
        @staticmethod
        def discover_and_aggregate(**kw):
            raise exc
    return _M


@pytest.fixture(autouse=True)
def reset_env(monkeypatch):
    from unittest import mock
    monkeypatch.delenv("BEACON_BUS_NO_LIVE_CHECK", raising=False)
    with mock.patch.dict(sys.modules):
        yield


def test_non_dm_channel_skips(capsys):
    commands._check_recipient_live_health(LIVE_SID, "operation-trigger")
    assert capsys.readouterr().err == ""


def test_empty_recipient_skips(capsys):
    commands._check_recipient_live_health("", "dm")
    assert capsys.readouterr().err == ""


def test_opt_out_env_bypasses(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_BUS_NO_LIVE_CHECK", "1")
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover([])
    commands._check_recipient_live_health(DEAD_SID, "dm")
    assert capsys.readouterr().err == ""


def test_live_recipient_no_warning(capsys):
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover([
        {"session_id": LIVE_SID, "project_id": "beacon-b95643"},
    ])
    commands._check_recipient_live_health(LIVE_SID, "dm")
    assert capsys.readouterr().err == ""


def test_dead_recipient_soft_warns(capsys):
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover([
        {"session_id": LIVE_SID, "project_id": "beacon-b95643"},
    ])
    commands._check_recipient_live_health(DEAD_SID, "dm")
    err = capsys.readouterr().err
    assert "not in the live+healthy directory" in err
    assert DEAD_SID[:24] in err
    assert "/beacon-dm-send" in err
    assert "BEACON_BUS_NO_LIVE_CHECK" in err


def test_dead_recipient_advise_sink_keeps_stderr_clean(capsys):
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover([
        {"session_id": LIVE_SID, "project_id": "beacon-b95643"},
    ])
    collected: list[str] = []
    commands._resolve_recipient_live(DEAD_SID, "dm", advise=collected.append)
    assert capsys.readouterr().err == ""
    assert any("not in the live+healthy directory" in m for m in collected)


def test_dead_recipient_does_not_exit(capsys):
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover([])
    result = commands._check_recipient_live_health(DEAD_SID, "dm")
    assert result is None
    capsys.readouterr()


def test_missing_dm_discover_module_bypasses(monkeypatch, capsys):
    saved = sys.modules.pop("beacon_cli.skills_helpers.dm_discover", None)
    try:
        import importlib
        real_import = importlib.import_module

        def _fake_import(name, *args, **kwargs):
            if name == "beacon_cli.skills_helpers.dm_discover":
                raise ImportError("simulated: module not installed")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(importlib, "import_module", _fake_import)
        commands._check_recipient_live_health(DEAD_SID, "dm")
        assert capsys.readouterr().err == ""
    finally:
        if saved is not None:
            sys.modules["beacon_cli.skills_helpers.dm_discover"] = saved


def test_discovery_raises_bypasses(capsys):
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = (
        _stub_discover_raising(RuntimeError("simulated bridge directory down"))
    )
    commands._check_recipient_live_health(DEAD_SID, "dm")
    assert capsys.readouterr().err == ""
