from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands
import cmd_bus
import commands_shared


STALE_SID = "cfgw5d79ll-1781049495026-6f24fc57"
NEW_SID = "cfgw5d79ll-1781054714814-869d1ee0"
OTHER_SID = "cfgw5d79ll-1781057000000-aaaaaaaa"

USER_A = "user-A"
USER_B = "user-B"
EMAIL_A = "alice@example.com"
EMAIL_B = "bob@example.com"


def _stub_discover(healthy_rows, broader_rows=None):
    if broader_rows is None:
        broader_rows = healthy_rows

    class _M:
        @staticmethod
        def discover_and_aggregate(**kw):
            if kw.get("healthy", True):
                return list(healthy_rows)
            return list(broader_rows)

    return _M


@pytest.fixture(autouse=True)
def reset_env(monkeypatch):
    monkeypatch.delenv("BEACON_BUS_NO_LIVE_CHECK", raising=False)
    monkeypatch.delenv("BEACON_BUS_NO_AUTO_SWAP", raising=False)
    monkeypatch.delenv("BEACON_BUS_REFUSE_STALE", raising=False)


def test_stale_with_unique_same_user_swaps(capsys):
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover(
        healthy_rows=[
            {
                "session_id": NEW_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
        ],
        broader_rows=[
            {
                "session_id": STALE_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
            {
                "session_id": NEW_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
        ],
    )
    new_recipient, notice, _email = commands_shared._resolve_recipient_live(STALE_SID, "dm")
    assert new_recipient == NEW_SID
    assert notice is not None
    err = capsys.readouterr().err
    assert "auto-swapped" in err
    assert NEW_SID[:24] in err
    assert "is not in the live+healthy directory" not in err


def test_swap_match_via_email_only(capsys):
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover(
        healthy_rows=[
            {
                "session_id": NEW_SID,
                "user_id": "",
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
        ],
        broader_rows=[
            {
                "session_id": STALE_SID,
                "user_id": "",
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
            {
                "session_id": NEW_SID,
                "user_id": "",
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
        ],
    )
    new_recipient, notice, _email = commands_shared._resolve_recipient_live(STALE_SID, "dm")
    assert new_recipient == NEW_SID
    assert notice is not None
    capsys.readouterr()


def test_stale_with_multiple_same_user_no_swap_soft_warn(capsys):
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover(
        healthy_rows=[
            {
                "session_id": NEW_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
            {
                "session_id": OTHER_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "win-1"},
            },
        ],
        broader_rows=[
            {
                "session_id": STALE_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
            {
                "session_id": NEW_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
            {
                "session_id": OTHER_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "win-1"},
            },
        ],
    )
    new_recipient, notice, _email = commands_shared._resolve_recipient_live(STALE_SID, "dm")
    assert new_recipient == STALE_SID
    assert notice is None
    err = capsys.readouterr().err
    assert "auto-swapped" not in err
    assert "is not in the live+healthy directory" in err


def test_stale_with_zero_same_user_no_swap_soft_warn(capsys):
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover(
        healthy_rows=[
            {
                "session_id": NEW_SID,
                "user_id": USER_B,
                "actor": {"email": EMAIL_B, "machine": "mac-2"},
            },
        ],
        broader_rows=[
            {
                "session_id": STALE_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
            {
                "session_id": NEW_SID,
                "user_id": USER_B,
                "actor": {"email": EMAIL_B, "machine": "mac-2"},
            },
        ],
    )
    new_recipient, notice, _email = commands_shared._resolve_recipient_live(STALE_SID, "dm")
    assert new_recipient == STALE_SID
    assert notice is None
    err = capsys.readouterr().err
    assert "is not in the live+healthy directory" in err


def test_stale_with_unknown_owner_no_swap_soft_warn(capsys):
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover(
        healthy_rows=[
            {
                "session_id": NEW_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
        ],
        broader_rows=[
            {
                "session_id": NEW_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
        ],
    )
    new_recipient, notice, _email = commands_shared._resolve_recipient_live(STALE_SID, "dm")
    assert new_recipient == STALE_SID
    assert notice is None
    err = capsys.readouterr().err
    assert "is not in the live+healthy directory" in err


def test_no_auto_swap_env_disables_swap_keeps_softwarn(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_BUS_NO_AUTO_SWAP", "1")
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover(
        healthy_rows=[
            {
                "session_id": NEW_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
        ],
        broader_rows=[
            {
                "session_id": STALE_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
            {
                "session_id": NEW_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
        ],
    )
    new_recipient, notice, _email = commands_shared._resolve_recipient_live(STALE_SID, "dm")
    assert new_recipient == STALE_SID
    assert notice is None
    err = capsys.readouterr().err
    assert "auto-swapped" not in err
    assert "is not in the live+healthy directory" in err


def test_refuse_stale_env_no_candidate_exits(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_BUS_REFUSE_STALE", "1")
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover(
        healthy_rows=[],
        broader_rows=[],
    )
    with pytest.raises(SystemExit) as excinfo:
        commands_shared._resolve_recipient_live(STALE_SID, "dm")
    assert excinfo.value.code == 1
    err = capsys.readouterr().err
    assert "BEACON_BUS_REFUSE_STALE" in err


def test_refuse_stale_env_with_swap_candidate_swaps(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_BUS_REFUSE_STALE", "1")
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover(
        healthy_rows=[
            {
                "session_id": NEW_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
        ],
        broader_rows=[
            {
                "session_id": STALE_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
            {
                "session_id": NEW_SID,
                "user_id": USER_A,
                "actor": {"email": EMAIL_A, "machine": "mac-1"},
            },
        ],
    )
    new_recipient, notice, _email = commands_shared._resolve_recipient_live(STALE_SID, "dm")
    assert new_recipient == NEW_SID
    assert notice is not None
    capsys.readouterr()


def test_live_sid_returns_unchanged(capsys):
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover([
        {
            "session_id": NEW_SID,
            "user_id": USER_A,
            "actor": {"email": EMAIL_A},
        },
    ])
    new_recipient, notice, email = commands_shared._resolve_recipient_live(NEW_SID, "dm")
    assert new_recipient == NEW_SID
    assert notice is None
    assert email == EMAIL_A
    assert capsys.readouterr().err == ""


def test_non_dm_channel_returns_unchanged(capsys):
    new_recipient, notice, _email = commands_shared._resolve_recipient_live(
        STALE_SID, "operation-trigger"
    )
    assert new_recipient == STALE_SID
    assert notice is None
    assert capsys.readouterr().err == ""


def test_empty_recipient_returns_unchanged(capsys):
    new_recipient, notice, _email = commands_shared._resolve_recipient_live("", "dm")
    assert new_recipient == ""
    assert notice is None
    assert capsys.readouterr().err == ""


def test_no_live_check_env_returns_unchanged(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_BUS_NO_LIVE_CHECK", "1")
    new_recipient, notice, _email = commands_shared._resolve_recipient_live(STALE_SID, "dm")
    assert new_recipient == STALE_SID
    assert notice is None
    assert capsys.readouterr().err == ""


def test_back_compat_shim_void_return(capsys):
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover([])
    result = commands._check_recipient_live_health(STALE_SID, "dm")
    assert result is None
    capsys.readouterr()
