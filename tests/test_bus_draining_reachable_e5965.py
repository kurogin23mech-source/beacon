from __future__ import annotations

import copy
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


class TestDeriveDraining:
    def test_stale_unread_is_not_draining(self):
        now = _now()
        old = _iso(now - datetime.timedelta(seconds=600))
        assert bus_liveness.derive_draining(old, now, 300) is False

    def test_recent_unread_is_still_draining(self):
        now = _now()
        fresh = _iso(now - datetime.timedelta(seconds=5))
        assert bus_liveness.derive_draining(fresh, now, 300) is True

    def test_no_backlog_is_unknown_not_healthy(self):
        assert bus_liveness.derive_draining("", _now(), 300) is None

    def test_unparseable_is_unknown(self):
        assert bus_liveness.derive_draining("not-a-date", _now(), 300) is None

    def test_reachable_only_false_on_definitive_wedge(self):
        assert bus_liveness.is_reachable(True, True) is True
        assert bus_liveness.is_reachable(True, None) is True
        assert bus_liveness.is_reachable(True, False) is False
        assert bus_liveness.is_reachable(False, True) is False

    def test_classify_send_delivery_three_tiers(self):
        assert bus_liveness.classify_send_delivery(True, True) == bus_liveness.SEND_NORMAL
        assert bus_liveness.classify_send_delivery(True, None) == bus_liveness.SEND_NORMAL
        assert bus_liveness.classify_send_delivery(True, False) == bus_liveness.SEND_WEDGED
        assert bus_liveness.classify_send_delivery(False, False) == bus_liveness.SEND_NOT_LIVE
        assert bus_liveness.classify_send_delivery(False, True) == bus_liveness.SEND_NOT_LIVE


class TestStampReachability:
    @pytest.fixture(autouse=True)
    def _app(self, monkeypatch):
        import app as app_module
        monkeypatch.setattr(app_module.redis_client, "ws_session_live",
                            lambda pid, sid: None)
        return app_module

    def _live_session(self, now):
        return {"session_id": "sv-fork",
                "last_poll_at": _iso(now - datetime.timedelta(seconds=3)),
                "last_active": _iso(now - datetime.timedelta(seconds=3)),
                "poll_interval_ms": 5000}

    def test_idle_fork_with_no_backlog_stays_live_and_reachable(self, _app, monkeypatch):
        now = _now()
        monkeypatch.setattr(_app.db, "get_bus_cursor", lambda pid, rid: {})
        monkeypatch.setattr(_app.db, "list_bus_events", lambda pid, **k: [])
        s = self._live_session(now)
        draining = _app._stamp_session_liveness(s, "proj", now)
        assert s["live"] is True
        assert draining is None
        assert s["reachable"] is True

    def test_live_but_stale_backlog_is_wedged_not_reachable(self, _app, monkeypatch):
        now = _now()
        old = _iso(now - datetime.timedelta(seconds=600))
        monkeypatch.setattr(_app.db, "get_bus_cursor", lambda pid, rid: {})
        monkeypatch.setattr(_app.db, "list_bus_events", lambda pid, **k: [
            {"event_id": "old1", "channel": "dm", "sender_session_id": "sv-other",
             "created_at": old, "payload": {"recipient_session_id": "sv-fork"}},
        ])
        s = self._live_session(now)
        draining = _app._stamp_session_liveness(s, "proj", now)
        assert s["live"] is True
        assert draining is False
        assert s["reachable"] is False

    def test_not_live_skips_scan_and_is_unreachable(self, _app, monkeypatch):
        now = _now()
        calls = {"n": 0}

        def _count_list(pid, **k):
            calls["n"] += 1
            return []
        monkeypatch.setattr(_app.db, "get_bus_cursor", lambda pid, rid: {})
        monkeypatch.setattr(_app.db, "list_bus_events", _count_list)
        s = {"session_id": "sv-dead",
             "last_poll_at": _iso(now - datetime.timedelta(hours=1)),
             "poll_interval_ms": 5000}
        draining = _app._stamp_session_liveness(s, "proj", now)
        assert s["live"] is False
        assert draining is None
        assert s["reachable"] is False
        assert calls["n"] == 0


PROJECT_ID = "test-draining-e5965"

_PROJECT_DOC = {
    "name": "test", "milestones": [], "owner": "uid-alice",
    "owner_email": "alice@example.com",
    "members": [
        {"user_id": "uid-alice", "email": "alice@example.com", "role": "owner"},
    ],
}


