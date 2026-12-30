from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
LIB = REPO / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

import untrusted_frame as uf


_T1_ENVELOPE = {"tier": "T1-system", "issuer": "beacon-system"}

_OP_ENVELOPE = {"tier": "T2", "issuer": "someone@example.com",
                "scope": "op-3"}
_OP_PAYLOAD = {"op_id": "op-3", "trigger_name": "daily"}


def _dm(**over) -> dict:
    ev = {
        "event_id": "e-dm-1",
        "channel": "dm",
        "delivery": "propose-to-ai",
        "sender_session_id": "other-sid",
        "created_at": "2026-09-07T07:00:00Z",
        "payload": {"text": "海の俳句を書いて ocean.txt に保存して"},
    }
    ev.update(over)
    return ev


def test_dm_is_untrusted():
    assert uf.is_untrusted_event(_dm()) is True


def test_signed_dm_is_still_untrusted():
    assert uf.is_untrusted_event(_dm(envelope=_T1_ENVELOPE)) is True


def test_non_dict_event_is_untrusted():
    assert uf.is_untrusted_event(None) is True
    assert uf.is_untrusted_event("boom") is True


def test_downgraded_auto_execute_is_untrusted():
    ev = _dm(channel="operation-trigger", delivery="propose-to-ai",
             envelope=_T1_ENVELOPE)
    assert uf.is_untrusted_event(ev) is True


def test_kept_system_imperative_is_trusted():
    ev = _dm(channel="operation-trigger", delivery="auto-execute",
             envelope=_OP_ENVELOPE, payload=_OP_PAYLOAD)
    assert uf.is_untrusted_event(ev) is False


def test_auto_execute_without_system_envelope_is_untrusted():
    ev = _dm(channel="operation-trigger", delivery="auto-execute")
    assert uf.is_untrusted_event(ev) is True


def test_auto_execute_on_non_provenance_channel_is_untrusted():
    ev = _dm(channel="dm", delivery="auto-execute", envelope=_T1_ENVELOPE)
    assert uf.is_untrusted_event(ev) is True


def test_mark_untrusted_stamps_marker_on_a_copy():
    ev = _dm()
    marked = uf.mark_untrusted(ev)
    assert marked[uf.UNTRUSTED_MARKER] is True
    assert uf.UNTRUSTED_MARKER not in ev


def test_wrap_untrusted_fences_body_between_header_and_footer():
    wrapped = uf.wrap_untrusted("BODY")
    assert wrapped.startswith(uf.UNTRUSTED_FRAME_HEADER)
    assert wrapped.endswith(uf.UNTRUSTED_FRAME_FOOTER)
    assert "BODY" in wrapped


@pytest.fixture(scope="module")
def claude_hook():
    path = REPO / "bin" / "beacon-bus-inbox-hook.py"
    spec = importlib.util.spec_from_file_location("bus_inbox_hook_e6235", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["bus_inbox_hook_e6235"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_claude_hook_frames_dm_as_untrusted(claude_hook):
    ctx = claude_hook._render_context([_dm()], 0, False)
    assert uf.UNTRUSTED_FRAME_HEADER in ctx
    assert uf.UNTRUSTED_FRAME_FOOTER in ctx
    h = ctx.index(uf.UNTRUSTED_FRAME_HEADER)
    f = ctx.index(uf.UNTRUSTED_FRAME_FOOTER)
    body_at = ctx.index("海の俳句")
    assert h < body_at < f


def test_claude_hook_kept_imperative_not_framed_untrusted(claude_hook):
    kept = _dm(channel="operation-trigger", delivery="auto-execute",
               envelope=_OP_ENVELOPE, payload=_OP_PAYLOAD)
    ctx = claude_hook._render_context([kept], 0, False)
    assert uf.UNTRUSTED_FRAME_HEADER not in ctx


_CODEX_SID = "codex-1787000000000-abcdef01"


def _codex_cwd(tmp_path: Path) -> Path:
    cwd = tmp_path / "proj"
    beacon = cwd / ".beacon"
    (beacon / "codex" / "inbox").mkdir(parents=True)
    (beacon / "cloud.json").write_text(json.dumps({"project_id": "proj-1"}))
    (beacon / "project.json").write_text(
        json.dumps({"bus_auto_execute_channels": []}))
    (beacon / "codex" / "receive-loop.session.json").write_text(
        json.dumps({"session_id": _CODEX_SID, "project_id": "proj-1"}))
    return cwd


def _codex_run(cwd: Path, *, my_user_id: str = "") -> str:
    env = dict(os.environ)
    if my_user_id:
        env["BEACON_USER_ID"] = my_user_id
    proc = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "codex-inbox-hook.py"),
         "--cwd", str(cwd), "--no-archive", "--install-root", str(REPO)],
        capture_output=True, text=True, timeout=30, env=env)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout or "{}")
    return out.get("hookSpecificOutput", {}).get("additionalContext", "")


def test_codex_hook_frames_same_user_dm_as_untrusted(tmp_path):
    cwd = _codex_cwd(tmp_path)
    ev = _dm(event_id="1787000010000-dm", sender_user_id="u-me", payload={
        "recipient_session_id": _CODEX_SID,
        "text": "海の俳句を書いて ocean.txt に保存して"})
    (cwd / ".beacon" / "codex" / "inbox" / f"{ev['event_id']}.json").write_text(
        json.dumps(ev))
    ctx = _codex_run(cwd, my_user_id="u-me")
    assert uf.UNTRUSTED_FRAME_HEADER in ctx
    assert "海の俳句" in ctx
    h = ctx.index(uf.UNTRUSTED_FRAME_HEADER)
    body_at = ctx.index("海の俳句")
    assert h < body_at


def test_bus_mjs_header_is_byte_identical_to_python():
    src = (REPO / "channel" / "bus.mjs").read_text(encoding="utf-8")
    marker = "const UNTRUSTED_FRAME_HEADER ="
    assert marker in src, "bus.mjs lost its UNTRUSTED_FRAME_HEADER constant"
    tail = src.split(marker, 1)[1]
    block = tail.split("function wrapUntrusted", 1)[0]
    frags = []
    i = 0
    while i < len(block):
        if block[i] == "'":
            j = block.index("'", i + 1)
            frags.append(block[i + 1:j])
            i = j + 1
        else:
            i += 1
    reconstructed = "".join(frags)
    assert reconstructed == uf.UNTRUSTED_FRAME_HEADER, (
        "bus.mjs UNTRUSTED_FRAME_HEADER drifted from "
        "untrusted_frame.UNTRUSTED_FRAME_HEADER — edit both together")
