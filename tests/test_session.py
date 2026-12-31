from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import session


def test_env_session_id_wins(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".beacon").mkdir()
    monkeypatch.setenv(session.ENV_SESSION_ID, "abc-123-uuid")
    assert session.get_session_id() == "abc-123-uuid"
    marker = tmp_path / ".beacon" / "session.json"
    assert marker.exists()
    data = json.loads(marker.read_text(encoding="utf-8"))
    assert data["session_id"] == "abc-123-uuid"
    assert data["source"] == "claude_code_env"


def test_env_session_id_stripped(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".beacon").mkdir()
    monkeypatch.setenv(session.ENV_SESSION_ID, "  spaced-id  ")
    assert session.get_session_id() == "spaced-id"


def test_minted_when_no_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".beacon").mkdir()
    monkeypatch.delenv(session.ENV_SESSION_ID, raising=False)
    sid = session.get_session_id()
    assert sid
    marker = tmp_path / ".beacon" / "session.json"
    assert marker.exists()
    data = json.loads(marker.read_text(encoding="utf-8"))
    assert data["session_id"] == sid
    assert data["source"] == "minted"


def test_minted_id_is_reused(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".beacon").mkdir()
    monkeypatch.delenv(session.ENV_SESSION_ID, raising=False)
    first = session.get_session_id()
    second = session.get_session_id()
    assert first == second


def test_empty_env_falls_back_to_mint(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".beacon").mkdir()
    monkeypatch.setenv(session.ENV_SESSION_ID, "   ")
    sid = session.get_session_id()
    assert sid and sid.strip() == sid
    data = json.loads((tmp_path / ".beacon" / "session.json").read_text(encoding="utf-8"))
    assert data["source"] == "minted"


def test_env_id_swap_replaces_marker(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".beacon").mkdir()
    monkeypatch.setenv(session.ENV_SESSION_ID, "first-id")
    assert session.get_session_id() == "first-id"
    monkeypatch.setenv(session.ENV_SESSION_ID, "second-id")
    assert session.get_session_id() == "second-id"
    data = json.loads((tmp_path / ".beacon" / "session.json").read_text(encoding="utf-8"))
    assert data["session_id"] == "second-id"


def test_env_id_persists_through_heartbeat(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".beacon").mkdir()
    monkeypatch.setenv(session.ENV_SESSION_ID, "stable-env-id")
    first = session.update_last_active()
    second = session.update_last_active()
    assert first["session_id"] == "stable-env-id"
    assert second["session_id"] == "stable-env-id"
    assert second["source"] == "claude_code_env"
