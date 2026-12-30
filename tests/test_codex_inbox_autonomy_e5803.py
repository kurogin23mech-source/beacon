from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HOOK = REPO / "scripts" / "codex-inbox-hook.py"

CODEX_SID = "codex-1787000000000-abcdef01"
_T1_ENVELOPE = {"tier": "T1-system", "issuer": "beacon-system"}

_OP_ENVELOPE = {"tier": "T2", "issuer": "someone@example.com",
                "scope": "op-9"}


def _setup(tmp_path: Path, *, auto_execute_channels) -> Path:
    cwd = tmp_path / "proj"
    beacon = cwd / ".beacon"
    (beacon / "codex" / "inbox").mkdir(parents=True)
    (beacon / "cloud.json").write_text(json.dumps({"project_id": "proj-1"}))
    (beacon / "project.json").write_text(json.dumps(
        {"bus_auto_execute_channels": auto_execute_channels}))
    (beacon / "codex" / "receive-loop.session.json").write_text(
        json.dumps({"session_id": CODEX_SID, "project_id": "proj-1"}))
    return cwd


def _seed(cwd: Path, event: dict) -> None:
    (cwd / ".beacon" / "codex" / "inbox" / f"{event['event_id']}.json").write_text(
        json.dumps(event))


def _run(cwd: Path) -> str:
    proc = subprocess.run(
        [sys.executable, str(HOOK), "--cwd", str(cwd),
         "--no-archive", "--install-root", str(REPO)],
        capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout or "{}")
    return out.get("hookSpecificOutput", {}).get("additionalContext", "")


def _op_trigger_event(*, envelope=None) -> dict:
    e = {
        "event_id": "1787000010000-OPtrig",
        "channel": "operation-trigger",
        "delivery": "auto-execute",
        "sender_session_id": "other-sid",
        "created_at": "2026-08-29T07:00:00.000000Z",
        "payload": {"recipient_session_id": CODEX_SID,
                    "op_id": "op-9", "trigger_name": "daily-health"},
    }
    if envelope is not None:
        e["envelope"] = envelope
    return e


def _trek_trigger_event(*, envelope=None) -> dict:
    e = {
        "event_id": "1787000020000-TREKtrig",
        "channel": "trek-trigger",
        "delivery": "auto-execute",
        "sender_session_id": "other-sid",
        "created_at": "2026-08-29T07:05:00.000000Z",
        "payload": {"recipient_session_id": CODEX_SID, "trek_id": "trek-1"},
    }
    if envelope is not None:
        e["envelope"] = envelope
    return e


def test_opted_in_operation_trigger_emits_imperative(tmp_path):
    cwd = _setup(tmp_path, auto_execute_channels=["operation-trigger"])
    _seed(cwd, _op_trigger_event(envelope=_OP_ENVELOPE))
    ctx = _run(cwd)
    assert "AUTONOMOUS ACTION" in ctx
    assert "/beacon-operation-execute op-9" in ctx
    assert "安全側降格" not in ctx


def test_non_opted_in_auto_execute_is_downgraded_with_allowlist_reason(tmp_path):
    cwd = _setup(tmp_path, auto_execute_channels=[])
    _seed(cwd, _op_trigger_event(envelope=_T1_ENVELOPE))
    ctx = _run(cwd)
    assert "AUTONOMOUS ACTION" not in ctx
    assert "安全側降格" in ctx
    assert "opt-in 前" in ctx
    assert "T1-system" not in ctx


def test_retired_channel_without_optin_is_not_told_to_opt_in(tmp_path):
    cwd = _setup(tmp_path, auto_execute_channels=[])
    _seed(cwd, _trek_trigger_event())
    ctx = _run(cwd)
    assert "AUTONOMOUS ACTION" not in ctx
    assert "安全側降格" in ctx
    assert "引退した channel" in ctx, (
        "引退である旨を案内していません: " + ctx
    )
    assert "opt-in 前" not in ctx, (
        "引退した channel を「人間 opt-in 前」と案内しています = 登録させる "
        "誤誘導です: " + ctx
    )


def test_retired_channel_with_stale_optin_still_says_remove(tmp_path):
    cwd = _setup(tmp_path, auto_execute_channels=["trek-trigger"])
    _seed(cwd, _trek_trigger_event())
    ctx = _run(cwd)
    assert "auto-execute remove" in ctx, (
        "許可リストに残った引退 channel の直し方 (外す) が出ていません: " + ctx
    )


