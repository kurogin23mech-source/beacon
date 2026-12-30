from __future__ import annotations

import ast
import os
import pathlib
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ["BEACON_OPERATIONS_BACKEND"] = "mock"
os.environ["BEACON_SCHEDULER_INTERNAL_KEY"] = "test-scheduler-key"

import pytest
from fastapi.testclient import TestClient

import app as app_module
import tick_health as th

TICK_PATH = "/api/system/tick"
HEALTH_PATH = "/api/system/tick-health"
HEADERS_OK = {"X-Beacon-Scheduler-Key": "test-scheduler-key"}
APP_PY = pathlib.Path(__file__).resolve().parents[1] / "server" / "app.py"

PID = "p-e7066"
CLAIMER = "sv-claimer-e7066"


def _project() -> dict:
    return {
        "project_id": PID,
        "name": "e7066",
        "operations": [{
            "id": "op-1",
            "title": "watch",
            "status": "open",
            "log_source": "op-1",
            "meta": {"server_tick": True, "cadence_minutes": 60,
                     "claimer_session_id": CLAIMER},
        }],
        "milestones": [{
            "id": "ms-1",
            "title": "期日を過ぎたターゲット",
            "status": "in_progress",
            "target_date": "2000-01-01",
            "occupation": {"session_id": CLAIMER},
            "entries": [],
        }],
    }


@pytest.fixture
def harness():
    db = app_module.db
    state = {"project": _project(), "appended": [], "saved": 0}

    def _append(pid, data):
        state["appended"].append((pid, data))
        return "ev-stub"

    def _save(pid, project):
        state["saved"] += 1

    def _save_marks(pid, marks, now_iso):
        import deadline_marks
        n = deadline_marks.stamp_whole_doc(state["project"], marks, now_iso)
        if n:
            state["saved"] += 1
        return n

    stubs = {
        "list_treks": lambda actor_id=None, **kw: [],
        "list_tick_candidate_project_ids": lambda *a, **kw: [PID],
        "list_all_projects": lambda *a, **kw: [{"project_id": PID}],
        "get_project": lambda pid, *a, **kw: state["project"],
        "save_project": _save,
        "get_project_deadline_scope": lambda pid, *a, **kw: state["project"],
        "save_deadline_reminder_marks": _save_marks,
        "list_sessions": lambda *a, **kw: [],
        "append_bus_event": _append,
        "list_operation_envelopes": lambda *a, **kw: [
            {"envelope": {"tier": "T1-system", "stub": True}}],
    }
    missing = object()
    saved = {name: getattr(db, name, missing) for name in stubs}
    for name, fn in stubs.items():
        setattr(db, name, fn)
    try:
        yield state
    finally:
        for name, val in saved.items():
            if val is missing:
                delattr(db, name)
            else:
                setattr(db, name, val)


def test_registry_names_are_derived_from_the_registry_itself():
    assert app_module.SCHEDULED_SOURCE_NAMES == tuple(
        name for name, _ in app_module.SCHEDULED_SOURCES)


def test_watchdog_required_sources_are_all_actually_driven():
    missing = [n for n in th.REQUIRED_SCHEDULED_SOURCES
               if n not in app_module.SCHEDULED_SOURCE_NAMES]
    assert not missing, (
        f"watchdog (lib/tick_health.REQUIRED_SCHEDULED_SOURCES) requires "
        f"{missing} but server/app.py SCHEDULED_SOURCES drives only "
        f"{list(app_module.SCHEDULED_SOURCE_NAMES)}. 定期発火から source を "
        f"落とすなら、watchdog の期待値も同時に直すこと (片方だけだと本番で "
        f"無音で止まる / 鳴り続ける)。")


