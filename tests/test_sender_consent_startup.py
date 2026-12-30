from __future__ import annotations

import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import app as app_module


def _run_startup_guard() -> None:
    asyncio.get_event_loop().run_until_complete(
        app_module._verify_sender_consent_configured()
    )


@pytest.fixture
def _restore_auth_flag():
    original = app_module._auth_enabled
    yield
    app_module._auth_enabled = original


@pytest.fixture(autouse=True)
def _clean_consent_env(monkeypatch):
    monkeypatch.delenv("BEACON_SENDER_CONSENT_ENABLED", raising=False)
    monkeypatch.delenv("BEACON_SENDER_CONSENT_ALLOW_DISABLED", raising=False)
    yield


def test_startup_refuses_when_auth_enabled_and_consent_disabled(
    monkeypatch, _restore_auth_flag
):
    app_module._auth_enabled = True
    with pytest.raises(RuntimeError, match="BEACON_SENDER_CONSENT_ENABLED"):
        _run_startup_guard()


def test_startup_refuses_when_consent_flag_not_exactly_one(
    monkeypatch, _restore_auth_flag
):
    monkeypatch.setenv("BEACON_SENDER_CONSENT_ENABLED", "true")
    app_module._auth_enabled = True
    with pytest.raises(RuntimeError, match="BEACON_SENDER_CONSENT_ENABLED"):
        _run_startup_guard()


def test_startup_allows_production_with_consent_enabled(
    monkeypatch, _restore_auth_flag
):
    monkeypatch.setenv("BEACON_SENDER_CONSENT_ENABLED", "1")
    app_module._auth_enabled = True
    _run_startup_guard()


def test_startup_allows_production_with_explicit_optout(
    monkeypatch, _restore_auth_flag, caplog
):
    monkeypatch.setenv("BEACON_SENDER_CONSENT_ALLOW_DISABLED", "1")
    app_module._auth_enabled = True
    import logging

    with caplog.at_level(logging.WARNING):
        _run_startup_guard()
    assert any(
        "sender-consent enforcement is DISABLED" in r.message
        for r in caplog.records
    ), "expected a loud WARNING when consent is disabled via explicit opt-out"


def test_startup_allows_dev_mode_with_consent_disabled(
    monkeypatch, _restore_auth_flag, caplog
):
    import logging

    app_module._auth_enabled = False
    with caplog.at_level(logging.INFO):
        _run_startup_guard()
    assert any(
        "sender-consent enforcement inactive" in r.message
        for r in caplog.records
    ), "dev-posture skip must emit an observable INFO log, not be silent"


def test_optout_ignored_when_consent_actually_enabled(
    monkeypatch, _restore_auth_flag, caplog
):
    monkeypatch.setenv("BEACON_SENDER_CONSENT_ENABLED", "1")
    monkeypatch.setenv("BEACON_SENDER_CONSENT_ALLOW_DISABLED", "1")
    app_module._auth_enabled = True
    import logging

    with caplog.at_level(logging.WARNING):
        _run_startup_guard()
    assert not any(
        "sender-consent enforcement is DISABLED" in r.message
        for r in caplog.records
    ), "no disabled-warning should fire when consent is enabled"
