from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands
import session


def test_session_id_prefers_bridge_claim(monkeypatch, capsys):
    monkeypatch.setattr(session, "resolve_active_session_id",
                        lambda: "sv-BRIDGE")
    monkeypatch.setattr(session, "get_session_id",
                        lambda: "sv-ORPHAN-CWD")
    commands.cmd_session_id()
    assert capsys.readouterr().out.strip() == "sv-BRIDGE"


def test_session_id_falls_through_to_mint_when_no_claim(monkeypatch, capsys):
    monkeypatch.setattr(session, "resolve_active_session_id", lambda: "")
    monkeypatch.setattr(session, "get_session_id", lambda: "sv-MINTED")
    commands.cmd_session_id()
    assert capsys.readouterr().out.strip() == "sv-MINTED"