def test_scheduled_sources_are_driven_only_through_the_registry():
    tree = ast.parse(APP_PY.read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "_fire_due_scheduled")
    called = {n.func.id for n in ast.walk(fn)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    forbidden = {"_fire_due_deadlines", "_fire_source_operations", "_fire_operation"}
    assert not (called & forbidden), (
        f"{sorted(called & forbidden)} is called directly inside "
        f"_fire_due_scheduled; sources must go through SCHEDULED_SOURCES so the "
        f"reported scheduled_sources cannot drift from what actually runs.")
    assert any(isinstance(n, ast.Name) and n.id == "SCHEDULED_SOURCES"
               for n in ast.walk(fn)), \
        "_fire_due_scheduled must iterate SCHEDULED_SOURCES"


def test_one_tick_fires_both_sources_and_reports_them_separately(harness):
    client = TestClient(app_module.app)
    resp = client.post(TICK_PATH, json={}, headers=HEADERS_OK)
    assert resp.status_code == 200, resp.text
    body = resp.json()

    channels = [data.get("channel") for _pid, data in harness["appended"]]
    assert "operation-trigger" in channels, (
        f"Operation が発火していない (appended channels={channels})")
    kinds = [(data.get("payload") or {}).get("kind")
             for _pid, data in harness["appended"]]
    assert "deadline-reminder" in kinds, (
        f"締切リマインドが発火していない (payload kinds={kinds})")

    assert body["scheduled_sources"] == ["operation", "deadline"]
    by_source = body["scheduled_by_source"]
    assert by_source["operation"]["fired"] == 1, by_source
    assert by_source["deadline"]["fired"] == 1, by_source

    sources = {e.get("source") for e in body["scheduled_fires"]}
    assert sources == {"operation", "deadline"}, body["scheduled_fires"]


def test_dropping_one_source_is_visible_in_the_report(harness, monkeypatch):
    monkeypatch.setattr(app_module, "SCHEDULED_SOURCES",
                        (("operation", app_module._fire_source_operations),))
    monkeypatch.setattr(app_module, "SCHEDULED_SOURCE_NAMES", ("operation",))
    client = TestClient(app_module.app)
    body = client.post(TICK_PATH, json={}, headers=HEADERS_OK).json()

    kinds = [(data.get("payload") or {}).get("kind")
             for _pid, data in harness["appended"]]
    assert "deadline-reminder" not in kinds

    assert body["scheduled_sources"] == ["operation"], "tick の応答が追従していない"
    health = client.get(HEALTH_PATH).json()
    assert health["scheduled_sources"] == ["operation"], \
        "tick-health endpoint が追従していない"
    assert health["last_tick_report"]["scheduled_sources"] == ["operation"], \
        "直近 tick の記録が追従していない"

    verdict = th.evaluate_scheduled_sources(body["scheduled_sources"])
    assert verdict["status"] == "missing"
    assert verdict["missing"] == ["deadline"]


def test_tick_health_exposes_the_driven_sources(harness):
    client = TestClient(app_module.app)
    client.post(TICK_PATH, json={}, headers=HEADERS_OK)
    health = client.get(HEALTH_PATH).json()
    assert health["scheduled_sources"] == ["operation", "deadline"]
    assert health["last_tick_report"]["scheduled_by_source"]["deadline"]["fired"] == 1


def test_watchdog_alerts_on_missing_source_and_names_it():
    sources = th.evaluate_scheduled_sources(["operation"])
    health = {"status": "ok", "seconds_since": 5.0, "last_tick_at": "x"}
    assert th.should_alert(health, True, sources) is True
    msg = th.format_alert_message(True, health, "https://example.test", sources)
    assert "deadline" in msg
    assert "ティックは動いて" in msg


def test_watchdog_is_silent_against_a_server_that_predates_the_report():
    sources = th.evaluate_scheduled_sources(None)
    health = {"status": "ok", "seconds_since": 5.0, "last_tick_at": "x"}
    assert sources["status"] == "unknown"
    assert th.should_alert(health, True, sources) is False


def test_missing_source_dedup_key_distinguishes_which_source_went():
    one = th.alert_dedup_key(True, {"status": "ok"},
                             th.evaluate_scheduled_sources(["operation"]))
    both = th.alert_dedup_key(True, {"status": "ok"},
                              th.evaluate_scheduled_sources([]))
    assert one != both


def test_a_source_that_errors_every_attempt_is_not_reported_ok(harness, monkeypatch):
    def _always_raises(*_a, **_kw):
        raise RuntimeError("deadline source is broken")

    monkeypatch.setattr(
        app_module, "SCHEDULED_SOURCES",
        (("operation", app_module._fire_source_operations),
         ("deadline", _always_raises)))

    client = TestClient(app_module.app)
    client.post(TICK_PATH, json={}, headers=HEADERS_OK)
    health = client.get(HEALTH_PATH).json()

    assert "deadline" in health["scheduled_sources"]
    by_source = health["last_tick_report"]["scheduled_by_source"]
    assert by_source["deadline"]["error"] > 0, by_source
    assert by_source["deadline"]["fired"] == 0, by_source

    assert th.evaluate_scheduled_sources(
        health["scheduled_sources"])["status"] == "ok"

    verdict = th.evaluate_scheduled_sources(
        health["scheduled_sources"], fire_summary=by_source)
    assert verdict["status"] == "failing"
    assert verdict["failing"] == ["deadline"]
    tick_ok = {"status": "ok", "seconds_since": 5.0, "last_tick_at": "x"}
    assert th.should_alert(tick_ok, True, verdict) is True
    msg = th.format_alert_message(True, tick_ok, "https://example.test", verdict)
    assert "deadline" in msg
    assert "ティックは動いて" in msg
    assert "全試行失敗" in msg


def test_monitor_passes_the_breakdown_through_to_the_verdict(harness, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "_tick_monitor_e7066",
        pathlib.Path(__file__).resolve().parents[1] / "scripts"
        / "tick-health-monitor.py")
    mon = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mon)

    import datetime
    sent = []
    payload = {
        "last_tick_at": datetime.datetime.now(
            datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "uptime_seconds": 10_000,
        "scheduled_sources": ["operation", "deadline"],
        "last_tick_report": {
            "scheduled_by_source": {
                "operation": {"fired": 2, "skipped": 0, "error": 0, "total": 2},
                "deadline": {"fired": 0, "skipped": 0, "error": 3, "total": 3},
            },
        },
    }
    verdict = mon.decide_and_alert(
        reachable=True, payload=payload,
        now=datetime.datetime.now(datetime.timezone.utc),
        prod_url="https://example.test", live_sessions=[],
        owner_user_id="u-owner", last_alerted_key="",
        send=lambda _r, t: sent.append(t) or True)

    assert verdict["sources"]["status"] == "failing", verdict["sources"]
    assert verdict["alerted"] is True, verdict
    assert sent and "deadline" in sent[0]


def test_partial_failure_does_not_cry_wolf(harness):
    by_source = {
        "operation": {"fired": 3, "skipped": 0, "error": 1, "total": 4},
        "deadline": {"fired": 1, "skipped": 0, "error": 0, "total": 1},
    }
    verdict = th.evaluate_scheduled_sources(
        ["operation", "deadline"], fire_summary=by_source)
    assert verdict["status"] == "ok", verdict
    assert th.should_alert({"status": "ok", "seconds_since": 5.0,
                            "last_tick_at": "x"}, True, verdict) is False


def test_nothing_due_is_not_a_failure(harness):
    by_source = {
        "operation": {"fired": 0, "skipped": 0, "error": 0, "total": 0},
        "deadline": {"fired": 0, "skipped": 2, "error": 0, "total": 2},
    }
    assert th.evaluate_scheduled_sources(
        ["operation", "deadline"], fire_summary=by_source)["status"] == "ok"


def test_a_server_that_omits_the_breakdown_stays_silent(harness):
    for absent in (None, {}, "not-a-dict", {"deadline": "not-a-dict"}):
        verdict = th.evaluate_scheduled_sources(
            ["operation", "deadline"], fire_summary=absent)
        assert verdict["status"] == "ok", (absent, verdict)
        assert verdict["failing"] == []


def test_missing_outranks_failing(harness):
    by_source = {"operation": {"fired": 0, "skipped": 0, "error": 5, "total": 5}}
    verdict = th.evaluate_scheduled_sources(["operation"], fire_summary=by_source)
    assert verdict["status"] == "missing"
    assert verdict["missing"] == ["deadline"]
    msg = th.format_alert_message(
        True, {"status": "ok", "seconds_since": 5.0, "last_tick_at": "x"},
        "https://example.test", verdict)
    assert "欠けています" in msg


def test_failing_dedup_key_is_distinct_from_missing_and_per_source(harness):
    ok = {"status": "ok"}
    miss = th.alert_dedup_key(True, ok, th.evaluate_scheduled_sources(["operation"]))
    one = th.alert_dedup_key(True, ok, th.evaluate_scheduled_sources(
        ["operation", "deadline"],
        fire_summary={"deadline": {"fired": 0, "error": 1, "total": 1}}))
    two = th.alert_dedup_key(True, ok, th.evaluate_scheduled_sources(
        ["operation", "deadline"],
        fire_summary={"deadline": {"fired": 0, "error": 1, "total": 1},
                      "operation": {"fired": 0, "error": 1, "total": 1}}))
    assert len({miss, one, two}) == 3, (miss, one, two)
