from __future__ import annotations

import json
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import dm_consent
import dm_qualgate

QUALGATE_MJS = REPO / "channel" / "bus-qualgate.mjs"

PREFIXED_IMPOSTORS = [
    "trek-trigger",
    "trek-anything",
    "trek-",
    "operation-trigger-extra",
]

needs_node = pytest.mark.skipif(
    shutil.which("node") is None,
    reason="node not available — JS gate side is Node-only",
)


def _js_is_pre_approved(channel: str) -> bool:
    script = textwrap.dedent(f"""
        import {{ isPreApprovedChannel }} from '{QUALGATE_MJS.as_posix()}'
        process.stdout.write(JSON.stringify(isPreApprovedChannel(process.argv[1])))
    """)
    proc = subprocess.run(["node", "--input-type=module", "-e", script, "--", channel],
                          capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(f"node failed: {proc.stderr!r}")
    return json.loads(proc.stdout)


def _js_pre_approved_list() -> list:
    script = textwrap.dedent(f"""
        import {{ PRE_APPROVED_CHANNELS }} from '{QUALGATE_MJS.as_posix()}'
        process.stdout.write(JSON.stringify([...PRE_APPROVED_CHANNELS].sort()))
    """)
    proc = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(f"node failed: {proc.stderr!r}")
    return json.loads(proc.stdout)


@pytest.mark.parametrize("channel", PREFIXED_IMPOSTORS)
def test_prefixed_name_is_not_pre_approved_python(channel):
    assert dm_qualgate.is_pre_approved_channel(channel) is False, (
        f"{channel!r} が事前承認済みと判定された — 名前の前方一致が復活している")


@needs_node
@pytest.mark.parametrize("channel", PREFIXED_IMPOSTORS)
def test_prefixed_name_is_not_pre_approved_js(channel):
    assert _js_is_pre_approved(channel) is False, (
        f"{channel!r} が JS 側で事前承認済みと判定された — 前方一致が復活している")


@pytest.mark.parametrize("channel", PREFIXED_IMPOSTORS)
def test_prefixed_name_is_held_by_the_armed_qual_gate(channel):
    cat = dm_qualgate.classify_outbound_reply(
        channel=channel, sender_project_id="p1", recipient_project_id="p2")
    gate = dm_qualgate.evaluate_outbound_qual_gate(cat, armed=True)
    assert cat == dm_qualgate.CAT_EXTERNAL
    assert gate["hold"] is True


@pytest.mark.parametrize("channel", PREFIXED_IMPOSTORS)
def test_prefixed_name_is_not_exempted_as_pre_approved_on_the_send_path(channel):
    _required, reason = dm_consent.classify_send_consent(
        sender_user_id="alice@example.com",
        recipient_user_id="bob@example.com",
        channel=channel,
    )
    assert reason != dm_consent.CONSENT_SKIP_PRE_APPROVED


def test_operation_trigger_still_skips_consent_on_the_send_path():
    required, reason = dm_consent.classify_send_consent(
        sender_user_id="alice@example.com",
        recipient_user_id="bob@example.com",
        channel="operation-trigger",
    )
    assert required is False
    assert reason == dm_consent.CONSENT_SKIP_PRE_APPROVED


def test_operation_trigger_still_passes_the_armed_qual_gate():
    cat = dm_qualgate.classify_outbound_reply(
        channel="operation-trigger", sender_project_id="p1",
        recipient_project_id="p2")
    assert cat == dm_qualgate.CAT_NORMAL
    assert dm_qualgate.evaluate_outbound_qual_gate(cat, armed=True)["hold"] is False


@needs_node
def test_operation_trigger_still_pre_approved_js():
    assert _js_is_pre_approved("operation-trigger") is True


@needs_node
def test_the_two_implementations_hold_the_same_list():
    assert sorted(dm_qualgate.PRE_APPROVED_CHANNELS) == _js_pre_approved_list()


def test_the_list_is_exactly_operation_trigger():
    assert set(dm_qualgate.PRE_APPROVED_CHANNELS) == {"operation-trigger"}


def test_retired_reason_string_is_still_explainable():
    out = dm_consent.explain_consent_reason("trek_scoped_channel")
    assert "引退" in out
    assert "未登録" not in out, "引退した理由が『説明が未登録』に落ちている"


def test_retired_vocabulary_has_no_live_constant():
    live = {v for k, v in vars(dm_consent).items()
            if k.startswith("CONSENT_SKIP_") or k.startswith("CONSENT_REQUIRED_")}
    overlap = set(dm_consent.RETIRED_CONSENT_REASON_EXPLANATIONS) & live
    assert not overlap, f"引退させた理由が定数として生きている: {sorted(overlap)}"
