import datetime
import os
import sys

THIS = os.path.dirname(__file__)
LIB = os.path.normpath(os.path.join(THIS, "..", "lib"))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import tick_scheduler as ts

UTC = datetime.timezone.utc
T0 = datetime.datetime(2026, 8, 20, 12, 0, 0, tzinfo=UTC)


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def test_失敗記録が無ければ発火を止めない():
    assert ts.failure_backoff_active({}, T0) is False
    assert ts.failure_backoff_active({"fire_failures": 0}, T0) is False


def test_1回目の失敗は1分待つ():
    meta = {}
    assert ts.record_failure(meta, _iso(T0)) == 1
    assert ts.failure_backoff_active(meta, T0 + datetime.timedelta(seconds=30)) is True
    assert ts.failure_backoff_active(meta, T0 + datetime.timedelta(minutes=1)) is False


def test_失敗を重ねるほど待ち時間が倍になる():
    meta = {}
    for _ in range(3):
        ts.record_failure(meta, _iso(T0))
    assert ts.failure_backoff_active(meta, T0 + datetime.timedelta(minutes=3)) is True
    assert ts.failure_backoff_active(meta, T0 + datetime.timedelta(minutes=4)) is False


def test_待ち時間には上限があり永久停止にならない():
    meta = {}
    for _ in range(20):
        ts.record_failure(meta, _iso(T0))
    cap = ts.FAILURE_BACKOFF_CAP_MINUTES
    assert ts.failure_backoff_active(meta, T0 + datetime.timedelta(minutes=cap - 1)) is True
    assert ts.failure_backoff_active(meta, T0 + datetime.timedelta(minutes=cap)) is False


def test_成功したら数え直しになる():
    meta = {}
    for _ in range(5):
        ts.record_failure(meta, _iso(T0))
    ts.clear_failure(meta)
    assert meta == {}
    assert ts.failure_backoff_active(meta, T0) is False


def test_用途ごとに独立して数える():
    meta = {}
    ts.record_failure(meta, _iso(T0), key="idle")
    assert ts.failure_backoff_active(meta, T0, key="idle") is True
    assert ts.failure_backoff_active(meta, T0, key="fire") is False


def test_記録が壊れていても発火を止めない():
    for broken in ({"fire_failures": "abc"},
                   {"fire_failures": 3},
                   {"fire_failures": 3, "fire_last_failed_at": "not-a-date"},
                   {"fire_failures": 3, "fire_last_failed_at": ""}):
        assert ts.failure_backoff_active(broken, T0) is False


def test_今日の障害そのものを再現する():
    meta = {}
    now = T0
    fired_attempts = 0
    for _ in range(60):
        if not ts.failure_backoff_active(meta, now):
            fired_attempts += 1
            ts.record_failure(meta, _iso(now))
        now += datetime.timedelta(minutes=1)
    assert fired_attempts <= 8, f"60分で{fired_attempts}回も試行している"
