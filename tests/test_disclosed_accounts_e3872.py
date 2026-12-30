from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import app as app_module
import routers_projects as rp

_STATE: dict = {}


def _stub(*_a, **_k):
    return None


def _disclosed_accounts_endpoint():
    router = rp.make_router(
        _stub,
        _load=_stub,
        _load_meta_only=lambda pid, user: _STATE["load_meta"](pid, user),
        _require_project_role=_stub,
        _require_write=_stub,
        _require_owner=_stub,
        _apply_op_and_broadcast=_stub,
        _resolve_author=_stub,
        _save=_stub,
        _broadcast_project_after_write=_stub,
        _broadcast_document_change=_stub,
        require_envelope_for_action=lambda *_a, **_k: _stub,
        is_auth_enabled=lambda: True,
    )
    for r in router.routes:
        if (getattr(r, "path", None)
                == "/api/projects/{project_id}/disclosed-accounts"
                and "GET" in getattr(r, "methods", set())):
            return r.endpoint
    raise LookupError("disclosed-accounts route not found")


def _acc(acc_id, links):
    return {"id": acc_id, "name": acc_id, "project_links": list(links)}


def _setup(monkeypatch, sales_accounts, *, other_org_accounts=None):
    _STATE["load_meta"] = lambda pid, user: {"owner": "u1", "org_id": "org-p-u1"}
    projects = {
        "proj-sales": {"owner": "u1", "org_id": "org-p-u1", "name": "営業",
                       "accounts": sales_accounts},
        "proj-other": {"owner": "u2", "org_id": "org-p-u2", "name": "別org",
                       "accounts": other_org_accounts or []},
        "proj-dev": {"owner": "u1", "org_id": "org-p-u1", "name": "開発",
                     "accounts": []},
    }
    monkeypatch.setattr(app_module.db, "list_projects",
                        lambda uid: [{"project_id": k} for k in projects])
    monkeypatch.setattr(app_module.db, "get_project",
                        lambda pid: projects.get(pid))


def _call():
    return _disclosed_accounts_endpoint()("proj-dev", {"sub": "u1"})


def test_linked_account_is_returned_with_home_annotation(monkeypatch):
    _setup(monkeypatch, [_acc("acc-1", ["proj-dev"]), _acc("acc-2", [])])
    out = _call()
    ids = [a["id"] for a in out["disclosed_accounts"]]
    assert ids == ["acc-1"]
    assert out["disclosed_accounts"][0]["home_project_id"] == "proj-sales"
    assert out["disclosed_accounts"][0]["home_project_name"] == "営業"


def test_unlinked_account_is_failclosed(monkeypatch):
    _setup(monkeypatch, [_acc("acc-1", [])])
    assert _call()["disclosed_accounts"] == []


def test_other_org_account_not_crossed_even_if_linked(monkeypatch):
    _setup(monkeypatch, [], other_org_accounts=[_acc("acc-x", ["proj-dev"])])
    assert _call()["disclosed_accounts"] == []


def test_revocation_immediate_via_current_links(monkeypatch):
    _setup(monkeypatch, [_acc("acc-1", ["proj-sales-internal"])])
    assert _call()["disclosed_accounts"] == []


def test_lens_project_itself_is_skipped(monkeypatch):
    _setup(monkeypatch, [_acc("acc-1", ["proj-dev"])])
    assert [a["id"] for a in _call()["disclosed_accounts"]] == ["acc-1"]
