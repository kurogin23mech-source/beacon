from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import session

MY_BCLAUDE_PID = 5000
ALIVE_CLAUDE_BRIDGE = 9001
ALIVE_CODEX_BRIDGE = 9002


def _write_claim(bridges_dir: Path, sid: str, *, pid: int, parent_pid: int,
                 agent_kind: str | None = None):
    bridges_dir.mkdir(parents=True, exist_ok=True)
    claim = {
        "session_id": sid, "pid": pid, "parent_pid": parent_pid,
        "cwd": str(bridges_dir.parent.parent), "started_at": "2026-07-08T00:00:00Z",
    }
    if agent_kind is not None:
        claim["agent_kind"] = agent_kind
    (bridges_dir / f"{sid}.json").write_text(json.dumps(claim), encoding="utf-8")


@pytest.fixture
def wired(tmp_path, monkeypatch):
    cwd_bridges = tmp_path / "A" / ".beacon" / "bridges"

    monkeypatch.setattr(session, "_get_ancestor_pids", lambda: {MY_BCLAUDE_PID})
    monkeypatch.setattr(
        session, "_pid_alive",
        lambda pid: pid in {ALIVE_CLAUDE_BRIDGE, ALIVE_CODEX_BRIDGE},
    )
    monkeypatch.setattr(session, "_bridges_dir", lambda: cwd_bridges)
    monkeypatch.setattr(session, "_bridge_claim_path",
                        lambda: tmp_path / "A" / ".beacon" / "bridge.json")
    monkeypatch.setattr(session, "_in_linked_worktree", lambda: False)
    monkeypatch.delenv("BEACON_BUS_SENDER", raising=False)
    monkeypatch.delenv("CLAUDECODE", raising=False)
    return cwd_bridges


def _seed_both_kinds(cwd_bridges: Path):
    _write_claim(cwd_bridges, "sv-CLAUDE", pid=ALIVE_CLAUDE_BRIDGE,
                 parent_pid=MY_BCLAUDE_PID, agent_kind="claude-code")
    _write_claim(cwd_bridges, "codex-1783398297606-65dbdb5e",
                 pid=ALIVE_CODEX_BRIDGE, parent_pid=MY_BCLAUDE_PID,
                 agent_kind="codex")


def test_claude_caller_resolves_claude_sid_not_codex(wired, monkeypatch):
    _seed_both_kinds(wired)
    monkeypatch.setenv("CLAUDECODE", "1")
    assert session.find_my_bridge_claim().get("session_id") == "sv-CLAUDE"


def test_codex_caller_resolves_codex_sid_not_claude(wired, monkeypatch):
    _seed_both_kinds(wired)
    monkeypatch.setenv("BEACON_BUS_SENDER", "codex-1783398297606-65dbdb5e")
    assert (session.find_my_bridge_claim().get("session_id")
            == "codex-1783398297606-65dbdb5e")


def test_codex_sender_prefix_wins_over_claudecode(wired, monkeypatch):
    _seed_both_kinds(wired)
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("BEACON_BUS_SENDER", "codex-1783398297606-65dbdb5e")
    assert (session.find_my_bridge_claim().get("session_id")
            == "codex-1783398297606-65dbdb5e")


def test_claude_caller_skips_lone_codex_claim(wired, monkeypatch):
    _write_claim(wired, "codex-XYZ", pid=ALIVE_CODEX_BRIDGE,
                 parent_pid=MY_BCLAUDE_PID, agent_kind="codex")
    monkeypatch.setenv("CLAUDECODE", "1")
    assert session.find_my_bridge_claim() == {}


def test_codex_caller_skips_lone_claude_claim(wired, monkeypatch):
    _write_claim(wired, "sv-ONLY", pid=ALIVE_CLAUDE_BRIDGE,
                 parent_pid=MY_BCLAUDE_PID, agent_kind="claude-code")
    monkeypatch.setenv("BEACON_BUS_SENDER", "codex-abc")
    assert session.find_my_bridge_claim() == {}


def test_legacy_claim_without_agent_kind_adopted_by_claude_caller(wired, monkeypatch):
    _write_claim(wired, "sv-LEGACY", pid=ALIVE_CLAUDE_BRIDGE,
                 parent_pid=MY_BCLAUDE_PID, agent_kind=None)
    monkeypatch.setenv("CLAUDECODE", "1")
    assert session.find_my_bridge_claim().get("session_id") == "sv-LEGACY"


