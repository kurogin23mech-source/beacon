from __future__ import annotations

import os
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "lib")
)

import dm_pending


def test_empty_list_returns_empty_string():
    assert dm_pending.format_pending_dm_summary([]) == ""


def test_none_input_returns_empty_string():
    assert dm_pending.format_pending_dm_summary(None) == ""


def test_all_non_pending_rows_return_empty_string():
    mixed = [
        {"event_id": "ev-1", "approval_status": "approved",
         "sender_user_id": "u-a", "created_at": "2026-06-17T10:00:00.000000Z"},
        {"event_id": "ev-2", "approval_status": "denied",
         "sender_user_id": "u-a", "created_at": "2026-06-17T11:00:00.000000Z"},
        {"event_id": "ev-3", "approval_status": "auto",
         "sender_user_id": "u-a", "created_at": "2026-06-17T12:00:00.000000Z"},
    ]
    assert dm_pending.format_pending_dm_summary(mixed) == ""


def test_multiple_pending_rows_render_full_summary():
    rows = [
        {"event_id": "ev-100", "approval_status": "pending",
         "sender_user_id": "user-alice",
         "receiver_user_id": "user-bob",
         "created_at": "2026-06-17T09:00:00.000000Z"},
        {"event_id": "ev-101", "approval_status": "pending",
         "sender_user_id": "user-carol",
         "receiver_user_id": "user-bob",
         "created_at": "2026-06-17T09:30:00.000000Z"},
    ]
    out = dm_pending.format_pending_dm_summary(rows)
    assert dm_pending.PENDING_DM_HEADER in out
    assert "2 件" in out
    assert "ev-100" in out
    assert "user-alice" in out
    assert "2026-06-17T09:00:00.000000Z" in out
    assert "ev-101" in out
    assert "user-carol" in out
    assert "2026-06-17T09:30:00.000000Z" in out
    assert dm_pending.PENDING_DM_DETAIL_HINT in out
    assert "beacon dm show" in out
    assert "beacon dm respond" in out


def test_detail_hint_can_be_suppressed():
    rows = [
        {"event_id": "ev-1", "approval_status": "pending",
         "sender_user_id": "u-a", "created_at": "2026-06-17T00:00:00.000000Z"},
    ]
    with_hint = dm_pending.format_pending_dm_summary(rows, detail_hint=True)
    without = dm_pending.format_pending_dm_summary(rows, detail_hint=False)
    assert dm_pending.PENDING_DM_DETAIL_HINT in with_hint
    assert dm_pending.PENDING_DM_DETAIL_HINT not in without
    assert "ev-1" in without
    assert dm_pending.PENDING_DM_HEADER in without


def test_mixed_pending_and_decided_filters_decided_out():
    rows = [
        {"event_id": "ev-pending", "approval_status": "pending",
         "sender_user_id": "u-a", "created_at": "2026-06-17T08:00:00.000000Z"},
        {"event_id": "ev-approved", "approval_status": "approved",
         "sender_user_id": "u-a", "created_at": "2026-06-17T07:00:00.000000Z",
         "decision_by": "u-b", "decision_at": "2026-06-17T07:05:00.000000Z"},
        {"event_id": "ev-denied", "approval_status": "denied",
         "sender_user_id": "u-c", "created_at": "2026-06-17T06:00:00.000000Z",
         "decision_by": "u-b", "decision_at": "2026-06-17T06:05:00.000000Z"},
    ]
    out = dm_pending.format_pending_dm_summary(rows)
    assert "ev-pending" in out
    assert "ev-approved" not in out
    assert "ev-denied" not in out
    assert "1 件" in out


def test_filter_pending_only_returns_subset():
    rows = [
        {"event_id": "ev-1", "approval_status": "pending"},
        {"event_id": "ev-2", "approval_status": "approved"},
        {"event_id": "ev-3", "approval_status": "pending"},
        {"event_id": "ev-4", "approval_status": "auto"},
    ]
    pending = dm_pending.filter_pending_only(rows)
    assert [r["event_id"] for r in pending] == ["ev-1", "ev-3"]


def test_missing_fields_render_unknown_markers():
    rows = [
        {"approval_status": "pending"},
    ]
    out = dm_pending.format_pending_dm_summary(rows)
    assert "1 件" in out
    assert "(unknown)" in out or "(unknown sender)" in out \
        or "(unknown time)" in out
