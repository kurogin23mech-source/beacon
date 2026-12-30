from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ["BEACON_OPERATIONS_BACKEND"] = "mock"
os.environ["BEACON_SCHEDULER_INTERNAL_KEY"] = "test-scheduler-key"

import pytest
from fastapi.testclient import TestClient
import app as app_module

NEW_PATH = "/api/system/tick"
OLD_PATH = "/api/system/trek-scheduler/tick"
HEADERS_OK = {"X-Beacon-Scheduler-Key": "test-scheduler-key"}

REQUIRED_KEYS = {
    "now", "scheduled_fires", "scheduled_sources", "scheduled_by_source",
}


@pytest.fixture(autouse=True)
def _stub_backend():
    db = app_module.db
    stubs = {
        "list_treks": lambda actor_id=None, **kw: [],
        "list_all_projects": lambda *a, **kw: [],
        "get_project": lambda *a, **kw: None,
        "save_project": lambda *a, **kw: None,
        "list_sessions": lambda *a, **kw: [],
        "append_bus_event": lambda *a, **kw: "ev-stub",
    }
    saved = {}
    missing = object()
    for name, fn in stubs.items():
        saved[name] = getattr(db, name, missing)
        setattr(db, name, fn)
    try:
        yield
    finally:
        for name, val in saved.items():
            if val is missing:
                delattr(db, name)
            else:
                setattr(db, name, val)


def _client() -> TestClient:
    return TestClient(app_module.app)


def test_new_trek_neutral_entrypoint_runs_a_tick():
    resp = _client().post(NEW_PATH, json={}, headers=HEADERS_OK)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    missing = REQUIRED_KEYS - set(body)
    assert not missing, (
        "定期発火の応答から " + ", ".join(sorted(missing)) + " が欠けている"
    )
    assert isinstance(body["scheduled_fires"], list), (
        "scheduled_fires は Operation / 締切リマインドの発火報告なので list。"
        "ここが欠けると本番の自律が駆動されたか観測できない。"
    )


def test_old_trek_named_entrypoint_still_works_as_a_forward():
    resp = _client().post(OLD_PATH, json={}, headers=HEADERS_OK)
    assert resp.status_code == 200, resp.text
    assert REQUIRED_KEYS <= set(resp.json())


def test_both_entrypoints_return_the_same_shape():
    client = _client()
    new_body = client.post(NEW_PATH, json={}, headers=HEADERS_OK).json()
    old_body = client.post(OLD_PATH, json={}, headers=HEADERS_OK).json()
    assert set(new_body) == set(old_body)


def test_new_entrypoint_requires_the_internal_key():
    client = _client()
    assert client.post(NEW_PATH, json={}).status_code == 403
    assert client.post(
        NEW_PATH, json={}, headers={"X-Beacon-Scheduler-Key": "wrong"},
    ).status_code == 403


def test_old_entrypoint_still_requires_the_internal_key():
    client = _client()
    assert client.post(OLD_PATH, json={}).status_code == 403
    assert client.post(
        OLD_PATH, json={}, headers={"X-Beacon-Scheduler-Key": "wrong"},
    ).status_code == 403


def test_tick_health_sees_a_tick_from_the_new_entrypoint():
    client = _client()
    client.post(NEW_PATH, json={}, headers=HEADERS_OK)
    health = client.get("/api/system/tick-health")
    assert health.status_code == 200, health.text
    body = health.json()
    assert body.get("status") != "never", (
        "新入口で発火したのに tick-health が never のまま = 記録が切れている。"
        "外部の見張りが「駆動役が死んだ」を検知できなくなる (e-1391 / ms-66)。"
    )
    assert isinstance(body.get("last_tick_report"), dict)
    assert "scheduled_fires" in body["last_tick_report"], (
        "last_tick_report に scheduled_fires が無い = ターゲット非依存の発火が"
        "何件走ったかを外から読めない"
    )