def test_legacy_claim_without_agent_kind_adopted_by_codex_caller(wired, monkeypatch):
    _write_claim(wired, "sv-LEGACY", pid=ALIVE_CLAUDE_BRIDGE,
                 parent_pid=MY_BCLAUDE_PID, agent_kind=None)
    monkeypatch.setenv("BEACON_BUS_SENDER", "codex-abc")
    assert session.find_my_bridge_claim().get("session_id") == "sv-LEGACY"


def test_unknown_caller_falls_back_to_pidtree_for_kinded_claim(wired, monkeypatch):
    _write_claim(wired, "sv-SOLE", pid=ALIVE_CLAUDE_BRIDGE,
                 parent_pid=MY_BCLAUDE_PID, agent_kind="claude-code")
    assert session.find_my_bridge_claim().get("session_id") == "sv-SOLE"


def test_caller_agent_kind_detects_codex_sender(monkeypatch):
    monkeypatch.delenv("CLAUDECODE", raising=False)
    monkeypatch.setenv("BEACON_BUS_SENDER", "codex-123-abc")
    assert session._caller_agent_kind() == "codex"


def test_caller_agent_kind_detects_claude_code(monkeypatch):
    monkeypatch.delenv("BEACON_BUS_SENDER", raising=False)
    monkeypatch.setenv("CLAUDECODE", "1")
    assert session._caller_agent_kind() == "claude-code"


def test_caller_agent_kind_unknown_when_no_signal(monkeypatch):
    monkeypatch.delenv("BEACON_BUS_SENDER", raising=False)
    monkeypatch.delenv("CLAUDECODE", raising=False)
    assert session._caller_agent_kind() == ""


def test_caller_agent_kind_non_codex_sender_not_codex(monkeypatch):
    monkeypatch.setenv("BEACON_BUS_SENDER", "sv-999")
    monkeypatch.setenv("CLAUDECODE", "1")
    assert session._caller_agent_kind() == "claude-code"


@pytest.mark.parametrize("claim_kind,caller_kind,expected", [
    ("", "", True),
    ("", "codex", True),
    ("", "claude-code", True),
    ("codex", "codex", True),
    ("claude-code", "claude-code", True),
    ("codex", "claude-code", False),
    ("claude-code", "codex", False),
    ("codex", "", True),
    ("claude-code", "", True),
])
def test_claim_kind_matches_caller_matrix(claim_kind, caller_kind, expected):
    assert session._claim_kind_matches_caller(claim_kind, caller_kind) is expected


@pytest.fixture
def pointer_wired(monkeypatch):
    codex_sid = "codex-1783398297606-65dbdb5e"
    monkeypatch.setattr(session, "read_bridge_session", lambda: {})
    monkeypatch.setattr(session, "read_codex_session_pointer", lambda: codex_sid)
    monkeypatch.setattr(session, "get_session_id", lambda: "sv-MINTED-FRESH")
    monkeypatch.delenv("BEACON_BUS_SENDER", raising=False)
    monkeypatch.delenv("CLAUDECODE", raising=False)
    return codex_sid


def test_claude_caller_does_not_adopt_codex_pointer(pointer_wired, monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")
    assert session.resolve_active_session_id() == "sv-MINTED-FRESH"


def test_codex_caller_still_adopts_codex_pointer(pointer_wired, monkeypatch):
    codex_sid = pointer_wired
    monkeypatch.setenv("BEACON_BUS_SENDER", codex_sid)
    assert session.resolve_active_session_id() == codex_sid


def test_unknown_caller_still_adopts_codex_pointer(pointer_wired):
    codex_sid = pointer_wired
    assert session.resolve_active_session_id() == codex_sid


def test_bridge_claim_still_wins_over_pointer(monkeypatch):
    monkeypatch.setattr(session, "read_bridge_session",
                        lambda: {"session_id": "sv-WARM"})
    monkeypatch.setattr(session, "read_codex_session_pointer",
                        lambda: "codex-SHOULD-NOT-REACH")
    monkeypatch.setenv("CLAUDECODE", "1")
    assert session.resolve_active_session_id() == "sv-WARM"