def test_live_channel_without_optin_still_says_opt_in(tmp_path):
    cwd = _setup(tmp_path, auto_execute_channels=[])
    _seed(cwd, _op_trigger_event(envelope=_T1_ENVELOPE))
    ctx = _run(cwd)
    assert "opt-in 前" in ctx, ctx
    assert "引退した channel" not in ctx, (
        "現役 channel を引退と案内しています: " + ctx
    )


def test_opted_in_but_no_approved_envelope_names_the_operation_recovery(tmp_path):
    cwd = _setup(tmp_path, auto_execute_channels=["operation-trigger"])
    _seed(cwd, _op_trigger_event(envelope=None))
    ctx = _run(cwd)
    assert "AUTONOMOUS ACTION" not in ctx
    assert "安全側降格" in ctx
    assert "beacon operation approve" in ctx, (
        "operation-trigger の降格で、実在する回復手段 "
        "`beacon operation approve <op-id>` を案内していません。"
    )
    assert "T1-system" not in ctx, (
        "operation-trigger が要求するのはサーバ署名 (T1-system) ではなく "
        "人間が承認した封筒です。T1-system を持ち出すのは #812 以前の語彙。"
    )
    assert "直りません" not in ctx, (
        "回復手段が実在するのに「直りません」と断定しています "
        "(= 真因と逆の案内、e-7077 と同型の退行)。"
    )
    assert "opt-in 前" not in ctx
    assert "channel=operation-trigger" in ctx


def test_unprocessed_stop_surfaces_a_degraded_warning(tmp_path):
    cwd = _setup(tmp_path, auto_execute_channels=[])
    (cwd / ".beacon" / "codex" / "receive-loop.session.json").unlink()
    _seed(cwd, {
        "event_id": "1787000099000-STOPx",
        "channel": "stop-signal",
        "sender_session_id": "other-sid",
        "created_at": "2026-08-29T07:00:09.000000Z",
        "payload": {"kind": "stop", "scope": "global",
                    "issued_by_session_id": "other-sid", "reason": "halt"},
    })
    ctx = _run(cwd)
    assert "STOP signal 受信" in ctx
    assert "停止処理に失敗" in ctx
    assert "1787000099000-STOPx" not in ctx


def test_plain_dm_has_no_imperative_or_downgrade(tmp_path):
    cwd = _setup(tmp_path, auto_execute_channels=["operation-trigger"])
    _seed(cwd, {
        "event_id": "1787000011000-DM",
        "channel": "dm",
        "sender_session_id": "other-sid",
        "created_at": "2026-08-29T07:00:01.000000Z",
        "payload": {"recipient_session_id": CODEX_SID, "text": "hello"},
    })
    ctx = _run(cwd)
    assert "hello" in ctx
    assert "AUTONOMOUS ACTION" not in ctx
    assert "安全側降格" not in ctx


def test_mixed_provenance_batch_names_each_channels_own_recovery(tmp_path):
    cwd = _setup(tmp_path,
                 auto_execute_channels=["operation-trigger", "trek-trigger"])
    _seed(cwd, _op_trigger_event(envelope=None))
    _seed(cwd, _trek_trigger_event(envelope=None))
    ctx = _run(cwd)

    blocks = [b for b in ctx.split("⚠ 安全側降格:") if b.strip()][1:] \
        if ctx.count("⚠ 安全側降格:") == 0 else \
        ["⚠ 安全側降格:" + b for b in ctx.split("⚠ 安全側降格:")[1:]]
    assert len(blocks) == 2, (
        f"降格の塊が 2 つありません (理由ごとに分けていない): {len(blocks)}"
    )
    op_block = [b for b in blocks if "operation-trigger" in b]
    retired_block = [b for b in blocks if "auto-execute remove" in b]
    assert len(op_block) == 1, f"署名欠落の塊が 1 つではない: {blocks}"
    assert len(retired_block) == 1, f"引退済みの塊が 1 つではない: {blocks}"

    assert "beacon operation approve" in op_block[0], (
        "署名欠落の塊に回復手段 (承認の封筒を付ける) が出ていません。"
    )
    assert "auto-execute remove" not in op_block[0], (
        "署名欠落の塊に「古い opt-in を外せ」と案内しています = 誤案内。"
        "この channel は現役なので、opt-in を外すのは直し方ではない。"
    )
    assert "operation approve" not in retired_block[0], (
        "引退済みの塊に「承認すれば直る」と案内しています = 誤案内。"
        "引退は operator の承認では直らない (発行者そのものが居ない)。"
    )
    op_lines = [ln for ln in op_block[0].splitlines()
                if ln.strip().startswith("- channel=")]
    assert len(op_lines) == 1 and "operation-trigger" in op_lines[0], (
        f"署名欠落の案内が channel を名指ししていません: {op_lines}"
    )
