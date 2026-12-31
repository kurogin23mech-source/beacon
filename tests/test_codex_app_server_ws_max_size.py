from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
CLIENT_DIR = REPO_ROOT / "plugins" / "beacon" / "scripts"


def _load_client():
    if str(CLIENT_DIR) not in sys.path:
        sys.path.insert(0, str(CLIENT_DIR))
    pytest.importorskip("websockets.sync.client")
    import beacon_codex_app_server_client as ac

    return ac


def test_remote_connect_raises_max_size(monkeypatch):
    ac = _load_client()

    captured: dict = {}

    def fake_connect(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return object()

    monkeypatch.setattr("websockets.sync.client.connect", fake_connect)

    handle = ac.start_app_server(remote_url="ws://127.0.0.1:12345")

    assert handle.ws is not None
    assert captured["kwargs"].get("max_size", 2 ** 20) > 2 ** 20
    assert captured["kwargs"]["max_size"] == ac._WS_MAX_SIZE
    assert captured["kwargs"].get("ping_interval", "unset") is None


def test_remote_connect_missing_websockets_raises_actionable(monkeypatch):
    ac = _load_client()

    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name.startswith("websockets"):
            raise ModuleNotFoundError(f"No module named '{name}'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    with pytest.raises(ModuleNotFoundError) as excinfo:
        ac.start_app_server(remote_url="ws://127.0.0.1:12345")

    msg = str(excinfo.value)
    assert "websockets" in msg
    assert "pip install websockets" in msg
    assert "pull-only" in msg
