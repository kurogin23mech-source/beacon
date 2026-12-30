from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HOOK = REPO / "scripts" / "codex-inbox-hook.py"
LIB = REPO / "lib"
sys.path.insert(0, str(LIB))
import stop_signal as ss

CODEX_SID = "codex-1787000000000-abcdef01"


def _setup(tmp_path: Path, event: dict) -> Path:
    cwd = tmp_path / "proj"
    beacon = cwd / ".beacon"
    (beacon / "codex" / "inbox").mkdir(parents=True)
    (beacon / "cloud.json").write_text(json.dumps({"project_id": "proj-1"}))
    (beacon / "codex" / "receive-loop.session.json").write_text(
        json.dumps({"session_id": CODEX_SID, "project_id": "proj-1"}))
    (beacon / "codex" / "inbox" / f"{event['event_id']}.json").write_text(
        json.dumps(event))
    return cwd


def _run(cwd: Path) -> dict:
    proc = subprocess.run(
        [sys.executable, str(HOOK), "--cwd", str(cwd),
         "--no-archive", "--install-root", str(REPO)],
        capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout or "{}")


def _stop_event() -> dict:
    payload = ss.build_stop_payload(
        scope="global", issued_by_session_id="other-sid",
        reason="remote STOP test")
    return {
        "event_id": "1787000001000-STOPev",
        "channel": "stop-signal",
        "sender_session_id": "other-sid",
        "created_at": "2026-08-29T06:00:00.000000Z",
        "payload": payload,
    }


def _dm_event() -> dict:
    return {
        "event_id": "1787000002000-DMevnt",
        "channel": "dm",
        "sender_session_id": "other-sid",
        "created_at": "2026-08-29T06:00:01.000000Z",
        "payload": {"recipient_session_id": CODEX_SID, "text": "SECRET_DM_BODY"},
    }


def test_stop_signal_writes_halt_request(tmp_path):
    cwd = _setup(tmp_path, _stop_event())
    out = _run(cwd)
    halt = ss.read_halt_request(CODEX_SID, beacon_dir=str(cwd / ".beacon"))
    assert halt is not None, "stop-signal did not produce a halt-request"
    ctx = out.get("hookSpecificOutput", {}).get("additionalContext", "")
    assert "STOP signal received" in ctx, ctx
    assert "channel=stop-signal" not in ctx


def test_dm_still_renders_and_stop_is_separated(tmp_path):
    cwd = _setup(tmp_path, _dm_event())
    stop = _stop_event()
    (cwd / ".beacon" / "codex" / "inbox" / f"{stop['event_id']}.json").write_text(
        json.dumps(stop))
    out = _run(cwd)
    ctx = out.get("hookSpecificOutput", {}).get("additionalContext", "")
    assert "SECRET_DM_BODY" in ctx
    assert "STOP signal received" in ctx
    assert "1787000001000-STOPev" not in ctx


def test_plain_dm_only_does_not_write_halt(tmp_path):
    cwd = _setup(tmp_path, _dm_event())
    _run(cwd)
    halt = ss.read_halt_request(CODEX_SID, beacon_dir=str(cwd / ".beacon"))
    assert halt is None, "a plain DM must not create a halt-request"
