from __future__ import annotations

import datetime
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import attention
import bus_liveness

N_PROJECTS = 40
N_FORKS = 50

_STATE_CYCLE = [
    bus_liveness.STATE_RUNNING,
    bus_liveness.STATE_AWAITING_HUMAN,
    bus_liveness.STATE_IDLE,
    bus_liveness.STATE_BLOCKED,
    bus_liveness.STATE_UNKNOWN,
    bus_liveness.STATE_TERMINATED,
]
_ATTENTION = {bus_liveness.STATE_AWAITING_HUMAN, bus_liveness.STATE_BLOCKED}


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _build_fleet():
    base = datetime.datetime(2026, 9, 7, 12, 0, 0, tzinfo=datetime.timezone.utc)
    rows = []
    idx = 0
    for p in range(N_PROJECTS):
        for f in range(N_FORKS):
            state = _STATE_CYCLE[idx % len(_STATE_CYCLE)]
            scramble = (idx * 2654435761) % (N_PROJECTS * N_FORKS)
            since = base - datetime.timedelta(minutes=scramble)
            rows.append({
                "session_id": f"sv-{p:03d}-{f:03d}",
                "project_id": f"proj-{p:03d}",
                "project_name": f"project-{p:03d}",
                "state": state,
                "state_since": _iso(since),
            })
            idx += 1
    return rows


def test_attention_scale_fold_order_and_completeness():
    rows = _build_fleet()
    total = N_PROJECTS * N_FORKS
    assert len(rows) == total

    expected_kept = sum(1 for r in rows if r["state"] in _ATTENTION)

    start = time.monotonic()
    out = attention.filter_attention(rows)
    elapsed = time.monotonic() - start

    assert len(out) == expected_kept
    assert all(r["state"] in _ATTENTION for r in out)
    folded = {bus_liveness.STATE_RUNNING, bus_liveness.STATE_IDLE,
              bus_liveness.STATE_UNKNOWN, bus_liveness.STATE_TERMINATED}
    assert not any(r["state"] in folded for r in out)

    since_seq = [r["state_since"] for r in out]
    assert since_seq == sorted(since_seq)

    assert elapsed < 1.0, f"attention fold+sort too slow at scale: {elapsed:.3f}s"


def test_attention_scale_no_state_since_rows_sort_last_at_scale():
    rows = _build_fleet()
    for i in range(0, len(rows), 7):
        if rows[i]["state"] in _ATTENTION:
            rows[i].pop("state_since", None)
    out = attention.filter_attention(rows)
    dated = [r for r in out if r.get("state_since")]
    undated = [r for r in out if not r.get("state_since")]
    assert out == dated + undated
    since_seq = [r["state_since"] for r in dated]
    assert since_seq == sorted(since_seq)
