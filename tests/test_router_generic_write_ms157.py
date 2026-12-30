from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import pytest
from fastapi import HTTPException

import routers_projects as rp


_CONTRACT = {
    "kind": "contract", "label": "契約", "profession": "backoffice",
    "type": "single-shot", "id_prefix": "ctr-", "collection": "contracts",
    "decomposition": {"id_field": "id", "arms": ["clauses"]},
    "phases": [{"key": "drafting", "label": "起草"}],
}


def _stub(*_a, **_k):
    return None


def _build(holder, resolve_author=None):
    def _apply(project_id, op, *, op_name="", actor="", reason="",
               project_file=None):
        new_data, result = op(holder["data"])
        holder["data"] = new_data
        return result

    router = rp.make_router(
        _stub,
        _load=_stub, _load_meta_only=_stub,
        _require_project_role=_stub, _require_write=_stub, _require_owner=_stub,
        _apply_op_and_broadcast=_apply,
        _resolve_author=(resolve_author or (lambda u: {})), _save=_stub,
        _broadcast_project_after_write=_stub,
        _broadcast_document_change=_stub,
        require_envelope_for_action=lambda *_a, **_k: _stub,
        is_auth_enabled=lambda: True,
    )
    eps = {}
    for r in router.routes:
        path = getattr(r, "path", "")
        methods = getattr(r, "methods", set())
        if path == "/api/projects/{project_id}/targets" and "POST" in methods:
            eps["create"] = r.endpoint
        if (path == "/api/projects/{project_id}/targets/{target_id}/work-items"
                and "POST" in methods):
            eps["work_item"] = r.endpoint
    return eps


def _backoffice():
    return {"project_id": "p", "name": "bo", "profession": "backoffice",
            "milestones": [], "target_classes": [_CONTRACT]}


def _dev():
    return {"project_id": "p", "name": "d", "profession": "dev",
            "milestones": [{"id": "ms-1", "title": "M", "status": "in_progress",
                            "entries": []}]}


def _sales():
    return {"project_id": "p", "name": "s", "profession": "sales",
            "opportunities": [{"id": "opp-1", "label": "O", "phase": "lead",
                               "activities": []}]}


def test_generic_create_descriptor_target_zero_wiring():
    holder = {"data": _backoffice()}
    eps = _build(holder)
    result = eps["create"]("p", rp.TargetCreate(kind="contract", label="A社 NDA"),
                           {"sub": "u1"})
    assert result["kind"] == "contract"
    contracts = holder["data"]["contracts"]
    assert len(contracts) == 1 and contracts[0]["id"] == result["id"]


def test_generic_create_rejects_builtin_kind():
    holder = {"data": _dev()}
    eps = _build(holder)
    with pytest.raises(HTTPException) as ei:
        eps["create"]("p", rp.TargetCreate(kind="milestone", label="M"),
                      {"sub": "u1"})
    assert ei.value.status_code == 400


def test_generic_work_item_dev_routes_through_frontend_with_priority():
    holder = {"data": _dev()}
    eps = _build(holder)
    result = eps["work_item"]("p", "ms-1",
                              rp.WorkItemCreate(description="task X",
                                                extra={"priority": "high"}),
                              {"sub": "u1"})
    entries = holder["data"]["milestones"][0]["entries"]
    assert len(entries) == 1
    e = entries[0]
    assert e["id"] == result["id"]
    assert e["description"] == "task X"
    assert e["type"] == "task"
    assert e["meta"]["priority"] == "high"
    assert e["created_at"]


def test_generic_work_item_dev_missing_priority_is_400():
    holder = {"data": _dev()}
    eps = _build(holder)
    with pytest.raises(HTTPException) as ei:
        eps["work_item"]("p", "ms-1", rp.WorkItemCreate(description="x"),
                         {"sub": "u1"})
    assert ei.value.status_code == 400
    assert holder["data"]["milestones"][0]["entries"] == []


def test_generic_work_item_sales_routes_through_activity_frontend():
    holder = {"data": _sales()}
    eps = _build(holder)
    result = eps["work_item"]("p", "opp-1",
                              rp.WorkItemCreate(
                                  description="visit",
                                  extra={"who_has_the_ball": "counterpart"}),
                              {"sub": "u1"})
    acts = holder["data"]["opportunities"][0]["activities"]
    assert len(acts) == 1
    a = acts[0]
    assert a["id"] == result["id"]
    assert a["who_has_the_ball"] == "counterpart"
    assert a["created_in_phase"] == "lead"


def test_generic_work_item_dev_nondefault_status_is_400():
    holder = {"data": _dev()}
    eps = _build(holder)
    with pytest.raises(HTTPException) as ei:
        eps["work_item"]("p", "ms-1",
                         rp.WorkItemCreate(description="x", status="done",
                                           extra={"priority": "high"}),
                         {"sub": "u1"})
    assert ei.value.status_code == 400
    assert holder["data"]["milestones"][0]["entries"] == []


def test_generic_work_item_sales_invalid_ball_is_400():
    holder = {"data": _sales()}
    eps = _build(holder)
    with pytest.raises(HTTPException) as ei:
        eps["work_item"]("p", "opp-1",
                         rp.WorkItemCreate(description="x",
                                           extra={"who_has_the_ball": "bogus"}),
                         {"sub": "u1"})
    assert ei.value.status_code == 400


def _author_resolver(u):
    return {"user_id": u.get("sub", ""), "email": u.get("email", ""),
            "display_name": "Eve"}


def test_generic_work_item_dev_stamps_author():
    holder = {"data": _dev()}
    eps = _build(holder, resolve_author=_author_resolver)
    eps["work_item"]("p", "ms-1",
                     rp.WorkItemCreate(description="t", extra={"priority": "high"}),
                     {"sub": "u1", "email": "eve@x"})
    e = holder["data"]["milestones"][0]["entries"][0]
    assert e["meta"]["author"]["user_id"] == "u1"
    assert e["meta"]["author"]["email"] == "eve@x"


def test_generic_work_item_sales_stamps_author():
    holder = {"data": _sales()}
    eps = _build(holder, resolve_author=_author_resolver)
    eps["work_item"]("p", "opp-1",
                     rp.WorkItemCreate(description="visit",
                                       extra={"who_has_the_ball": "counterpart"}),
                     {"sub": "u2", "email": "sam@x"})
    a = holder["data"]["opportunities"][0]["activities"][0]
    assert a["meta"]["author"]["user_id"] == "u2"
    assert a["meta"]["author"]["email"] == "sam@x"


def test_generic_work_item_add_unknown_target_400():
    holder = {"data": _dev()}
    eps = _build(holder)
    with pytest.raises(HTTPException) as ei:
        eps["work_item"]("p", "ms-nope",
                         rp.WorkItemCreate(description="x"), {"sub": "u1"})
    assert ei.value.status_code == 400


def test_generic_work_item_reserved_extra_key_is_400_not_500():
    holder = {"data": _dev()}
    eps = _build(holder)
    with pytest.raises(HTTPException) as ei:
        eps["work_item"]("p", "ms-1",
                         rp.WorkItemCreate(description="x",
                                           extra={"status": "done"}),
                         {"sub": "u1"})
    assert ei.value.status_code == 400
    assert holder["data"]["milestones"][0]["entries"] == []