class _FakeVerify:
    rejection_reason = None
    effective_tier = "T1"
    steps: dict = {}

    def to_audit_dict(self):
        return {}


class TestSendPathGraded:
    @pytest.fixture
    def wired(self, monkeypatch):
        import app as app_module
        import store_router as db_module
        import firestore_client

        now = _now()
        sessions = [
            {"session_id": "sv-alice", "user_id": "uid-alice",
             "actor": {"email": "alice@example.com"}},
            {"session_id": "sv-rehab", "user_id": "uid-alice",
             "actor": {"email": "alice@example.com"},
             "last_poll_at": _iso(now - datetime.timedelta(seconds=3)),
             "poll_interval_ms": 5000},
        ]
        backlog = {"events": []}

        def _list_bus_events(pid, **k):
            return copy.deepcopy(backlog["events"])

        seq = [0]

        def _append(pid, data):
            seq[0] += 1
            return f"ev-{seq[0]:06d}"

        for name, ref in (
            ("append_bus_event", _append),
            ("list_bus_events", _list_bus_events),
            ("list_sessions", lambda pid: copy.deepcopy(sessions)),
            ("get_project", lambda pid: copy.deepcopy(_PROJECT_DOC)),
            ("save_project", lambda pid, data: None),
            ("list_projects", lambda: []),
            ("append_bus_audit", lambda pid, rec: "audit-1"),
            ("append_decision_event", lambda *a, **k: "dec-1"),
            ("list_treks", lambda *a, **k: []),
            ("get_bus_cursor", lambda pid, rid: {}),
            ("get_or_create_user", lambda *a, **k: None),
        ):
            monkeypatch.setattr(firestore_client, name, ref, raising=False)
            monkeypatch.setattr(db_module, name, ref, raising=False)

        monkeypatch.setattr(app_module.envelope_mod, "verify",
                            lambda *a, **k: _FakeVerify())
        monkeypatch.setattr(app_module.envelope_mod, "validate_t5_payload",
                            lambda p: None)
        monkeypatch.setattr(app_module.envelope_mod, "decide_delivery",
                            lambda **k: "propose-to-ai")
        monkeypatch.setattr(app_module.redis_client, "ws_session_live",
                            lambda pid, sid: None)
        monkeypatch.setattr(app_module, "_start_watcher", lambda pid: None)
        monkeypatch.setattr(app_module, "_stop_watcher", lambda pid: None)
        monkeypatch.setattr(app_module, "_auth_enabled", False)

        async def _noop_fanout(pid, event):
            return None
        monkeypatch.setattr(app_module, "_fanout_bus_event", _noop_fanout)
        return app_module, backlog

    def _post(self, app_module):
        from fastapi.testclient import TestClient
        body = {
            "channel": "dm", "sender_session_id": "sv-alice",
            "payload": {"text": "hi", "recipient_session_id": "sv-rehab"},
            "envelope": {"tier": "T1", "actions_authorized": []},
        }
        client = TestClient(app_module.app)
        return client.post(f"/api/projects/{PROJECT_ID}/bus", json=body)

    def test_send_to_wedged_recipient_flags_delivery_uncertain(self, wired):
        app_module, backlog = wired
        backlog["events"] = [
            {"event_id": "old1", "channel": "dm", "sender_session_id": "sv-x",
             "created_at": _iso(_now() - datetime.timedelta(seconds=600)),
             "payload": {"recipient_session_id": "sv-rehab"}},
        ]
        resp = self._post(app_module)
        assert resp.status_code == 200, resp.text
        out = resp.json()
        assert out.get("recipient_wedged") is True
        assert out.get("delivery_uncertain") is True

    def test_send_to_normal_recipient_is_byte_unchanged(self, wired):
        app_module, backlog = wired
        backlog["events"] = []
        resp = self._post(app_module)
        assert resp.status_code == 200, resp.text
        out = resp.json()
        assert "recipient_wedged" not in out
        assert "delivery_uncertain" not in out


