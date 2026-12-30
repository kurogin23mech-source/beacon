from __future__ import annotations

import datetime
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import operation_period as op_period

UTC = datetime.timezone.utc


def _dt(h, m, s=0):
    return datetime.datetime(2026, 8, 24, h, m, s, tzinfo=UTC)


@pytest.mark.parametrize("freq", ["", "daily", "weekdays", "weekly", "monthly",
                                  "something-unknown"])
def test_day_or_coarser_returns_date(freq):
    assert op_period.period_key(freq, _dt(9, 5)) == "2026-08-24"


def test_backward_compat_equals_old_date_key():
    now = _dt(23, 59, 59)
    assert op_period.period_key("daily", now) == now.date().isoformat()


def test_hourly_same_hour_same_key_different_hour_differs():
    assert op_period.period_key("hourly", _dt(9, 5)) == \
        op_period.period_key("hourly", _dt(9, 55))
    assert op_period.period_key("hourly", _dt(9, 5)) != \
        op_period.period_key("hourly", _dt(10, 5))


def test_minute_bucket_dedup_within_window_across_windows_differ():
    assert op_period.period_key("5min", _dt(9, 2)) == \
        op_period.period_key("5min", _dt(9, 4))
    assert op_period.period_key("5min", _dt(9, 2)) != \
        op_period.period_key("5min", _dt(9, 7))


def test_no_double_fire_same_period_allows_across_periods():
    a = op_period.period_key("hourly", _dt(9, 5))
    b = op_period.period_key("hourly", _dt(9, 40))
    assert a == b
    c = op_period.period_key("hourly", _dt(11, 5))
    assert c != a


def test_second_bucket_for_circular_cadence():
    assert op_period.period_key("30s", _dt(9, 0, 10)) == \
        op_period.period_key("30s", _dt(9, 0, 20))
    assert op_period.period_key("30s", _dt(9, 0, 10)) != \
        op_period.period_key("30s", _dt(9, 0, 40))


def test_minute_aliases_and_zero_guard():
    for freq in ("5m", "5min", "5 minutes"):
        assert op_period.period_key(freq, _dt(9, 2)).startswith("2026-08-24-m5-")
    assert op_period.period_key("0min", _dt(9, 2)) == "2026-08-24"


os.environ["BEACON_OPERATIONS_BACKEND"] = "mock"

from fastapi.testclient import TestClient

import app as app_module

_client = TestClient(app_module.app)
PID = "beacon-b95643"


@pytest.fixture
def claim_env(monkeypatch):
    project = {
        "name": "T", "milestones": [], "owner": "u1", "members": [],
        "schema_version": 1,
        "operations": [
            {"id": "op-hourly", "status": "open",
             "schedule": {"frequency": "hourly"}, "entries": []},
            {"id": "op-daily", "status": "open",
             "schedule": {"frequency": "daily"}, "entries": []},
        ],
    }
    monkeypatch.setattr(app_module.db, "get_project", lambda pid: project)
    captured = {}

    def fake_claim(project_id, op_id, period, session_id):
        captured["period"] = period
        return {"claimed": True, "claimed_by": session_id, "claimed_at": "t"}

    monkeypatch.setattr(app_module.db, "claim_operation_fire_if_new", fake_claim)
    monkeypatch.setattr(app_module, "_auth_enabled", False)
    return captured


def test_endpoint_uses_hourly_bucket(claim_env):
    r = _client.post(f"/api/projects/{PID}/operation-fires/op-hourly/claim",
                     json={"session_id": "s1"})
    assert r.status_code == 200, r.text
    assert "T" in claim_env["period"]


def test_endpoint_uses_date_bucket_for_daily(claim_env):
    r = _client.post(f"/api/projects/{PID}/operation-fires/op-daily/claim",
                     json={"session_id": "s1"})
    assert r.status_code == 200, r.text
    assert "T" not in claim_env["period"]
    assert claim_env["period"].count("-") == 2
