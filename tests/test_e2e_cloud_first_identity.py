import json
import os
import sys
import types
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "lib"))
sys.path.insert(0, str(REPO_ROOT / "server"))

import session


class _ServerSim:
    def __init__(self):
        self.machine_seq = 0
        self.session_seq = 0
        self.machines: dict[tuple[str, str], str] = {}
        self.sessions: dict[tuple[str, str, int], str] = {}
        self.heartbeats: dict[str, int] = {}

    def me_upsert_machine(self, fingerprint, *, hostname="", agent=""):
        key = ("user-1", fingerprint)
        if key in self.machines:
            return {
                "machine_id": self.machines[key],
                "minted": False,
                "fingerprint": fingerprint,
            }
        self.machine_seq += 1
        mid = f"mc-{self.machine_seq:08d}"
        self.machines[key] = mid
        return {
            "machine_id": mid,
            "minted": True,
            "fingerprint": fingerprint,
        }

    def me_heartbeat(self, project_id, machine_id, parent_pid, **kw):
        key = (project_id, machine_id, parent_pid)
        if key in self.sessions:
            sid = self.sessions[key]
            self.heartbeats[sid] = self.heartbeats.get(sid, 0) + 1
            return {
                "session_id": sid,
                "minted": False,
                "last_heartbeat_at": "2026-06-12T00:00:00Z",
                "created_at": "2026-06-12T00:00:00Z",
            }
        self.session_seq += 1
        sid = f"sv-{machine_id[3:]}-{parent_pid}-{self.session_seq:04d}"
        self.sessions[key] = sid
        self.heartbeats[sid] = 1
        return {
            "session_id": sid,
            "minted": True,
            "last_heartbeat_at": "2026-06-12T00:00:00Z",
            "created_at": "2026-06-12T00:00:00Z",
        }


@pytest.fixture
def sim(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / ".beacon").mkdir()
    (proj / ".beacon" / "cloud.json").write_text(
        json.dumps({"project_id": "proj-e2e", "api_url": "https://test"})
    )
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.chdir(proj)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv(session.ENV_USE_CLOUD_FIRST, "1")
    monkeypatch.delenv(session.ENV_FORCE_MINT, raising=False)
    monkeypatch.delenv(session.ENV_SESSION_ID, raising=False)

    server = _ServerSim()
    fake_mod = types.ModuleType("commands")
    fake_mod._get_api_client = lambda: (server, {})
    monkeypatch.setitem(sys.modules, "commands", fake_mod)

    machine_path = home / ".beacon" / "machine.json"
    if machine_path.exists():
        machine_path.unlink()
    return server


def test_e2e_distinct_terminals_get_distinct_sids(sim, monkeypatch):
    monkeypatch.setenv(session.ENV_PARENT_PID, "111")
    r1 = session.get_or_mint_session()
    assert r1["source"] == "server_minted"
    sid_t1 = r1["session_id"]

    monkeypatch.setenv(session.ENV_PARENT_PID, "222")
    r2 = session.get_or_mint_session()
    assert r2["source"] == "server_minted"
    sid_t2 = r2["session_id"]

    assert sid_t1 != sid_t2
    assert r1["machine_id"] == r2["machine_id"]


def test_e2e_same_terminal_restart_keeps_sid(sim, monkeypatch):
    monkeypatch.setenv("BEACON_SESSION_CLOUD_MINT_TTL_SECONDS", "0")
    monkeypatch.setenv(session.ENV_PARENT_PID, "333")
    r1 = session.get_or_mint_session()
    sid_first = r1["session_id"]

    r2 = session.get_or_mint_session()
    sid_second = r2["session_id"]
    assert sid_first == sid_second
    assert sim.heartbeats[sid_first] >= 2


def test_e2e_cross_machine_distinct_sids(sim, monkeypatch):
    import agent as _agent_mod
    monkeypatch.setattr(_agent_mod, "get_actor", lambda: {"machine": "mac-host"})
    monkeypatch.setenv(session.ENV_PARENT_PID, "444")
    r_mac = session.get_or_mint_session()
    sid_mac = r_mac["session_id"]
    mid_mac = r_mac["machine_id"]

    (Path.home() / ".beacon" / "machine.json").unlink()
    monkeypatch.setattr(_agent_mod, "get_actor", lambda: {"machine": "win-host"})
    r_win = session.get_or_mint_session()
    sid_win = r_win["session_id"]
    mid_win = r_win["machine_id"]

    assert mid_mac != mid_win
    assert sid_mac != sid_win


def test_e2e_server_outage_falls_back_to_legacy(sim, monkeypatch):
    def _broken():
        raise ConnectionError("network down")

    fake_mod = types.ModuleType("commands")
    fake_mod._get_api_client = _broken
    monkeypatch.setitem(sys.modules, "commands", fake_mod)
    monkeypatch.setenv(session.ENV_PARENT_PID, "555")

    result = session.get_or_mint_session()
    assert result["session_id"]
    assert result["source"] != "server_minted"


def test_e2e_machine_cache_persists_across_calls(sim, monkeypatch):
    import agent as _agent_mod
    monkeypatch.setattr(_agent_mod, "get_actor", lambda: {"machine": "host-x"})
    monkeypatch.setenv(session.ENV_PARENT_PID, "666")

    session.get_or_mint_session()
    cache_path = Path.home() / ".beacon" / "machine.json"
    assert cache_path.exists()
    cached = json.loads(cache_path.read_text())
    assert cached["machine_id"].startswith("mc-")
    machine_id_first = cached["machine_id"]

    initial_machine_count = len(sim.machines)
    session.get_or_mint_session()
    assert len(sim.machines) == initial_machine_count
    cached2 = json.loads(cache_path.read_text())
    assert cached2["machine_id"] == machine_id_first
