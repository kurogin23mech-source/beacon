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
                 {"id": "e-2", "type": "commit", "description": "did T1",
                  "status": "done"},
                 {"id": "e-3", "type": "task", "description": "T2",
                  "status": "todo"},
                 {"id": "e-4", "type": "note", "description": "n"},
             ]},
        ],
    }


def _sales():
    return {
        "name": "s", "profession": "sales", "milestones": [],
        "opportunities": [
            {"id": "opp-1", "label": "O", "status": "open", "phase": "lead",
             "occupation": {"session_id": "sv-sales"},
             "activities": [
                 {"id": "act-1", "description": "call", "status": "todo"},
                 {"id": "act-2", "description": "demo", "status": "todo"},
             ],
             "communications": [
                 {"id": "comm-1", "description": "sent deck"},
             ]},
        ],
    }


def test_dev_yields_tasks_only_not_commits():
    items = list(occ.iter_work_items(_dev()))
    ids = [wi["id"] for wi, _t, _a in items]
    assert ids == ["e-1", "e-3"]
    assert "e-2" not in ids
    assert "e-4" not in ids
    for _wi, _t, arm in items:
        assert arm == "entries"


def test_dev_yields_parent_target():
    (_wi, target, _arm) = next(iter(occ.iter_work_items(_dev())))
    assert target["id"] == "ms-1"
    assert target["occupation"]["session_id"] == "sv-dev"


def test_sales_yields_whole_activities_arm():
    items = list(occ.iter_work_items(_sales()))
    ids = [wi["id"] for wi, _t, _a in items]
    assert ids == ["act-1", "act-2"]
    for _wi, target, arm in items:
        assert arm == "activities"
        assert target["id"] == "opp-1"


def test_sales_excludes_communications_arm():
    ids = [wi["id"] for wi, _t, _a in occ.iter_work_items(_sales())]
    assert "comm-1" not in ids


def test_mixed_project_walks_both_occupations():
    data = _dev()
    data["opportunities"] = _sales()["opportunities"]
    ids = {wi["id"] for wi, _t, _a in occ.iter_work_items(data)}
    assert ids == {"e-1", "e-3", "act-1", "act-2"}


def test_empty_and_missing_arms_yield_nothing():
    empty = {"name": "d", "profession": "dev",
             "milestones": [{"id": "ms-1", "title": "M", "status": "todo"}]}
    assert list(occ.iter_work_items(empty)) == []
    assert list(occ.iter_work_items({"name": "x", "profession": "dev"})) == []


def test_deadline_candidates_dev_target_then_workitems():
    cands = list(occ.iter_deadline_candidates(_dev()))
    kinds = [(c["kind"], c["label"]) for c in cands]
    assert kinds == [("milestone", "M"), ("task", "T1"), ("task", "T2")]
    ms_cand = cands[0]
    assert ms_cand["target_id"] == "ms-1"
    assert ms_cand["target_status"] == "in_progress"
    task_cand = cands[1]
    assert task_cand["target_status"] == "in_progress"
    assert task_cand["recipient"] == "sv-dev"
    assert task_cand["context"] == "ms-1 / e-1"


def test_deadline_candidates_sales_activity():
    cands = list(occ.iter_deadline_candidates(_sales()))
    act = [c for c in cands if c["kind"] == "activity"]
    assert [c["label"] for c in act] == ["call", "demo"]
    assert act[0]["target_id"] == "opp-1"
    assert act[0]["recipient"] == "sv-sales"


def test_deadline_candidates_carry_parent_terminal_status():
    data = _dev()
    data["milestones"][0]["status"] = "done"
    for c in occ.iter_deadline_candidates(data):
        assert c["target_status"] == "done"