class TestDrainingDoesNotRewardNotReceiving:
    def test_never_received_and_drained_instantly_are_distinguishable(self):
        now = _now()
        never_received = bus_liveness.derive_draining("", now, 300)
        drained_fast = bus_liveness.derive_draining(
            _iso(now - datetime.timedelta(seconds=5)), now, 300)
        assert never_received is None, "送られた実績が無いのに健全と主張している"
        assert drained_fast is True, "実際に消化している証拠は True であるべき"
        assert never_received is not drained_fast

    def test_true_requires_observed_consumption(self):
        now = _now()
        assert bus_liveness.derive_draining(
            _iso(now - datetime.timedelta(seconds=1)), now, 300) is True
        for no_evidence in ("", None, "not-a-date"):
            assert bus_liveness.derive_draining(no_evidence, now, 300) is None

    def test_delivery_behaviour_is_unchanged_by_the_honesty_fix(self):
        for v in (None, True):
            assert bus_liveness.is_reachable(True, v) is True
            assert bus_liveness.classify_send_delivery(True, v) \
                == bus_liveness.SEND_NORMAL
        assert bus_liveness.is_reachable(True, False) is False
        assert bus_liveness.classify_send_delivery(True, False) \
            == bus_liveness.SEND_WEDGED

    def test_wedge_detection_is_untouched(self):
        now = _now()
        assert bus_liveness.derive_draining(
            _iso(now - datetime.timedelta(seconds=600)), now, 300) is False


class TestDeliveredToRecipient:
    def test_own_receipt_counts_as_consumed(self):
        assert bus_liveness.delivered_to_recipient(
            {"delivered_at": "2026-10-02T01:00:00Z", "delivered_by": "sv-a"},
            "sv-a") is True

    def test_another_sessions_receipt_does_not_count(self):
        assert bus_liveness.delivered_to_recipient(
            {"delivered_at": "2026-10-02T01:00:00Z", "delivered_by": "sv-other"},
            "sv-a") is False

    def test_no_receipt_is_not_consumed(self):
        assert bus_liveness.delivered_to_recipient(
            {"created_at": "2026-10-02T01:00:00Z"}, "sv-a") is False

    def test_unattributed_receipt_is_not_consumed(self):
        assert bus_liveness.delivered_to_recipient(
            {"delivered_at": "2026-10-02T01:00:00Z", "delivered_by": ""},
            "sv-a") is False

    def test_bad_input_is_not_consumed(self):
        assert bus_liveness.delivered_to_recipient(None, "sv-a") is False
        assert bus_liveness.delivered_to_recipient({"delivered_at": "t",
                                                    "delivered_by": "sv-a"},
                                                   "") is False


class TestStaleCursorDoesNotFakeAWedge:
    @pytest.fixture(autouse=True)
    def _app(self, monkeypatch):
        import app as app_module
        monkeypatch.setattr(app_module.redis_client, "ws_session_live",
                            lambda pid, sid: None)
        return app_module

    def _live_session(self, now):
        return {"session_id": "sv-main",
                "last_poll_at": _iso(now - datetime.timedelta(seconds=3)),
                "last_active": _iso(now - datetime.timedelta(seconds=3)),
                "poll_interval_ms": 5000}

    def _dm(self, created_at, *, delivered_by=None, recipient="sv-main"):
        e = {"event_id": "e1", "channel": "dm", "sender_session_id": "sv-peer",
             "created_at": created_at,
             "payload": {"recipient_session_id": recipient}}
        if delivered_by is not None:
            e["delivered_at"] = created_at
            e["delivered_by"] = delivered_by
        return e

    def test_delivered_dm_behind_a_frozen_cursor_is_not_a_wedge(self, _app,
                                                                monkeypatch):
        now = _now()
        old = _iso(now - datetime.timedelta(hours=10))
        monkeypatch.setattr(_app.db, "get_bus_cursor", lambda pid, rid: {
            "last_seen_at": _iso(now - datetime.timedelta(hours=25))})
        monkeypatch.setattr(_app.db, "list_bus_events", lambda pid, **k: [
            self._dm(old, delivered_by="sv-main"),
        ])
        s = self._live_session(now)
        draining = _app._stamp_session_liveness(s, "proj", now)
        assert s["live"] is True
        assert draining is None, "配信済なのに未消化のバックログと数えている"
        assert s["reachable"] is True, "配信できているセッションを到達不能と判定した"

    def test_undelivered_dm_is_still_a_wedge(self, _app, monkeypatch):
        now = _now()
        old = _iso(now - datetime.timedelta(seconds=600))
        monkeypatch.setattr(_app.db, "get_bus_cursor", lambda pid, rid: {})
        monkeypatch.setattr(_app.db, "list_bus_events", lambda pid, **k: [
            self._dm(old),
        ])
        s = self._live_session(now)
        draining = _app._stamp_session_liveness(s, "proj", now)
        assert s["live"] is True
        assert draining is False
        assert s["reachable"] is False

    def test_receipt_by_another_session_does_not_clear_my_backlog(self, _app,
                                                                  monkeypatch):
        now = _now()
        old = _iso(now - datetime.timedelta(seconds=600))
        monkeypatch.setattr(_app.db, "get_bus_cursor", lambda pid, rid: {})
        monkeypatch.setattr(_app.db, "list_bus_events", lambda pid, **k: [
            {"event_id": "b1", "channel": "operation-trigger",
             "sender_session_id": "sv-peer", "created_at": old, "payload": {},
             "delivered_at": old, "delivered_by": "sv-someone-else"},
        ])
        s = self._live_session(now)
        draining = _app._stamp_session_liveness(s, "proj", now)
        assert draining is False
        assert s["reachable"] is False

    def test_oldest_unconsumed_wins_over_a_newer_delivered_one(self, _app,
                                                               monkeypatch):
        now = _now()
        delivered = _iso(now - datetime.timedelta(hours=3))
        stuck = _iso(now - datetime.timedelta(seconds=900))
        monkeypatch.setattr(_app.db, "get_bus_cursor", lambda pid, rid: {})
        monkeypatch.setattr(_app.db, "list_bus_events", lambda pid, **k: [
            self._dm(delivered, delivered_by="sv-main"),
            self._dm(stuck),
        ])
        s = self._live_session(now)
        draining = _app._stamp_session_liveness(s, "proj", now)
        assert draining is False, "未消化の最古を飛ばして健全と判定した"


