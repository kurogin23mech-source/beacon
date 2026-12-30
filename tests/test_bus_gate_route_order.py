from __future__ import annotations

import os
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))
sys.path.insert(0, os.path.join(REPO, "server"))

import app as app_module
sys.modules["firestore_client"] = app_module.db
import firestore_client

from fastapi.testclient import TestClient

app_module._auth_enabled = False
_client = TestClient(app_module.app)

_SENTINEL = [{"__audit_sentinel__": True}]


@pytest.fixture(autouse=True)
def _stub_guards_and_db():
    saved = {
        "_require_project_role": app_module._require_project_role,
        "_load": app_module._load,
        "list_bus_audit": getattr(firestore_client, "list_bus_audit", None),
        "find_bus_event": getattr(firestore_client, "find_bus_event", None),
    }
    app_module._require_project_role = lambda *a, **k: None
    app_module._load = lambda *a, **k: {}
    firestore_client.list_bus_audit = lambda *a, **k: _SENTINEL
    firestore_client.find_bus_event = lambda *a, **k: None
    yield
    app_module._require_project_role = saved["_require_project_role"]
    app_module._load = saved["_load"]
    for name in ("list_bus_audit", "find_bus_event"):
        if saved[name] is None:
            if hasattr(firestore_client, name):
                delattr(firestore_client, name)
        else:
            setattr(firestore_client, name, saved[name])


def test_bus_audit_not_shadowed_by_event_id_wildcard():
    resp = _client.get("/api/projects/p1/bus/audit")
    assert resp.status_code == 200 and resp.json() == _SENTINEL, (
        "GET /bus/audit did not reach list_bus_audit (got %s %r) — the gate "
        "router is likely mounted AFTER the delivery /bus/{event_id} route and "
        "got shadowed (event_id='audit'). Keep the make_bus_gate_router mount "
        "before the /bus/{event_id} definition in app.py."
        % (resp.status_code, resp.text[:120])
    )


def test_bus_unread_not_shadowed_by_event_id_wildcard():
    resp = _client.get("/api/projects/p1/bus/unread")
    assert resp.status_code == 422 and "recipient_id" in resp.text, (
        "GET /bus/unread did not reach list_unread_bus_events (got %s %r) — the "
        "/bus/{event_id} wildcard is likely registered BEFORE /bus/unread in "
        "make_bus_delivery_router. Keep get_bus_event (/bus/{event_id}) as the "
        "LAST route defined in that factory."
        % (resp.status_code, resp.text[:120])
    )


def test_bus_event_id_still_resolves_for_real_event_ids():
    resp = _client.get("/api/projects/p1/bus/evt-12345")
    assert resp.status_code == 404, (
        "GET /bus/evt-12345 expected 404 from get_bus_event, got %s %r"
        % (resp.status_code, resp.text[:120])
    )
