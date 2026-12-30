from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import tick_scheduler as ts

NOW = "2026-07-15T12:00:00+00:00"


def _d(**kw):
    kw.setdefault("enabled", True)
    return kw


def test_enabled_never_fired_is_due():
    assert ts.is_due(_d(), NOW) is True


def test_disabled_never_due():
    assert ts.is_due(_d(enabled=False), NOW) is False
    assert ts.is_due({}, NOW) is False


def test_cadence_gate_elapsed_vs_not():
    assert ts.is_due(_d(last_fired_at="2026-07-15T11:30:00+00:00"), NOW) is False
    assert ts.is_due(_d(last_fired_at="2026-07-15T10:30:00+00:00"), NOW) is True


def test_cadence_override():
    assert ts.is_due(_d(cadence_minutes=10, last_fired_at="2026-07-15T11:45:00+00:00"), NOW) is True
    assert ts.is_due(_d(cadence_minutes=10, last_fired_at="2026-07-15T11:55:00+00:00"), NOW) is False


def test_instant_based_across_timezones():
    assert ts.is_due(_d(last_fired_at="2026-07-15T11:30:00+09:00"), NOW) is True


def test_bad_cadence_falls_back_to_default():
    assert ts.is_due(_d(cadence_minutes="oops", last_fired_at="2026-07-15T11:30:00+00:00"), NOW) is False


def test_bad_now_not_due():
    assert ts.is_due(_d(), "") is False
    assert ts.is_due(_d(), "not-a-date") is False


def test_select_due_filters():
    ds = [
        _d(),
        _d(enabled=False),
        _d(last_fired_at="2026-07-15T11:59:00+00:00"),
    ]
    due = ts.select_due(ds, NOW)
    assert len(due) == 1 and due[0] is ds[0]


def test_truthy_helper():
    assert ts.truthy(True) and ts.truthy("true") and ts.truthy("1") and ts.truthy("YES")
    assert not ts.truthy(False) and not ts.truthy("no") and not ts.truthy(None) and not ts.truthy("")


def test_entity_agnostic_descriptor_shape():
    account_contact = {"enabled": True, "cadence_minutes": 20160,
                       "last_fired_at": "2026-06-01T00:00:00+00:00"}
    assert ts.is_due(account_contact, NOW) is True
    watch = {"enabled": True, "cadence_minutes": 60, "last_fired_at": None}
    assert ts.is_due(watch, NOW) is True
