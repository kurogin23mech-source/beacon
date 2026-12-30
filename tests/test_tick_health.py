import datetime
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))
sys.path.insert(0, str(REPO / "scripts"))

import tick_health as th


NOW = datetime.datetime(2026, 7, 24, 12, 0, 0, tzinfo=datetime.timezone.utc)


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def test_ok_when_recent():
    last = _iso(NOW - datetime.timedelta(seconds=30))
    h = th.evaluate_tick_health(last, NOW)
    assert h["status"] == "ok"
    assert 29 <= h["seconds_since"] <= 31


def test_stale_when_beyond_threshold():
    last = _iso(NOW - datetime.timedelta(seconds=700))
    h = th.evaluate_tick_health(last, NOW, stale_after_seconds=600)
    assert h["status"] == "stale"
    assert h["seconds_since"] > 600


def test_boundary_exactly_at_threshold_is_ok():
    last = _iso(NOW - datetime.timedelta(seconds=600))
    h = th.evaluate_tick_health(last, NOW, stale_after_seconds=600)
    assert h["status"] == "ok"


def test_never_when_empty():
    h = th.evaluate_tick_health("", NOW)
    assert h["status"] == "never"
    assert h["seconds_since"] is None
    assert h["last_tick_at"] == ""


def test_never_within_boot_grace_stays_never():
    h = th.evaluate_tick_health("", NOW, uptime_seconds=60, never_grace_seconds=300)
    assert h["status"] == "never"
    assert th.should_alert(h, reachable=True) is False


def test_never_past_grace_promotes_to_stale_and_alerts():
    h = th.evaluate_tick_health("", NOW, uptime_seconds=1000, never_grace_seconds=300)
    assert h["status"] == "stale"
    assert th.should_alert(h, reachable=True) is True
    msg = th.format_alert_message(True, h, "https://x")
    assert "一度も発火していません" in msg


def test_never_without_uptime_stays_conservative():
    h = th.evaluate_tick_health("", NOW, uptime_seconds=None)
    assert h["status"] == "never"
    assert th.should_alert(h, reachable=True) is False


def test_never_when_unparseable():
    h = th.evaluate_tick_health("not-a-timestamp", NOW)
    assert h["status"] == "never"


def test_naive_timestamp_treated_as_utc():
    h = th.evaluate_tick_health("2026-07-24T11:59:30.000000", NOW)
    assert h["status"] == "ok"


def test_should_alert_on_unreachable():
    assert th.should_alert({"status": "ok"}, reachable=False) is True


def test_should_alert_on_stale():
    assert th.should_alert({"status": "stale"}, reachable=True) is True


def test_no_alert_on_ok():
    assert th.should_alert({"status": "ok"}, reachable=True) is False


def test_no_alert_on_never_reachable():
    assert th.should_alert({"status": "never"}, reachable=True) is False


def test_dedup_key_distinguishes_outage_nature():
    assert th.alert_dedup_key(False, {}) == "unreachable"
    assert th.alert_dedup_key(True, {"status": "stale"}) != "unreachable"


def _make_send(record):
    def _send(recipient, text):
        record.append((recipient, text))
        return True
    return _send


def _load_monitor():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "tick_health_monitor", REPO / "scripts" / "tick-health-monitor.py")
    mon = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mon)
    return mon


def test_decide_alerts_once_then_dedups():
    mon = _load_monitor()

    sent = []
    payload = {"last_tick_at": _iso(NOW - datetime.timedelta(seconds=900))}
    live = [{"live": True, "user_id": "owner", "session_id": "sv-1",
             "last_active": "2026-07-24T11:59:00Z"}]

    v1 = mon.decide_and_alert(
        reachable=True, payload=payload, now=NOW, prod_url="https://x",
        owner_user_id="owner", live_sessions=live, last_alerted_key="",
        send=_make_send(sent))
    assert v1["alerted"] is True
    assert len(sent) == 1

    v2 = mon.decide_and_alert(
        reachable=True, payload=payload, now=NOW, prod_url="https://x",
        owner_user_id="owner", live_sessions=live,
        last_alerted_key=v1["dedup_key"], send=_make_send(sent))
    assert v2.get("dedup") is True
    assert len(sent) == 1


def test_decide_no_alert_when_ok():
    mon = _load_monitor()

    sent = []
    payload = {"last_tick_at": _iso(NOW - datetime.timedelta(seconds=30))}
    v = mon.decide_and_alert(
        reachable=True, payload=payload, now=NOW, prod_url="https://x",
        owner_user_id="owner", live_sessions=[], last_alerted_key="",
        send=_make_send(sent))
    assert v["alerted"] is False
    assert sent == []
