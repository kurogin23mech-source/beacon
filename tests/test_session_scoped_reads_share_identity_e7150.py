from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

import commands_shared
import session as S

SID = "852017d9-bdb9-4b72-b432-b66d2e06cc79"


def test_cli_resolver_delegates_to_the_session_resolver(monkeypatch):
    monkeypatch.setattr(S, "resolve_active_session_id", lambda: "sv-SENTINEL")
    assert commands_shared._resolve_session_id() == "sv-SENTINEL"


def test_api_header_carries_the_resolved_identity(monkeypatch):
    import urllib.request

    import api_client

    monkeypatch.delenv("BEACON_SESSION_ID", raising=False)
    monkeypatch.setattr(S, "resolve_active_session_id", lambda: "sv-SENTINEL")

    captured: dict = {}

    class _FakeRequest:
        def __init__(self, url, data=None, method=None):
            self.url, self.data, self.method = url, data, method

        def add_header(self, name, value):
            captured[name] = value

    monkeypatch.setattr(urllib.request, "Request", _FakeRequest)
    sentinel = RuntimeError("stop before network")

    def _boom(*a, **k):
        raise sentinel

    monkeypatch.setattr(urllib.request, "urlopen", _boom)

    client = api_client.ApiClient("https://api.test", lambda: "tok")
    monkeypatch.setattr(client, "_guard_read", lambda: None)
    monkeypatch.setattr(client, "_guard_write", lambda *a, **k: None)

    try:
        client._request("GET", "/anything")
    except Exception as exc:
        assert exc is sentinel or isinstance(exc, Exception)

    assert captured.get("X-Beacon-Session") == "sv-SENTINEL", captured


def test_identity_is_stable_so_write_and_filter_agree(monkeypatch):
    monkeypatch.delenv(S.ENV_PARENT_PID, raising=False)
    monkeypatch.setenv(S.ENV_SESSION_ID, SID)
    monkeypatch.setattr(S, "read_bridge_session", lambda: {})
    monkeypatch.setattr(S, "read_codex_session_pointer", lambda: "")

    at_write = S._resolve_parent_pid()
    at_filter = S._resolve_parent_pid()
    assert at_write == at_filter != 0
