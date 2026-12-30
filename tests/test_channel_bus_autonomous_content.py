from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
HELPER_MJS = REPO_ROOT / "channel" / "bus-autonomous-content.mjs"


def _have_node() -> bool:
    return shutil.which("node") is not None


pytestmark = pytest.mark.skipif(
    not _have_node(),
    reason="node not available — MCP bridge helpers are Node-only",
)


def _probe_gate(channel: str, delivery: str, disabled: bool) -> bool:
    script = textwrap.dedent(f"""
        import {{ shouldEmitAutonomousImperative }} from '{HELPER_MJS.as_posix()}'
        const args = JSON.parse(process.argv[1])
        const out = shouldEmitAutonomousImperative(args)
        process.stdout.write(JSON.stringify({{ out }}))
    """)
    args = json.dumps({
        "channel": channel,
        "delivery": delivery,
        "autonomousImperativeDisabled": disabled,
    })
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, "--", args],
        capture_output=True, text=True, timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"node probe failed (rc={proc.returncode}): "
            f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
        )
    return json.loads(proc.stdout)["out"]


def _probe_content(evt: dict) -> str:
    script = textwrap.dedent(f"""
        import {{ buildAutonomousActionContent }} from '{HELPER_MJS.as_posix()}'
        const evt = JSON.parse(process.argv[1])
        process.stdout.write(buildAutonomousActionContent(evt))
    """)
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, "--", json.dumps(evt)],
        capture_output=True, text=True, timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"node probe failed (rc={proc.returncode}): "
            f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
        )
    return proc.stdout


def test_gate_passes_for_operation_trigger_auto_execute_no_opt_out():
    assert _probe_gate("operation-trigger", "auto-execute", False) is True


def test_gate_blocks_when_opt_out_env_is_set():
    assert _probe_gate("operation-trigger", "auto-execute", True) is False


def test_gate_blocks_dm_channel_even_when_auto_execute():
    assert _probe_gate("dm", "auto-execute", False) is False


def test_gate_blocks_propose_to_ai_delivery():
    assert _probe_gate("operation-trigger", "propose-to-ai", False) is False


def test_gate_blocks_notify_user_only_delivery():
    assert _probe_gate("operation-trigger", "notify-user-only", False) is False


def test_gate_blocks_unknown_delivery():
    assert _probe_gate("operation-trigger", "", False) is False
    assert _probe_gate("operation-trigger", "bogus", False) is False


def test_content_carries_explicit_launch_directive():
    out = _probe_content({
        "event_id": "evt-abc",
        "payload": {"op_id": "op-2", "spec_doc_id": "doc-xyz",
                    "trigger_name": "operation_check_op-2"},
    })
    assert "## AUTONOMOUS ACTION" in out
    assert "Run this autonomously without asking the user first." in out
    assert "/beacon-operation-execute op-2" in out
    assert "no confirmation prompt" in out


def test_content_lifts_op_metadata_from_payload():
    out = _probe_content({
        "event_id": "evt-1",
        "payload": {"op_id": "op-42", "spec_doc_id": "spec-99",
                    "trigger_name": "operation_check_op-42"},
    })
    assert "event_id: evt-1" in out
    assert "op_id: op-42" in out
    assert "spec_doc_id: spec-99" in out
    assert "trigger_name: operation_check_op-42" in out


def test_content_omits_optional_lines_when_missing():
    out = _probe_content({
        "event_id": "evt-2",
        "payload": {"op_id": "op-9"},
    })
    assert "op_id: op-9" in out
    assert "spec_doc_id" not in out
    assert "trigger_name" not in out
    assert "/beacon-operation-execute op-9" in out


def test_content_defaults_op_id_to_question_mark_when_payload_empty():
    out = _probe_content({"event_id": "evt-3", "payload": {}})
    assert "op_id: ?" in out
    assert "/beacon-operation-execute ?" in out


def test_content_mentions_budget_degradation_path():
    out = _probe_content({
        "event_id": "evt-4",
        "payload": {"op_id": "op-2"},
    })
    assert "budget" in out
    assert "Skill" in out


def _probe_channel_to_skill(channel: str) -> str | None:
    script = textwrap.dedent(f"""
        import {{ CHANNEL_TO_SKILL }} from '{HELPER_MJS.as_posix()}'
        const out = CHANNEL_TO_SKILL[process.argv[1]] || null
        process.stdout.write(JSON.stringify({{ out }}))
    """)
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, "--", channel],
        capture_output=True, text=True, timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"node probe failed (rc={proc.returncode}): "
            f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
        )
    return json.loads(proc.stdout)["out"]


def test_channel_to_skill_returns_null_for_unmapped_channel():
    assert _probe_channel_to_skill("dm") is None
    assert _probe_channel_to_skill("unknown-channel") is None


def test_gate_blocks_trek_channel_with_non_auto_execute_delivery():
    assert _probe_gate("trek-progress-check", "propose-to-ai", False) is False
    assert _probe_gate("trek-task-review", "notify-user-only", False) is False


def test_gate_blocks_all_trek_channels_when_opt_out_env_set():
    assert _probe_gate("trek-progress-check", "auto-execute", True) is False
    assert _probe_gate("trek-trigger", "auto-execute", True) is False
    assert _probe_gate("trek-task-review", "auto-execute", True) is False


def test_trek_progress_check_content_omits_ttl_metadata_when_absent():
    out = _probe_content({
        "event_id": "evt-trek-no-ttl",
        "channel": "trek-progress-check",
        "payload": {"trek_id": "tk-no-ttl"},
    })
    assert "ttl_deadline_at:" not in out
    assert "last_activity_at:" not in out
    assert "ttl_minutes:" not in out


def test_unknown_channel_falls_back_to_operation_format():
    out = _probe_content({
        "event_id": "evt-legacy",
        "payload": {"op_id": "op-1"},
    })
    assert "## AUTONOMOUS ACTION" in out
    assert "/beacon-operation-execute op-1" in out


