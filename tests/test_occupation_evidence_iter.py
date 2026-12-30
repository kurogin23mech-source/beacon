from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import occupation as occ


def _dev():
    return {
        "name": "d", "profession": "dev",
        "milestones": [
            {"id": "ms-1", "title": "M", "status": "in_progress",
             "occupation": {"session_id": "sv-dev"},
             "entries": [
                 {"id": "e-1", "type": "task", "description": "T1",
                  "status": "todo"},
                 {"id": "e-2", "type": "commit", "description": "did T1"},
                 {"id": "e-3", "type": "note", "description": "n"},
                 {"id": "e-4", "type": "commit", "description": "did more"},
             ]},
        ],
    }


def _sales():
    return {
        "name": "s", "profession": "sales", "milestones": [],
        "opportunities": [
            {"id": "opp-2", "label": "O", "status": "open", "phase": "lead",
             "activities": [
                 {"id": "act-1", "description": "call", "status": "todo",
                  "communications": [
                      {"id": "comm-2", "summary": "called", "linked_id": "act-1"},
                  ]},
             ],
             "communications": [
                 {"id": "comm-1", "summary": "sent deck", "linked_id": ""},
             ]},
        ],
    }


def test_dev_yields_commits_only_not_tasks():
    items = list(occ.iter_evidence(_dev()))
    ids = [ev["id"] for ev, _t, _a in items]
    assert ids == ["e-2", "e-4"]
    assert "e-1" not in ids
    assert "e-3" not in ids
    for _ev, target, arm in items:
        assert arm == "entries"
        assert target["id"] == "ms-1"


def test_sales_yields_target_and_nested_closure_grains():
    items = list(occ.iter_evidence(_sales()))
    ids = {ev["id"] for ev, _t, _a in items}
    assert ids == {"comm-1", "comm-2"}
    for _ev, target, arm in items:
        assert arm == "communications"
        assert target["id"] == "opp-2"


def test_sales_evidence_exposes_linked_id_closure():
    by_id = {ev["id"]: ev for ev, _t, _a in occ.iter_evidence(_sales())}
    assert by_id["comm-1"]["linked_id"] == ""
    assert by_id["comm-2"]["linked_id"] == "act-1"


def test_mixed_project_walks_both_occupations():
    data = _dev()
    data["opportunities"] = _sales()["opportunities"]
    ids = {ev["id"] for ev, _t, _a in occ.iter_evidence(data)}
    assert ids == {"e-2", "e-4", "comm-1", "comm-2"}


def test_empty_and_missing_arms_yield_nothing():
    empty = {"name": "d", "profession": "dev",
             "milestones": [{"id": "ms-1", "title": "M", "status": "todo"}]}
    assert list(occ.iter_evidence(empty)) == []
    assert list(occ.iter_evidence({"name": "x", "profession": "dev"})) == []


def test_evidence_arm_for_resolves_declared_arm():
    dev, sales = _dev(), _sales()
    assert occ.evidence_arm_for(dev, "milestone") == "entries"
    assert occ.evidence_arm_for(sales, "opportunity") == "communications"
    assert occ.evidence_arm_for(dev, "operation") == ""
    assert occ.evidence_arm_for(sales, "account") == "communications"


def test_add_evidence_routes_through_manifest_arm():
    data = {
        "id": "p", "profession": "sales",
        "opportunities": [{"id": "opp-1", "phase": "商談中",
                           "activities": [], "communications": []}],
        "accounts": [],
    }
    rec = occ.add_evidence(data, "opp-1", summary="s", direction="outbound",
                           channel="email", created_at="2026-08-11T00:00:00Z")
    assert data["opportunities"][0]["communications"] == [rec]
    assert rec["linked_id"] == ""
    assert [ev["id"] for ev, _t, _a in occ.iter_evidence(data)] == [rec["id"]]
