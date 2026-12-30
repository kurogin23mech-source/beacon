from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIB = REPO / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

import untrusted_turn as ut

GATE = REPO / "bin" / "beacon-untrusted-tool-gate.py"
VET = REPO / "bin" / "beacon-untrusted-turn-vet-hook.py"


def _beacon_root(tmp_path: Path) -> Path:
    (tmp_path / ".beacon").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps({"name": "t"}))
    return tmp_path


def _run(script: Path, cwd: Path, hook_input: dict) -> dict:
    proc = subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps({**hook_input, "cwd": str(cwd)}),
        capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout) if proc.stdout.strip() else {}


def _gate_decision(cwd: Path, session_id: str, tool_name: str, tool_input=None) -> str:
    out = _run(GATE, cwd, {"hook_event_name": "PreToolUse", "session_id": session_id,
                           "tool_name": tool_name, "tool_input": tool_input or {}})
    return out.get("hookSpecificOutput", {}).get("permissionDecision", "")


def _vet(cwd: Path, session_id: str, tool_name: str, tool_input=None,
         event: str = "PostToolUse") -> None:
    _run(VET, cwd, {"hook_event_name": event, "session_id": session_id,
                    "tool_name": tool_name, "tool_input": tool_input or {}})


def test_vet_hook_clears_armed_asked_context(tmp_path):
    root = _beacon_root(tmp_path)
    ut.arm(root, "sv-1", event_ids=["e-1"])
    ut.record_asked(root, "sv-1", "Write")
    _vet(root, "sv-1", "Write", {"file_path": "x"})
    assert ut.is_armed(root, "sv-1") is None


def test_vet_hook_does_not_vet_without_gate_ask(tmp_path):
    root = _beacon_root(tmp_path)
    ut.arm(root, "sv-1", event_ids=["e-1"])
    _vet(root, "sv-1", "Write", {"file_path": "x"})
    assert ut.is_armed(root, "sv-1") is not None


def test_vet_hook_ignores_read_only_completion(tmp_path):
    root = _beacon_root(tmp_path)
    ut.arm(root, "sv-1", event_ids=["e-1"])
    ut.record_asked(root, "sv-1", "Read")
    _vet(root, "sv-1", "Read", {"file_path": "x"})
    assert ut.is_armed(root, "sv-1") is not None


def test_vet_hook_does_not_vet_unarmed_side_effect(tmp_path):
    root = _beacon_root(tmp_path)
    _vet(root, "sv-1", "Bash", {"command": "ls"})
    assert ut.is_armed(root, "sv-1") is None
    ut.arm(root, "sv-1", event_ids=["e-late"])
    assert _gate_decision(root, "sv-1", "Write", {"file_path": "y"}) == "ask"


def test_vet_hook_ignores_non_posttooluse_event(tmp_path):
    root = _beacon_root(tmp_path)
    ut.arm(root, "sv-1", event_ids=["e-1"])
    ut.record_asked(root, "sv-1", "Write")
    _vet(root, "sv-1", "Write", {"file_path": "x"}, event="PreToolUse")
    assert ut.is_armed(root, "sv-1") is not None


def test_vet_hook_is_per_session(tmp_path):
    root = _beacon_root(tmp_path)
    ut.arm(root, "sv-A", event_ids=["e-1"])
    ut.record_asked(root, "sv-A", "Write")
    ut.arm(root, "sv-B", event_ids=["e-2"])
    _vet(root, "sv-A", "Write", {"file_path": "x"})
    assert ut.is_armed(root, "sv-A") is None
    assert ut.is_armed(root, "sv-B") is not None


def test_one_approval_clears_context_but_new_dm_rearms(tmp_path):
    root = _beacon_root(tmp_path)
    ut.arm(root, "sv-1", event_ids=["e-1"])
    assert _gate_decision(root, "sv-1", "Bash", {"command": "a"}) == "ask"
    assert ut.is_armed(root, "sv-1")["asked_at"]
    _vet(root, "sv-1", "Bash", {"command": "a"})
    assert _gate_decision(root, "sv-1", "Bash", {"command": "b"}) == ""
    assert _gate_decision(root, "sv-1", "Write", {"file_path": "c"}) == ""
    assert ut.arm(root, "sv-1", event_ids=["e-2"]) == ut.ARM_OK
    assert _gate_decision(root, "sv-1", "Bash", {"command": "d"}) == "ask"
