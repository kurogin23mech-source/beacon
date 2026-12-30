import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "lib"))

import api_client


@pytest.fixture(autouse=True)
def _reset_circuit(monkeypatch):
    api_client._circuit_reset_for_tests()
    monkeypatch.delenv(api_client._CIRCUIT_LOCK_ENV, raising=False)
    monkeypatch.delenv(api_client._CIRCUIT_WINDOW_ENV, raising=False)
    monkeypatch.delenv(api_client._CIRCUIT_THRESHOLD_ENV, raising=False)
    monkeypatch.delenv(api_client._CIRCUIT_COOLDOWN_ENV, raising=False)
    yield
    api_client._circuit_reset_for_tests()


def _fake_urlopen_that_always_429(*args, **kwargs):
    raise urllib.error.HTTPError(
        url="http://test/", code=429, msg="Rate exceeded", hdrs=None,
        fp=_FakeReadable(b'{"detail": "too fast"}'),
    )


class _FakeReadable:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self):
        return self._payload

    def close(self):
        pass


def _client() -> api_client.ApiClient:
    return api_client.ApiClient("http://beacon-api.test", token="")


def test_third_429_opens_the_circuit(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen_that_always_429)
    c = _client()

    for _ in range(3):
        with pytest.raises(RuntimeError, match="API error 429"):
            c.get("/api/heartbeat")

    with pytest.raises(RuntimeError, match="circuit open"):
        c.get("/api/heartbeat")


def test_open_circuit_raises_without_network_call(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen_that_always_429)
    c = _client()
    for _ in range(3):
        with pytest.raises(RuntimeError, match="API error 429"):
            c.get("/api/heartbeat")

    calls = {"n": 0}

    def _boom(*a, **k):
        calls["n"] += 1
        return _fake_urlopen_that_always_429(*a, **k)

    monkeypatch.setattr(urllib.request, "urlopen", _boom)
    with pytest.raises(RuntimeError, match="circuit open"):
        c.get("/api/heartbeat")
    assert calls["n"] == 0, "circuit-open call must NOT reach urlopen"


def test_cooldown_elapses_and_call_resumes(monkeypatch):
    monkeypatch.setenv(api_client._CIRCUIT_COOLDOWN_ENV, "0.15")
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen_that_always_429)
    c = _client()
    for _ in range(3):
        with pytest.raises(RuntimeError, match="API error 429"):
            c.get("/api/heartbeat")
    with pytest.raises(RuntimeError, match="circuit open"):
        c.get("/api/heartbeat")

    time.sleep(0.20)
    with pytest.raises(RuntimeError, match="API error 429"):
        c.get("/api/heartbeat")


def test_disable_env_makes_the_breaker_inert(monkeypatch):
    monkeypatch.setenv(api_client._CIRCUIT_LOCK_ENV, "1")
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen_that_always_429)
    c = _client()

    for _ in range(10):
        with pytest.raises(RuntimeError, match="API error 429"):
            c.get("/api/heartbeat")


def test_stale_429s_outside_window_do_not_count(monkeypatch):
    monkeypatch.setenv(api_client._CIRCUIT_WINDOW_ENV, "0.1")
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen_that_always_429)
    c = _client()

    with pytest.raises(RuntimeError, match="API error 429"):
        c.get("/api/heartbeat")
    time.sleep(0.15)

    with pytest.raises(RuntimeError, match="API error 429"):
        c.get("/api/heartbeat")
    with pytest.raises(RuntimeError, match="API error 429"):
        c.get("/api/heartbeat")

    with pytest.raises(RuntimeError, match="API error 429"):
        c.get("/api/heartbeat")
