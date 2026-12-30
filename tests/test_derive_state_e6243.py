from __future__ import annotations

import datetime
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import bus_liveness

WINDOW = 300


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _fresh(now):
    return _iso(now - datetime.timedelta(seconds=5))


def _stale(now):
    return _iso(now - datetime.timedelta(seconds=WINDOW + 300))


class TestFreshDeclarationAuthoritative:
    @pytest.mark.parametrize("state", [
        bus_liveness.STATE_RUNNING,
        bus_liveness.STATE_IDLE,
        bus_liveness.STATE_AWAITING_HUMAN,
        bus_liveness.STATE_BLOCKED,
    ])
    def test_fresh_non_terminal_declaration_round_trips(self, state):
        now = _now()
        assert bus_liveness.derive_state(state, _fresh(now), True, now, WINDOW) == state
        assert bus_liveness.derive_state(state, _fresh(now), False, now, WINDOW) == state

    def test_fresh_declaration_wins_even_when_not_live(self):
        now = _now()
        assert bus_liveness.derive_state(
            bus_liveness.STATE_AWAITING_HUMAN, _fresh(now), False, now, WINDOW
        ) == bus_liveness.STATE_AWAITING_HUMAN


class TestTerminatedIsTerminal:
    def test_terminated_fresh(self):
        now = _now()
        assert bus_liveness.derive_state(
            bus_liveness.STATE_TERMINATED, _fresh(now), True, now, WINDOW
        ) == bus_liveness.STATE_TERMINATED

    def test_terminated_stays_terminated_when_stale(self):
        now = _now()
        assert bus_liveness.derive_state(
            bus_liveness.STATE_TERMINATED, _stale(now), False, now, WINDOW
        ) == bus_liveness.STATE_TERMINATED

    def test_terminated_with_no_timestamp(self):
        now = _now()
        assert bus_liveness.derive_state(
            bus_liveness.STATE_TERMINATED, None, True, now, WINDOW
        ) == bus_liveness.STATE_TERMINATED


class TestStalenessOnlyAppliesWhenNotLive:
    @pytest.mark.parametrize("state", [
        bus_liveness.STATE_RUNNING,
        bus_liveness.STATE_IDLE,
        bus_liveness.STATE_AWAITING_HUMAN,
        bus_liveness.STATE_BLOCKED,
    ])
    def test_stale_declaration_is_trusted_while_live(self, state):
        now = _now()
        assert bus_liveness.derive_state(state, _stale(now), True, now, WINDOW) == state

    def test_long_waiting_awaiting_human_stays_visible_while_live(self):
        now = _now()
        hours_ago = _iso(now - datetime.timedelta(hours=3))
        assert bus_liveness.derive_state(
            bus_liveness.STATE_AWAITING_HUMAN, hours_ago, True, now, WINDOW
        ) == bus_liveness.STATE_AWAITING_HUMAN

    def test_stale_awaiting_human_not_live_is_interrupted_not_frozen(self):
        now = _now()
        assert bus_liveness.derive_state(
            bus_liveness.STATE_AWAITING_HUMAN, _stale(now), False, now, WINDOW
        ) == bus_liveness.STATE_INTERRUPTED

    def test_fresh_declaration_not_live_is_trusted_grace_window(self):
        now = _now()
        assert bus_liveness.derive_state(
            bus_liveness.STATE_RUNNING, _fresh(now), False, now, WINDOW
        ) == bus_liveness.STATE_RUNNING


class TestNoDeclarationLivenessFallback:
    @pytest.mark.parametrize("declared", [None, "", "  ", "made-up-native-state"])
    def test_no_or_unknown_declaration_live_is_unknown(self, declared):
        now = _now()
        assert bus_liveness.derive_state(declared, None, True, now, WINDOW) \
            == bus_liveness.STATE_UNKNOWN

    @pytest.mark.parametrize("declared", [None, "", "made-up-native-state"])
    def test_no_declaration_not_live_is_terminated(self, declared):
        now = _now()
        assert bus_liveness.derive_state(declared, None, False, now, WINDOW) \
            == bus_liveness.STATE_TERMINATED

    def test_unknown_is_never_declarable(self):
        now = _now()
        assert bus_liveness.STATE_UNKNOWN not in bus_liveness.DECLARABLE_STATES
        assert bus_liveness.derive_state(
            bus_liveness.STATE_UNKNOWN, _fresh(now), True, now, WINDOW
        ) == bus_liveness.STATE_UNKNOWN
        assert bus_liveness.derive_state(
            bus_liveness.STATE_UNKNOWN, _fresh(now), False, now, WINDOW
        ) == bus_liveness.STATE_TERMINATED


class TestUndatableDeclaration:
    def test_undatable_declaration_is_trusted_while_live(self):
        now = _now()
        assert bus_liveness.derive_state(
            bus_liveness.STATE_RUNNING, None, True, now, WINDOW
        ) == bus_liveness.STATE_RUNNING

    def test_declaration_without_timestamp_is_stale_when_not_live(self):
        now = _now()
        assert bus_liveness.derive_state(
            bus_liveness.STATE_RUNNING, None, False, now, WINDOW
        ) == bus_liveness.STATE_INTERRUPTED

    def test_unparseable_timestamp_is_stale_when_not_live(self):
        now = _now()
        assert bus_liveness.derive_state(
            bus_liveness.STATE_RUNNING, "not-a-date", False, now, WINDOW
        ) == bus_liveness.STATE_INTERRUPTED

    def test_staleness_helper_boundaries(self):
        now = _now()
        assert bus_liveness._declaration_is_stale(_stale(now), now, WINDOW) is True
        assert bus_liveness._declaration_is_stale(_fresh(now), now, WINDOW) is False
        assert bus_liveness._declaration_is_stale(None, now, WINDOW) is True
        assert bus_liveness._declaration_is_stale("garbage", now, WINDOW) is True
