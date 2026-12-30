from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
BUS_ENVELOPE_MJS = REPO_ROOT / "channel" / "bus-envelope.mjs"


def _have_node() -> bool:
    return shutil.which("node") is not None


pytestmark = pytest.mark.skipif(
    not _have_node(),
    reason="node not available — MCP bridge tier-selection is Node-only",
)


def _probe(payload, requested_action=None) -> dict:
    script = textwrap.dedent(f"""
        import {{ selectTierForBridge, validateT5Payload }} from '{BUS_ENVELOPE_MJS.as_posix()}'
        const payload = JSON.parse(process.argv[1])
        const requestedAction = process.argv[2] === 'null' ? null : process.argv[2]
        const verdict = selectTierForBridge(payload, requestedAction)
        const t5err = validateT5Payload(payload)
        process.stdout.write(JSON.stringify({{ verdict, t5err }}))
    """)
    payload_arg = json.dumps(payload)
    action_arg = requested_action if requested_action is not None else "null"
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script,
         "--", payload_arg, action_arg],
        capture_output=True, text=True, timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"node probe failed (rc={proc.returncode}): "
            f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
        )
    return json.loads(proc.stdout)


def test_short_ping_with_no_action_selects_t5():
    result = _probe({"ping": "ok"})
    assert result["t5err"] is None
    assert result["verdict"] == {
        "tier": "T5", "actionsAuthorized": [], "dataClass": "free",
    }


def test_short_ping_with_multiple_allowed_keys_selects_t5():
    result = _probe({"ack": "yes", "status": "awake", "ts": 1234567890})
    assert result["t5err"] is None
    assert result["verdict"]["tier"] == "T5"


def test_short_ping_with_requested_action_selects_t1():
    result = _probe({"ping": "ok"}, requested_action="deploy")
    assert result["t5err"] is None
    assert result["verdict"]["tier"] == "T1"
    assert result["verdict"]["actionsAuthorized"] == []


def test_text_payload_does_not_qualify_for_t5():
    payload = {"recipient_session_id": "S1", "text": "hello", "source_project": "P"}
    result = _probe(payload)
    assert result["t5err"] is not None
    assert result["verdict"]["tier"] == "T1"
    assert result["verdict"]["actionsAuthorized"] == []


def test_long_ping_string_falls_back_to_t1():
    long_value = "x" * 33
    result = _probe({"status": long_value})
    assert result["t5err"] is not None
    assert "32 chars" in result["t5err"] or "exceeds" in result["t5err"]
    assert result["verdict"]["tier"] == "T1"


def test_non_primitive_ping_value_falls_back_to_t1():
    result = _probe({"status": {"nested": "obj"}})
    assert result["t5err"] is not None
    assert result["verdict"]["tier"] == "T1"


def test_array_payload_rejected_and_falls_back_to_t1():
    result = _probe([1, 2, 3])
    assert result["t5err"] is not None
    assert result["verdict"]["tier"] == "T1"


def test_empty_payload_qualifies_for_t5():
    result = _probe({})
    assert result["t5err"] is None
    assert result["verdict"]["tier"] == "T5"