class TestTriStateIsNotPublished:
    @pytest.fixture(autouse=True)
    def _app(self, monkeypatch):
        import app as app_module
        monkeypatch.setattr(app_module.redis_client, "ws_session_live",
                            lambda pid, sid: None)
        return app_module

    def _stamped(self, _app, monkeypatch, now, events):
        monkeypatch.setattr(_app.db, "get_bus_cursor", lambda pid, rid: {})
        monkeypatch.setattr(_app.db, "list_bus_events", lambda pid, **k: events)
        row = {"session_id": "sv-pub",
               "last_poll_at": _iso(now - datetime.timedelta(seconds=3)),
               "last_active": _iso(now - datetime.timedelta(seconds=3)),
               "poll_interval_ms": 5000}
        draining = _app._stamp_session_liveness(row, "proj", now)
        return row, draining

    def test_row_carries_reachable_but_not_draining(self, _app, monkeypatch):
        now = _now()
        row, draining = self._stamped(_app, monkeypatch, now, [])
        assert "reachable" in row, "送信判定に使う reachable は公開する"
        assert "draining" not in row, (
            "3 値の draining が公開 API の行に乗っている — truthy 判定で None が "
            "False に畳まれ、健全な多数派が『未消化』に誤分類される")
        assert draining is None, "内部 caller には戻り値で 3 値が届くこと"

    def test_wedge_still_reaches_the_send_path_through_the_return_value(
            self, _app, monkeypatch):
        now = _now()
        old = _iso(now - datetime.timedelta(seconds=600))
        row, draining = self._stamped(_app, monkeypatch, now, [
            {"event_id": "w1", "channel": "dm", "sender_session_id": "sv-peer",
             "created_at": old, "payload": {"recipient_session_id": "sv-pub"}},
        ])
        assert draining is False
        assert row["reachable"] is False
        assert bus_liveness.classify_send_delivery(row["live"], draining) \
            == bus_liveness.SEND_WEDGED

    def test_the_stamp_function_still_fills_the_rest_of_the_row(
            self, _app, monkeypatch):
        now = _now()
        row, _ = self._stamped(_app, monkeypatch, now, [])
        for key in ("poll_health", "bridge", "ws_live", "live", "reachable",
                    "heartbeat_fresh", "state", "activity", "activity_kind",
                    "user_id"):
            assert key in row, f"stamp が {key} を埋めていない (早期 return の疑い)"


