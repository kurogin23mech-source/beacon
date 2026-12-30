from __future__ import annotations

import datetime

import pytest

import bus_liveness

WINDOW = 300
RUNNING_LIMIT = 1800


def _now():
    return datetime.datetime(2026, 10, 1, 12, 0, tzinfo=datetime.timezone.utc)


def _ago(seconds):
    return (_now() - datetime.timedelta(seconds=seconds)).isoformat().replace(
        "+00:00", "Z")


def _derive(declared, age_s, live=True, limit=RUNNING_LIMIT):
    return bus_liveness.derive_state(
        declared, _ago(age_s), live, _now(), WINDOW,
        running_stale_after_seconds=limit)


class TestStuckRunningIsCorrected:
    def test_observed_stuck_row_becomes_unknown(self):
        assert _derive("running", 2308) == bus_liveness.STATE_UNKNOWN

    def test_fresh_running_stays_running(self):
        assert _derive("running", 10) == bus_liveness.STATE_RUNNING

    def test_boundary_is_not_corrected(self):
        assert _derive("running", RUNNING_LIMIT) == bus_liveness.STATE_RUNNING
        assert _derive("running", RUNNING_LIMIT + 1) == bus_liveness.STATE_UNKNOWN

    def test_long_single_tool_call_is_not_corrected(self):
        for seconds in (210, 600, 1200):
            assert _derive("running", seconds) == bus_liveness.STATE_RUNNING, seconds


class TestWaitStatesAreNeverAgedOut:
    @pytest.mark.parametrize("state", ["awaiting_human", "blocked", "idle"])
    @pytest.mark.parametrize("age", [2308, 86400, 30 * 86400])
    def test_non_running_declarations_are_untouched(self, state, age):
        assert _derive(state, age) == state

    def test_terminated_stays_terminal(self):
        assert _derive("terminated", 30 * 86400) == bus_liveness.STATE_TERMINATED


class TestOptIn:
    @pytest.mark.parametrize("limit", [None, 0, -1])
    def test_disabled_limit_keeps_the_old_behaviour(self, limit):
        assert _derive("running", 2308, limit=limit) == bus_liveness.STATE_RUNNING

    def test_existing_positional_callers_are_unaffected(self):
        assert bus_liveness.derive_state(
            "running", _ago(2308), True, _now(), WINDOW) \
            == bus_liveness.STATE_RUNNING


class TestNotLivePathUnchanged:
    def test_stale_and_not_live_is_still_interrupted(self):
        assert _derive("running", 2308, live=False) == bus_liveness.STATE_INTERRUPTED

    def test_fresh_and_not_live_still_trusts_the_declaration(self):
        assert _derive("running", 10, live=False) == bus_liveness.STATE_RUNNING


class TestServerWiring:
    @classmethod
    def setup_class(cls):
        from pathlib import Path
        cls.src = (Path(bus_liveness.__file__).resolve().parents[1]
                   / "server" / "app.py").read_text(encoding="utf-8")

    def test_server_passes_the_threshold(self):
        import re
        calls = list(re.finditer(
            r"bus_liveness\.derive_state(?:_with_origin)?\(", self.src))
        assert calls, (
            "server が状態導出を呼んでいない — 綴りを変えたなら "
            "bus_liveness.derive_state / derive_state_with_origin のどちらかに揃える")
        for m in calls:
            block = self.src[m.start():m.start() + 400]
            assert "running_stale_after_seconds=" in block, (
                f"server の状態導出 ({m.group(0)}, 位置 {m.start()}) が閾値を "
                "渡していない = その経路では止まった作業中が訂正されない")

    def test_threshold_is_generous_enough_for_a_long_tool_call(self):
        import re
        m = re.search(r'BEACON_RUNNING_DECL_STALE_AGE_S", "(\d+)"', self.src)
        assert m, "閾値の既定が読めない"
        assert int(m.group(1)) >= 900, (
            "既定が短すぎる — 長いテスト実行や CI 待ちを「止まった」と誤判定する")
