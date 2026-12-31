from __future__ import annotations

import datetime
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import bus_liveness


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


class TestStampState:
    @pytest.fixture(autouse=True)
    def _app(self, monkeypatch):
        import app as app_module
        monkeypatch.setattr(app_module.redis_client, "ws_session_live",
                            lambda pid, sid: None)
        monkeypatch.setattr(app_module.db, "get_bus_cursor", lambda pid, rid: {})
        monkeypatch.setattr(app_module.db, "list_bus_events", lambda pid, **k: [])
        return app_module

    def _live_row(self, now, **extra):
        row = {"session_id": "sv-x",
               "last_poll_at": _iso(now - datetime.timedelta(seconds=3)),
               "last_active": _iso(now - datetime.timedelta(seconds=3)),
               "poll_interval_ms": 5000}
        row.update(extra)
        return row

    def _dead_row(self, now, **extra):
        row = {"session_id": "sv-dead",
               "last_poll_at": _iso(now - datetime.timedelta(hours=1)),
               "poll_interval_ms": 5000}
        row.update(extra)
        return row

    def test_live_fresh_awaiting_human(self, _app):
        now = _now()
        since = _iso(now - datetime.timedelta(seconds=30))
        row = self._live_row(now, declared_state="awaiting_human",
                             declared_at=_iso(now - datetime.timedelta(seconds=30)),
                             state_since=since)
        _app._stamp_session_liveness(row, "proj", now)
        assert row["live"] is True
        assert row["state"] == bus_liveness.STATE_AWAITING_HUMAN
        assert row["state_since"] == since

    def test_long_waiting_awaiting_human_keeps_old_state_since(self, _app):
        now = _now()
        hours_ago = _iso(now - datetime.timedelta(hours=3))
        row = self._live_row(now, declared_state="awaiting_human",
                             declared_at=hours_ago, state_since=hours_ago)
        _app._stamp_session_liveness(row, "proj", now)
        assert row["state"] == bus_liveness.STATE_AWAITING_HUMAN
        assert row["state_since"] == hours_ago

    def test_live_no_declaration_is_unknown(self, _app):
        now = _now()
        row = self._live_row(now)
        _app._stamp_session_liveness(row, "proj", now)
        assert row["live"] is True
        assert row["state"] == bus_liveness.STATE_UNKNOWN
        assert row["state_since"]

    def test_not_live_stale_declaration_is_interrupted(self, _app):
        now = _now()
        old = _iso(now - datetime.timedelta(hours=1))
        row = self._dead_row(now, declared_state="awaiting_human",
                             declared_at=old, state_since=old)
        _app._stamp_session_liveness(row, "proj", now)
        assert row["live"] is False
        assert row["state"] == bus_liveness.STATE_INTERRUPTED
        assert row["state_since"] == old

    def test_not_live_no_declaration_is_terminated(self, _app):
        now = _now()
        row = self._dead_row(now)
        _app._stamp_session_liveness(row, "proj", now)
        assert row["live"] is False
        assert row["state"] == bus_liveness.STATE_TERMINATED

    def test_declared_terminated_stays_terminated(self, _app):
        now = _now()
        row = self._dead_row(now, declared_state="terminated",
                             declared_at=_iso(now - datetime.timedelta(seconds=5)),
                             state_since=_iso(now - datetime.timedelta(seconds=5)))
        _app._stamp_session_liveness(row, "proj", now)
        assert row["state"] == bus_liveness.STATE_TERMINATED

    def test_liveness_does_not_fabricate_state_detail(self, _app):
        now = _now()
        row = self._live_row(now, declared_state="awaiting_human",
                             declared_at=_iso(now - datetime.timedelta(seconds=5)),
                             state_since=_iso(now - datetime.timedelta(seconds=5)))
        assert "state_detail" not in row
        _app._stamp_session_liveness(row, "proj", now)
        assert row["state"] == bus_liveness.STATE_AWAITING_HUMAN
        assert "state_detail" not in row

    def test_liveness_preserves_stored_state_detail(self, _app):
        now = _now()
        row = self._live_row(now, declared_state="awaiting_human",
                             declared_at=_iso(now - datetime.timedelta(seconds=5)),
                             state_since=_iso(now - datetime.timedelta(seconds=5)),
                             state_detail="Claude needs your permission to use Bash")
        _app._stamp_session_liveness(row, "proj", now)
        assert row["state_detail"] == "Claude needs your permission to use Bash"
