from __future__ import annotations

import io
import json
import os
import sys
from contextlib import redirect_stdout

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "lib")
)

import dm_pending


def test_format_inline_dm_banner_contains_prefix_and_fields():
    line = dm_pending.format_inline_dm_banner(
        "ev-123",
        sender_user_id="alice@example.com",
        created_at="2026-06-17T10:00:00.000Z",
    )
    assert line.startswith(dm_pending.BANNER_PREFIX)
    assert "event_id=ev-123" in line
    assert "from=alice@example.com" in line
    assert "at=2026-06-17T10:00:00.000Z" in line
    assert dm_pending.BANNER_SUFFIX in line
    assert "\n" not in line


def test_format_inline_dm_banner_handles_missing_fields():
    line = dm_pending.format_inline_dm_banner("ev-456")
    assert line.startswith(dm_pending.BANNER_PREFIX)
    assert "event_id=ev-456" in line
    assert "from=(unknown)" in line
    assert "at=(unknown)" in line


def test_build_pending_lookup_indexes_by_event_id():
    rows = [
        {"event_id": "ev-1", "approval_status": "pending",
         "sender_user_id": "alice", "created_at": "T1"},
        {"event_id": "ev-2", "approval_status": "pending",
         "sender_user_id": "bob", "created_at": "T2"},
    ]
    lookup = dm_pending.build_pending_lookup(rows)
    assert set(lookup.keys()) == {"ev-1", "ev-2"}
    assert lookup["ev-1"]["sender_user_id"] == "alice"
    assert lookup["ev-2"]["created_at"] == "T2"


def test_build_pending_lookup_filters_non_pending():
    rows = [
        {"event_id": "ev-pending", "approval_status": "pending"},
        {"event_id": "ev-approved", "approval_status": "approved"},
        {"event_id": "ev-denied", "approval_status": "denied"},
        {"event_id": "ev-no-status"},
    ]
    lookup = dm_pending.build_pending_lookup(rows)
    assert set(lookup.keys()) == {"ev-pending"}


def test_build_pending_lookup_handles_empty_inputs():
    assert dm_pending.build_pending_lookup(None) == {}
    assert dm_pending.build_pending_lookup([]) == {}


def _capture_print(ev, lookup) -> str:
    sys.path.insert(
        0, os.path.join(os.path.dirname(__file__), "..", "lib")
    )
    import commands
    import cmd_bus
    buf = io.StringIO()
    with redirect_stdout(buf):
        cmd_bus._print_event_with_banner(ev, lookup)
    return buf.getvalue()


def test_print_event_with_pending_sidecar_emits_banner_then_json():
    ev = {
        "event_id": "ev-live-1",
        "channel": "dm",
        "delivery": "propose-to-ai",
        "payload": {"text": "please commit"},
    }
    lookup = {
        "ev-live-1": {
            "event_id": "ev-live-1",
            "approval_status": "pending",
            "sender_user_id": "alice",
            "created_at": "2026-06-17T10:00:00.000Z",
        }
    }
    out = _capture_print(ev, lookup)
    lines = out.rstrip("\n").split("\n")
    assert len(lines) == 2, (
        f"expected banner+JSON (2 lines), got {len(lines)}: {lines!r}"
    )
    assert lines[0].startswith(dm_pending.BANNER_PREFIX)
    assert "event_id=ev-live-1" in lines[0]
    parsed = json.loads(lines[1])
    assert parsed["event_id"] == "ev-live-1"
    assert parsed["channel"] == "dm"


def test_print_event_without_sidecar_emits_json_only():
    ev = {"event_id": "ev-plain-1", "channel": "general"}
    out = _capture_print(ev, lookup={})
    lines = out.rstrip("\n").split("\n")
    assert len(lines) == 1, (
        f"expected JSON-only (1 line), got: {lines!r}"
    )
    assert dm_pending.BANNER_PREFIX not in out
    parsed = json.loads(lines[0])
    assert parsed["event_id"] == "ev-plain-1"


def test_print_event_with_decided_sidecar_emits_no_banner():
    ev = {"event_id": "ev-approved-1", "channel": "dm"}
    raw_rows = [
        {"event_id": "ev-approved-1", "approval_status": "approved",
         "sender_user_id": "alice", "created_at": "T1"},
    ]
    lookup = dm_pending.build_pending_lookup(raw_rows)
    assert lookup == {}, (
        "build_pending_lookup must filter approved rows out"
    )
    out = _capture_print(ev, lookup=lookup)
    lines = out.rstrip("\n").split("\n")
    assert len(lines) == 1
    assert dm_pending.BANNER_PREFIX not in out


def test_print_event_with_unrelated_pending_does_not_misfire():
    ev = {"event_id": "ev-current", "channel": "general"}
    lookup = {
        "ev-other": {
            "event_id": "ev-other",
            "approval_status": "pending",
        }
    }
    out = _capture_print(ev, lookup=lookup)
    lines = out.rstrip("\n").split("\n")
    assert len(lines) == 1
    assert dm_pending.BANNER_PREFIX not in out


def test_fetch_pending_dm_lookup_returns_empty_on_http_error():
    sys.path.insert(
        0, os.path.join(os.path.dirname(__file__), "..", "lib")
    )
    import commands
    import cmd_bus

    class _FailingClient:
        def get(self, _path):
            raise RuntimeError("API error 404: not found")

    out = cmd_bus._fetch_pending_dm_lookup(_FailingClient(), "proj-x")
    assert out == {}


def test_fetch_pending_dm_lookup_returns_empty_on_non_list_payload():
    sys.path.insert(
        0, os.path.join(os.path.dirname(__file__), "..", "lib")
    )
    import commands
    import cmd_bus

    class _BadShapeClient:
        def get(self, _path):
            return {"unexpected": "shape"}

    out = cmd_bus._fetch_pending_dm_lookup(_BadShapeClient(), "proj-x")
    assert out == {}


def test_fetch_pending_dm_lookup_indexes_pending_rows():
    sys.path.insert(
        0, os.path.join(os.path.dirname(__file__), "..", "lib")
    )
    import commands
    import cmd_bus

    class _OkClient:
        def get(self, path):
            assert "/dm/pending" in path
            return [
                {"event_id": "ev-A", "approval_status": "pending",
                 "sender_user_id": "alice", "created_at": "T1"},
                {"event_id": "ev-B", "approval_status": "approved"},
            ]

    out = cmd_bus._fetch_pending_dm_lookup(_OkClient(), "proj-x")
    assert set(out.keys()) == {"ev-A"}
