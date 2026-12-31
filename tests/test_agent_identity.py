from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import agent


@pytest.fixture
def project_dir(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        beacon_dir = Path(tmp) / ".beacon"
        beacon_dir.mkdir()
        monkeypatch.chdir(tmp)
        monkeypatch.delenv("BEACON_AGENT_PARENT", raising=False)
        monkeypatch.delenv("BEACON_AGENT_CHILD_ID", raising=False)
        monkeypatch.delenv("BEACON_AGENT_KIND", raising=False)
        for _k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CODEX_HOME"):
            monkeypatch.delenv(_k, raising=False)
        for _k in [k for k in list(os.environ) if k.startswith("CODEX_")]:
            monkeypatch.delenv(_k, raising=False)
        yield Path(tmp)


def _write_agent_json(project_dir: Path, payload):
    p = project_dir / ".beacon" / "agent.json"
    p.write_text(json.dumps(payload), encoding="utf-8")


def test_get_machine_returns_hostname(project_dir):
    assert agent.get_machine() == socket.gethostname() or agent.get_machine() == "unknown"


def test_no_agent_json_returns_empty_dict(project_dir):
    assert agent.read_agent_config() == {}


def test_valid_agent_json_is_parsed(project_dir):
    _write_agent_json(project_dir, {"name": "mac-claude"})
    assert agent.read_agent_config() == {"name": "mac-claude"}


def test_malformed_agent_json_degrades_to_empty(project_dir):
    (project_dir / ".beacon" / "agent.json").write_text(
        "{not valid json", encoding="utf-8"
    )
    assert agent.read_agent_config() == {}


def test_non_object_agent_json_is_ignored(project_dir):
    (project_dir / ".beacon" / "agent.json").write_text("[1,2,3]", encoding="utf-8")
    assert agent.read_agent_config() == {}


def test_get_agent_falls_back_to_hostname(project_dir):
    assert agent.get_agent() == socket.gethostname() or agent.get_agent() == "unknown"


def test_get_agent_uses_agent_json_name(project_dir):
    _write_agent_json(project_dir, {"name": "mac-claude"})
    assert agent.get_agent() == "mac-claude"


def test_agent_json_name_trimmed(project_dir):
    _write_agent_json(project_dir, {"name": "  mac-claude  "})
    assert agent.get_agent() == "mac-claude"


def test_empty_agent_json_name_falls_back_to_hostname(project_dir):
    _write_agent_json(project_dir, {"name": "   "})
    assert agent.get_agent() == socket.gethostname() or agent.get_agent() == "unknown"


def test_subagent_parent_env_produces_dispatch_suffix(project_dir, monkeypatch):
    _write_agent_json(project_dir, {"name": "mac-claude"})
    monkeypatch.setenv("BEACON_AGENT_PARENT", "mac-claude")
    name = agent.get_agent()
    assert name.startswith("mac-claude.dispatch-")
    assert agent.get_agent() == name


def test_subagent_child_id_overrides_pid(project_dir, monkeypatch):
    monkeypatch.setenv("BEACON_AGENT_PARENT", "mac-claude")
    monkeypatch.setenv("BEACON_AGENT_CHILD_ID", "dispatch-1")
    assert agent.get_agent() == "mac-claude.dispatch-1"


def test_subagent_parent_overrides_local_agent_json(project_dir, monkeypatch):
    _write_agent_json(project_dir, {"name": "windows-claude"})
    monkeypatch.setenv("BEACON_AGENT_PARENT", "mac-claude")
    monkeypatch.setenv("BEACON_AGENT_CHILD_ID", "dispatch-2")
    assert agent.get_agent() == "mac-claude.dispatch-2"


def test_blank_parent_env_does_not_trigger_suffix(project_dir, monkeypatch):
    _write_agent_json(project_dir, {"name": "mac-claude"})
    monkeypatch.setenv("BEACON_AGENT_PARENT", "   ")
    assert agent.get_agent() == "mac-claude"


def test_get_actor_returns_machine_and_agent(project_dir):
    _write_agent_json(project_dir, {"name": "mac-claude"})
    actor = agent.get_actor()
    assert set(actor.keys()) == {"machine", "agent"}
    assert actor["agent"] == "mac-claude"
    assert actor["machine"]


def test_get_actor_with_subagent_shows_dispatch_chain(project_dir, monkeypatch):
    monkeypatch.setenv("BEACON_AGENT_PARENT", "mac-claude")
    monkeypatch.setenv("BEACON_AGENT_CHILD_ID", "dispatch-3")
    actor = agent.get_actor()
    assert actor["agent"] == "mac-claude.dispatch-3"
    assert actor["machine"]


def test_explicit_env_kind_suffixes_machine(project_dir, monkeypatch):
    monkeypatch.setenv("BEACON_AGENT_KIND", "codex")
    assert agent.get_agent() == f"{socket.gethostname()}-codex"


def test_env_kind_beats_agent_json_kind(project_dir, monkeypatch):
    _write_agent_json(project_dir, {"kind": "codex", "kind_source": "install-time"})
    monkeypatch.setenv("BEACON_AGENT_KIND", "claude")
    assert agent.get_agent() == f"{socket.gethostname()}-claude"


def test_agent_json_kind_persist_path(project_dir):
    agent.persist_agent_kind("codex", source="install-time")
    cfg = agent.read_agent_config()
    assert cfg["kind"] == "codex" and cfg["kind_source"] == "install-time"
    assert agent.get_agent() == f"{socket.gethostname()}-codex"


def test_runtime_marker_path(project_dir, monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")
    assert agent.get_agent() == f"{socket.gethostname()}-claude"


def test_no_signal_falls_back_to_bare_hostname(project_dir):
    assert agent.get_agent() == socket.gethostname()


def test_explicit_name_overrides_kind(project_dir, monkeypatch):
    _write_agent_json(project_dir, {"name": "my-box", "kind": "codex"})
    monkeypatch.setenv("BEACON_AGENT_KIND", "claude")
    assert agent.get_agent() == "my-box"


def test_unknown_env_kind_is_ignored(project_dir, monkeypatch):
    monkeypatch.setenv("BEACON_AGENT_KIND", "banana")
    assert agent.get_agent() == socket.gethostname()
