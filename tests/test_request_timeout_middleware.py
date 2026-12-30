from __future__ import annotations

import asyncio
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))


@pytest.fixture
def app_module(monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    monkeypatch.delenv("BEACON_AUTH_PROVIDER", raising=False)
    if "app" in sys.modules:
        del sys.modules["app"]
    return importlib.import_module("app")


def _build_client(app_module, timeout):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.add_middleware(app_module.RequestTimeoutMiddleware, timeout=timeout)

    @app.get("/fast")
    async def fast():
        return {"ok": True}

    @app.get("/slow")
    async def slow():
        await asyncio.sleep(1.0)
        return {"ok": True}

    return TestClient(app, raise_server_exceptions=False)


def test_slow_request_returns_504(app_module):
    client = _build_client(app_module, timeout=0.2)
    resp = client.get("/slow")
    assert resp.status_code == 504
    assert resp.json()["detail"].startswith("Request timed out after")


def test_fast_request_passes(app_module):
    client = _build_client(app_module, timeout=0.2)
    resp = client.get("/fast")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True


def test_zero_timeout_disables_cap(app_module):
    client = _build_client(app_module, timeout=0.0)
    resp = client.get("/slow")
    assert resp.status_code == 200


def test_default_timeout_is_bounded(app_module):
    assert app_module._REQUEST_TIMEOUT > 0
