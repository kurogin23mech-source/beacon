import importlib
import json
import os
import sys
import time

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def app_module(monkeypatch, tmp_path):
    monkeypatch.setenv("BEACON_CLI_TOKEN_SECRET", "test-secret-e2298")
    repo_root = os.path.join(os.path.dirname(__file__), "..")
    sys.path.insert(0, os.path.join(repo_root, "server"))
    if "app" in sys.modules:
        del sys.modules["app"]
    app_mod = importlib.import_module("app")
    return app_mod


def test_exchange_with_auth_disabled_returns_bcli_token(app_module, monkeypatch):
    monkeypatch.setattr(app_module, "_auth_enabled", False)
    client = TestClient(app_module.app)
    res = client.post("/api/auth/exchange-cli-token")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "ok"
    cli_token = body["id_token"]
    assert cli_token.startswith("bcli."), cli_token

    claims = app_module._verify_cli_token(cli_token)
    assert claims is not None, "bcli token failed self-verification"
    assert claims.get("sub") == "dev"
    assert claims.get("email") == "dev@local"

    now = int(time.time())
    expiry = int(body["token_expiry"])
    delta_days = (expiry - now) / 86400
    assert 29 < delta_days < 31, f"expected ~30-day TTL, got {delta_days:.2f} days"


def test_exchange_without_auth_header_returns_401(app_module, monkeypatch):
    monkeypatch.setattr(app_module, "_auth_enabled", True)
    client = TestClient(app_module.app)
    res = client.post("/api/auth/exchange-cli-token")
    assert res.status_code in (401, 403), (
        f"expected anonymous request to be rejected, got {res.status_code}: {res.text}"
    )


def test_exchange_returns_bcli_token_that_verifies_on_subsequent_call(
    app_module, monkeypatch
):
    monkeypatch.setattr(app_module, "_auth_enabled", False)
    client = TestClient(app_module.app)
    res = client.post("/api/auth/exchange-cli-token")
    assert res.status_code == 200
    cli_token = res.json()["id_token"]
    assert cli_token.startswith("bcli.")

    claims = app_module._verify_cli_token(cli_token)
    assert claims is not None
    assert claims["sub"] == "dev"
    assert claims["exp"] > time.time() + 86400 * 29


def test_make_cli_token_helper_lifetime_is_30_days(app_module):
    assert app_module._CLI_TOKEN_LIFETIME == 86400 * 30
