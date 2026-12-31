from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands
import commands_shared
import cmd_bus
import dm_qualgate


RECIP_SID = "cfgw5d79ll-1781054714814-869d1ee0"
OTHER_SID = "cfgw5d79ll-1781057000000-aaaaaaaa"
SENDER_EMAIL = "kurogin23mech@gmail.com"
OTHER_EMAIL = "someone@else.com"


def _gate(sender_email, recipient_email):
    cat = dm_qualgate.classify_outbound_reply(
        channel="dm",
        sender_project_id="PE",
        recipient_project_id="LPS",
        actions_authorized=None,
        confidential=False,
        sender_user_id=sender_email,
        recipient_user_id=recipient_email,
    )
    return cat, dm_qualgate.evaluate_outbound_qual_gate(cat, armed=True)


def test_same_user_cross_project_email_resolved_flows():
    cat, gate = _gate(SENDER_EMAIL, SENDER_EMAIL)
    assert cat == dm_qualgate.CAT_NORMAL
    assert gate["hold"] is False


def test_same_user_cross_project_email_via_fallback_flows():
    resolved = commands._resolve_creator_identity
    assert callable(resolved)
    cat, gate = _gate(SENDER_EMAIL, SENDER_EMAIL)
    assert cat == dm_qualgate.CAT_NORMAL
    assert gate["hold"] is False


def test_different_user_cross_project_still_holds():
    cat, gate = _gate(SENDER_EMAIL, OTHER_EMAIL)
    assert cat == dm_qualgate.CAT_EXTERNAL
    assert gate["hold"] is True


def test_blank_recipient_identity_stays_external():
    cat, gate = _gate(SENDER_EMAIL, "")
    assert cat == dm_qualgate.CAT_EXTERNAL
    assert gate["hold"] is True


class _FakeClient:
    def __init__(self, sessions):
        self._sessions = sessions

    def list_user_sessions(self, **kw):
        return list(self._sessions)


def _stub_api(monkeypatch, sessions):
    monkeypatch.setattr(
        commands_shared, "_get_api_client", lambda: (_FakeClient(sessions), {})
    )


def _stub_identity(monkeypatch, email):
    monkeypatch.setattr(
        commands_shared, "_resolve_creator_identity",
        lambda: ("user-self", email, "sender-sid"),
    )


def test_fallback_found_without_email_returns_caller_email(monkeypatch):
    _stub_api(monkeypatch, [
        {"session_id": RECIP_SID, "user_id": "user-self", "actor": {}},
    ])
    _stub_identity(monkeypatch, SENDER_EMAIL)
    email = commands_shared._resolve_recipient_email_via_self_sessions(RECIP_SID)
    assert email == SENDER_EMAIL


def test_fallback_found_with_email_prefers_row_email(monkeypatch):
    _stub_api(monkeypatch, [
        {"session_id": RECIP_SID, "user_id": "user-self",
         "actor": {"email": SENDER_EMAIL, "machine": "mac-1"}},
    ])
    _stub_identity(monkeypatch, "should-not-be-used@example.com")
    email = commands_shared._resolve_recipient_email_via_self_sessions(RECIP_SID)
    assert email == SENDER_EMAIL


def test_fallback_comember_without_email_stays_external(monkeypatch):
    _stub_api(monkeypatch, [
        {"session_id": RECIP_SID, "user_id": "user-OTHER", "actor": {}},
    ])
    _stub_identity(monkeypatch, SENDER_EMAIL)
    email = commands_shared._resolve_recipient_email_via_self_sessions(RECIP_SID)
    assert email == ""
    assert email != SENDER_EMAIL


def test_fallback_comember_with_email_returns_their_email(monkeypatch):
    _stub_api(monkeypatch, [
        {"session_id": RECIP_SID, "user_id": "user-OTHER",
         "actor": {"email": "other@example.com"}},
    ])
    _stub_identity(monkeypatch, SENDER_EMAIL)
    email = commands_shared._resolve_recipient_email_via_self_sessions(RECIP_SID)
    assert email == "other@example.com"
    assert email != SENDER_EMAIL


def test_fallback_not_found_returns_blank(monkeypatch):
    _stub_api(monkeypatch, [
        {"session_id": OTHER_SID, "user_id": "user-self",
         "actor": {"email": SENDER_EMAIL}},
    ])
    _stub_identity(monkeypatch, SENDER_EMAIL)
    email = commands_shared._resolve_recipient_email_via_self_sessions(RECIP_SID)
    assert email == ""