class TestUnknownCarriesItsOrigin:
    def test_the_two_unknown_origins_are_distinguishable(self):
        now = _now()
        stale = _iso(now - datetime.timedelta(hours=2))
        stuck_running = bus_liveness.derive_state_with_origin(
            bus_liveness.STATE_RUNNING, stale, True, now, 600,
            running_stale_after_seconds=1800)
        never_said = bus_liveness.derive_state_with_origin(
            "", None, True, now, 600)
        assert stuck_running[0] == bus_liveness.STATE_UNKNOWN
        assert never_said[0] == bus_liveness.STATE_UNKNOWN
        assert stuck_running[1] == bus_liveness.STATE_ORIGIN_STALE_RUNNING
        assert never_said[1] == bus_liveness.STATE_ORIGIN_NEVER_DECLARED
        assert stuck_running[1] != never_said[1]

    def test_every_branch_returns_a_known_origin(self):
        now = _now()
        stale = _iso(now - datetime.timedelta(hours=2))
        fresh = _iso(now - datetime.timedelta(seconds=5))
        cases = [
            (bus_liveness.STATE_TERMINATED, stale, False),
            (bus_liveness.STATE_RUNNING, stale, True),
            (bus_liveness.STATE_AWAITING_HUMAN, stale, True),
            (bus_liveness.STATE_RUNNING, fresh, False),
            (bus_liveness.STATE_RUNNING, stale, False),
            ("", None, True),
            ("", None, False),
            ("bogus-state", stale, True),
        ]
        for declared, at, live in cases:
            state, origin = bus_liveness.derive_state_with_origin(
                declared, at, live, now, 600, running_stale_after_seconds=1800)
            assert state in bus_liveness.ALL_STATES, (declared, at, live, state)
            assert origin in bus_liveness.ALL_STATE_ORIGINS, (
                f"{(declared, at, live)} の由来が未知: {origin!r} — "
                "全経路が由来を返す契約を破っている")

    def test_the_string_api_is_unchanged(self):
        now = _now()
        stale = _iso(now - datetime.timedelta(hours=2))
        for declared, at, live in (("running", stale, True), ("", None, True),
                                   ("", None, False), ("running", stale, False)):
            assert bus_liveness.derive_state(
                declared, at, live, now, 600,
                running_stale_after_seconds=1800) == \
                bus_liveness.derive_state_with_origin(
                    declared, at, live, now, 600,
                    running_stale_after_seconds=1800)[0]


class TestStateOriginIsStampedOnTheRow:
    @pytest.fixture(autouse=True)
    def _app(self, monkeypatch):
        import app as app_module
        monkeypatch.setattr(app_module.redis_client, "ws_session_live",
                            lambda pid, sid: None)
        monkeypatch.setattr(app_module.db, "get_bus_cursor", lambda pid, rid: {})
        monkeypatch.setattr(app_module.db, "list_bus_events", lambda pid, **k: [])
        return app_module

    def _row(self, now, **over):
        row = {"session_id": "sv-o",
               "last_poll_at": _iso(now - datetime.timedelta(seconds=3)),
               "last_active": _iso(now - datetime.timedelta(seconds=3)),
               "poll_interval_ms": 5000}
        row.update(over)
        return row

    def test_stuck_running_row_says_why_it_is_unknown(self, _app, monkeypatch):
        now = _now()
        row = self._row(now, declared_state="running",
                        declared_at=_iso(now - datetime.timedelta(hours=2)))
        _app._stamp_session_liveness(row, "proj", now)
        assert row["state"] == bus_liveness.STATE_UNKNOWN
        assert row["state_origin"] == bus_liveness.STATE_ORIGIN_STALE_RUNNING, (
            "止まった『作業中』が、一度も宣言していない行と区別できない")

    def test_never_declared_row_says_so(self, _app, monkeypatch):
        now = _now()
        row = self._row(now)
        _app._stamp_session_liveness(row, "proj", now)
        assert row["state"] == bus_liveness.STATE_UNKNOWN
        assert row["state_origin"] == bus_liveness.STATE_ORIGIN_NEVER_DECLARED

    def test_origin_is_always_present_and_known(self, _app, monkeypatch):
        now = _now()
        row = self._row(now, declared_state="awaiting_human",
                        declared_at=_iso(now - datetime.timedelta(hours=5)))
        _app._stamp_session_liveness(row, "proj", now)
        assert row["state"] == bus_liveness.STATE_AWAITING_HUMAN
        assert row["state_origin"] in bus_liveness.ALL_STATE_ORIGINS
