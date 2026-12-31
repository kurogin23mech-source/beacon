from __future__ import annotations

import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import app as app_module
import envelope as envelope_mod


def _run_startup_guard() -> None:
    asyncio.get_event_loop().run_until_complete(
        app_module._verify_envelope_secret_configured()
    )


@pytest.fixture
def _restore_auth_flag():
    original = app_module._auth_enabled
    yield
    app_module._auth_enabled = original


def test_startup_refuses_when_auth_enabled_and_secret_unset(
    monkeypatch, _restore_auth_flag
):
    monkeypatch.delenv("BEACON_ENVELOPE_SECRET", raising=False)
    app_module._auth_enabled = True

    assert envelope_mod.is_using_dev_fallback() is True
    with pytest.raises(RuntimeError, match="BEACON_ENVELOPE_SECRET"):
        _run_startup_guard()


def test_startup_refuses_when_auth_enabled_and_secret_is_dev_placeholder(
    monkeypatch, _restore_auth_flag
):
    monkeypatch.setenv(
        "BEACON_ENVELOPE_SECRET", envelope_mod._DEV_FALLBACK_SECRET
    )
    app_module._auth_enabled = True

    assert envelope_mod.is_using_dev_fallback() is True
    with pytest.raises(RuntimeError, match="BEACON_ENVELOPE_SECRET"):
        _run_startup_guard()


def test_startup_allows_dev_mode_with_fallback_secret(
    monkeypatch, _restore_auth_flag
):
    monkeypatch.delenv("BEACON_ENVELOPE_SECRET", raising=False)
    app_module._auth_enabled = False

    assert envelope_mod.is_using_dev_fallback() is True
    _run_startup_guard()


def test_startup_allows_production_with_real_secret(
    monkeypatch, _restore_auth_flag
):
    monkeypatch.setenv(
        "BEACON_ENVELOPE_SECRET", "a-real-random-32-byte-secret-xxxxxxxxxxxx"
    )
    app_module._auth_enabled = True

    assert envelope_mod.is_using_dev_fallback() is False
    _run_startup_guard()


def test_startup_allows_dev_mode_with_real_secret(
    monkeypatch, _restore_auth_flag
):
    monkeypatch.setenv("BEACON_ENVELOPE_SECRET", "some-dev-secret-also-fine")
    app_module._auth_enabled = False

    assert envelope_mod.is_using_dev_fallback() is False
    _run_startup_guard()


def test_is_using_dev_fallback_when_env_var_unset(monkeypatch):
    monkeypatch.delenv("BEACON_ENVELOPE_SECRET", raising=False)
    assert envelope_mod.is_using_dev_fallback() is True


def test_is_using_dev_fallback_when_env_var_empty(monkeypatch):
    monkeypatch.setenv("BEACON_ENVELOPE_SECRET", "")
    assert envelope_mod.is_using_dev_fallback() is True


def test_is_using_dev_fallback_when_env_var_matches_placeholder(monkeypatch):
    monkeypatch.setenv(
        "BEACON_ENVELOPE_SECRET", envelope_mod._DEV_FALLBACK_SECRET
    )
    assert envelope_mod.is_using_dev_fallback() is True


def test_is_using_dev_fallback_false_for_real_secret(monkeypatch):
    monkeypatch.setenv("BEACON_ENVELOPE_SECRET", "real-secret-xyz")
    assert envelope_mod.is_using_dev_fallback() is False