def test_fallback_api_failure_returns_blank(monkeypatch):
    def _boom():
        raise RuntimeError("no auth")
    monkeypatch.setattr(commands_shared, "_get_api_client", _boom)
    assert commands_shared._resolve_recipient_email_via_self_sessions(RECIP_SID) == ""


def test_fallback_empty_recipient_returns_blank(monkeypatch):
    called = {"n": 0}

    def _client():
        called["n"] += 1
        return (_FakeClient([]), {})

    monkeypatch.setattr(commands_shared, "_get_api_client", _client)
    assert commands_shared._resolve_recipient_email_via_self_sessions("") == ""
    assert called["n"] == 0


def _stub_discover(healthy_rows):
    class _M:
        @staticmethod
        def discover_and_aggregate(**kw):
            return list(healthy_rows)
    return _M


@pytest.fixture(autouse=True)
def _reset_env(monkeypatch):
    monkeypatch.delenv("BEACON_BUS_NO_LIVE_CHECK", raising=False)
    monkeypatch.delenv("BEACON_BUS_NO_AUTO_SWAP", raising=False)
    monkeypatch.delenv("BEACON_BUS_REFUSE_STALE", raising=False)


def test_live_row_without_email_backfills_via_fallback(monkeypatch, capsys):
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover([
        {"session_id": RECIP_SID, "user_id": "user-self", "actor": {"machine": "mac-1"}},
    ])
    _stub_api(monkeypatch, [
        {"session_id": RECIP_SID, "user_id": "user-self", "actor": {}},
    ])
    _stub_identity(monkeypatch, SENDER_EMAIL)
    new_recipient, notice, email = commands_shared._resolve_recipient_live(RECIP_SID, "dm")
    assert new_recipient == RECIP_SID
    assert notice is None
    assert email == SENDER_EMAIL
    capsys.readouterr()


def test_helper_import_failure_still_resolves_identity(monkeypatch):
    import importlib
    real_import = importlib.import_module

    def fake_import(name, *a, **k):
        if name == "beacon_cli.skills_helpers.dm_discover":
            raise ImportError("simulated: beacon_cli not on subprocess sys.path")
        return real_import(name, *a, **k)

    monkeypatch.setattr(importlib, "import_module", fake_import)
    monkeypatch.delenv("BEACON_BUS_NO_LIVE_CHECK", raising=False)
    _stub_api(monkeypatch, [
        {"session_id": RECIP_SID, "user_id": "user-self", "actor": {}},
    ])
    _stub_identity(monkeypatch, SENDER_EMAIL)
    _new, notice, email = commands_shared._resolve_recipient_live(RECIP_SID, "dm")
    assert email == SENDER_EMAIL


def test_no_live_check_env_still_resolves_identity(monkeypatch):
    monkeypatch.setenv("BEACON_BUS_NO_LIVE_CHECK", "1")
    _stub_api(monkeypatch, [
        {"session_id": RECIP_SID, "user_id": "user-self", "actor": {}},
    ])
    _stub_identity(monkeypatch, SENDER_EMAIL)
    _new, notice, email = commands_shared._resolve_recipient_live(RECIP_SID, "dm")
    assert email == SENDER_EMAIL


def test_live_row_with_email_does_not_call_fallback(monkeypatch, capsys):
    sys.modules["beacon_cli.skills_helpers.dm_discover"] = _stub_discover([
        {"session_id": RECIP_SID, "user_id": "user-self",
         "actor": {"email": SENDER_EMAIL}},
    ])

    def _should_not_be_called():
        raise AssertionError("fallback must not run when row has an email")

    monkeypatch.setattr(commands_shared, "_get_api_client", _should_not_be_called)
    new_recipient, notice, email = commands_shared._resolve_recipient_live(RECIP_SID, "dm")
    assert new_recipient == RECIP_SID
    assert email == SENDER_EMAIL
    capsys.readouterr()


def test_qualgate_off_env_does_not_change_gate(monkeypatch):
    monkeypatch.setenv("BEACON_QUALGATE_OFF", "1")
    cat_same, _ = _gate(SENDER_EMAIL, SENDER_EMAIL)
    cat_diff, _ = _gate(SENDER_EMAIL, OTHER_EMAIL)
    assert cat_same == dm_qualgate.CAT_NORMAL
    assert cat_diff == dm_qualgate.CAT_EXTERNAL
