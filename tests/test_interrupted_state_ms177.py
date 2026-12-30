from __future__ import annotations

import datetime
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import attention
import bus_liveness

GRACE = 300


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _fresh(now):
    return _iso(now - datetime.timedelta(seconds=5))


def _stale(now):
    return _iso(now - datetime.timedelta(seconds=GRACE + 600))


_WORKING_DECLARATIONS = sorted(
    bus_liveness.DECLARABLE_STATES - {bus_liveness.STATE_TERMINATED})


def assert_interrupted_contract(derive):
    now = _now()

    for declared in _WORKING_DECLARATIONS:
        got = derive(declared, _stale(now), False, now, GRACE)
        assert got == bus_liveness.STATE_INTERRUPTED, (
            f"not-live + stale {declared!r} must derive 中断 "
            f"({bus_liveness.STATE_INTERRUPTED!r}), got {got!r}")

    for bad_stamp in (None, "", "not-a-date"):
        got = derive(bus_liveness.STATE_RUNNING, bad_stamp, False, now, GRACE)
        assert got == bus_liveness.STATE_INTERRUPTED, (
            f"not-live + undatable declaration ({bad_stamp!r}) must derive 中断, "
            f"got {got!r}")

    for declared in _WORKING_DECLARATIONS:
        got = derive(declared, _fresh(now), False, now, GRACE)
        assert got == declared, (
            f"not-live + FRESH {declared!r} must stay {declared!r} "
            f"(grace window), got {got!r}")

    for stamp in (_fresh(now), _stale(now), None):
        got = derive(bus_liveness.STATE_TERMINATED, stamp, False, now, GRACE)
        assert got == bus_liveness.STATE_TERMINATED, (
            f"declared terminated (stamp={stamp!r}) must stay 正常終了, got {got!r}")

    for declared in (None, "", "made-up-native-state"):
        got = derive(declared, None, True, now, GRACE)
        assert got == bus_liveness.STATE_UNKNOWN, (
            f"live + undeclared ({declared!r}) must stay unknown, got {got!r}")
    for declared in _WORKING_DECLARATIONS:
        got = derive(declared, _stale(now), True, now, GRACE)
        assert got == declared, (
            f"LIVE + stale {declared!r} must stay {declared!r} (the heartbeat "
            f"re-affirms it), got {got!r}")

    got = derive(None, None, False, now, GRACE)
    assert got == bus_liveness.STATE_TERMINATED, (
        f"never-declared + not live must stay terminated, got {got!r}")


def _regressed_to_unknown(*args, **kwargs):
    got = bus_liveness.derive_state(*args, **kwargs)
    return bus_liveness.STATE_UNKNOWN if got == bus_liveness.STATE_INTERRUPTED else got


def _regressed_to_terminated(*args, **kwargs):
    got = bus_liveness.derive_state(*args, **kwargs)
    return bus_liveness.STATE_TERMINATED if got == bus_liveness.STATE_INTERRUPTED else got


def _regressed_grace_dropped(declared_state, declared_at, live, now, grace):
    got = bus_liveness.derive_state(declared_state, declared_at, live, now, grace)
    if (not live and declared_state in _WORKING_DECLARATIONS
            and got == declared_state):
        return bus_liveness.STATE_INTERRUPTED
    return got


class TestInterruptedContract:
    def test_real_derivation_satisfies_the_contract(self):
        assert_interrupted_contract(bus_liveness.derive_state)


class TestTheTestBitesOnRegression:
    @pytest.mark.parametrize("regressed,probe_stamp,wrong_verdict,label", [
        (_regressed_to_unknown, _stale, bus_liveness.STATE_UNKNOWN,
         "中断 → unknown (the pre-ms-177 branch)"),
        (_regressed_to_terminated, _stale, bus_liveness.STATE_TERMINATED,
         "中断 → terminated (accidental death read as clean exit)"),
        (_regressed_grace_dropped, _fresh, bus_liveness.STATE_INTERRUPTED,
         "grace window dropped (a blip flashes as 中断)"),
    ])
    def test_contract_fails_on_regression(self, regressed, probe_stamp,
                                          wrong_verdict, label):
        with pytest.raises(AssertionError):
            assert_interrupted_contract(regressed)
        now = _now()
        args = (bus_liveness.STATE_RUNNING, probe_stamp(now), False, now, GRACE)
        assert regressed(*args) == wrong_verdict, (
            f"{label}: the regressed impl should return {wrong_verdict!r} at its "
            f"probe input, got {regressed(*args)!r} — the wrapper is a no-op and "
            f"this proof is vacuous")
        assert bus_liveness.derive_state(*args) != wrong_verdict, (
            f"{label}: the REAL derivation also returns {wrong_verdict!r} here, "
            f"so this probe does not distinguish regression from correct behaviour")

    def test_an_unchanged_passthrough_does_NOT_fail(self):
        assert_interrupted_contract(
            lambda *a, **k: bus_liveness.derive_state(*a, **k))


class TestInterruptedIsWiredIntoTheStateVocabulary:
    def test_interrupted_is_in_the_canonical_range(self):
        assert bus_liveness.STATE_INTERRUPTED in bus_liveness.ALL_STATES

    def test_interrupted_is_not_declarable(self):
        assert bus_liveness.STATE_INTERRUPTED not in bus_liveness.DECLARABLE_STATES
        now = _now()
        assert bus_liveness.derive_state(
            bus_liveness.STATE_INTERRUPTED, _fresh(now), True, now, GRACE
        ) == bus_liveness.STATE_UNKNOWN

    def test_roster_ranks_interrupted_above_a_clean_exit(self):
        order = attention._ROSTER_STATE_ORDER
        assert order[bus_liveness.STATE_INTERRUPTED] < order[bus_liveness.STATE_TERMINATED]
