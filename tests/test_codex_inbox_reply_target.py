from __future__ import annotations

import importlib.util
from pathlib import Path

_HOOK_PATH = Path(__file__).resolve().parent.parent / "scripts" / "codex-inbox-hook.py"
_spec = importlib.util.spec_from_file_location("codex_inbox_hook", _HOOK_PATH)
codex_inbox_hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(codex_inbox_hook)


FULL_SID = "sv-77e81553-1783403082006-4649aa42"


def _entry(sid: str) -> dict:
    return {
        "event": {
            "event_id": "1783657226898-LuH5qO",
            "channel": "dm",
            "sender_session_id": sid,
            "created_at": "2026-07-10T04:20:26Z",
            "payload": {"text": "hello"},
        }
    }


def test_format_entry_shows_full_sender_not_truncated():
    out = codex_inbox_hook._format_entry(_entry(FULL_SID))
    assert FULL_SID in out, (
        f"sender id must appear in full (was truncated?). rendered:\n{out}"
    )
    assert len(FULL_SID) > 32
    assert FULL_SID[32:] and FULL_SID[32:] in out


def test_format_entry_emits_structured_reply_target():
    out = codex_inbox_hook._format_entry(_entry(FULL_SID))
    assert f"reply-to: {FULL_SID}" in out


def test_format_entry_reply_target_matches_from():
    out = codex_inbox_hook._format_entry(_entry(FULL_SID))
    assert f"from={FULL_SID}" in out
    assert f"reply-to: {FULL_SID}" in out
