from __future__ import annotations

import sys
from pathlib import Path

import pytest

LIB = Path(__file__).parent.parent / "lib"
sys.path.insert(0, str(LIB))

import occupation
import core
import sales_entities
import work_base
import work_model

FIXED_TS = "2026-08-09T00:00:00Z"


@pytest.fixture(autouse=True)
def _freeze(monkeypatch):
    monkeypatch.setattr(work_base, "now_iso", lambda: FIXED_TS)
    monkeypatch.setattr(work_base, "current_actor", lambda: "test-actor")


def _dev_rich():
    return {"id": "p", "profession": "dev",
            "milestones": [
                {"id": "ms-1", "label": "M", "status": "in_progress", "entries": [
                    {"id": "e-1", "type": "task", "description": "a", "status": "todo"},
                    {"id": "e-2", "type": "task", "description": "b", "status": "todo",
                     "entries": [
                         {"id": "e-3", "type": "task", "description": "c", "status": "todo"},
                     ]},
                ]},
            ],
            "operations": [
                {"id": "op-1", "entries": [
                    {"id": "e-4", "type": "save", "description": "run"},
                    {"id": "e-5", "type": "save", "description": "run2"},
                ]},
            ]}


def _sales_rich():
    return {"id": "p", "profession": "sales",
            "opportunities": [
                {"id": "opp-1", "label": "O", "phase": "lead", "activities": [
                    {"id": "act-1", "description": "x", "status": "todo"},
                    {"id": "act-2", "description": "y", "status": "done"},
                ]},
            ]}


def test_add_task_lands_under_milestone_with_type():
    data = _dev_rich()
    item = occupation.add_work_item(data, "ms-1", description="new task")
    assert item["type"] == "task"
    assert item["status"] == work_model.TODO_STATUS
    assert item["description"] == "new task"
    assert data["milestones"][0]["entries"][-1] is item


def test_add_activity_lands_under_opportunity_no_type():
    data = _sales_rich()
    item = occupation.add_work_item(data, "opp-1", description="visit")
    assert "type" not in item
    assert item["status"] == work_model.TODO_STATUS
    assert data["opportunities"][0]["activities"][-1] is item


def test_extra_fields_ride_through():
    data = _sales_rich()
    item = occupation.add_work_item(
        data, "opp-1", description="call", deadline="2026-09-01",
        who_has_the_ball="them")
    assert item["deadline"] == "2026-09-01"
    assert item["who_has_the_ball"] == "them"


def test_created_at_stamped_by_skeleton_when_absent():
    item = occupation.add_work_item(_dev_rich(), "ms-1", description="new task")
    assert item["created_at"] == FIXED_TS


def test_created_at_preserves_caller_value_byte_for_byte():
    item = occupation.add_work_item(
        _dev_rich(), "ms-1", description="t", created_at="2020-01-01T00:00:00Z")
    assert item["created_at"] == "2020-01-01T00:00:00Z"


def test_sales_explicit_empty_created_at_not_overridden():
    item = occupation.add_work_item(_sales_rich(), "opp-1", description="v",
                                    created_at="")
    assert item["created_at"] == ""


def test_dev_frontend_passes_real_created_at():
    data = _dev_rich()
    eid = core.task_add(data, "ms-1", "new task", priority="high")
    entry = next(e for m in data["milestones"]
                 for e in m.get("entries", []) if e["id"] == eid)
    assert entry["created_at"] == FIXED_TS


def test_sales_frontend_passes_created_at_key_but_value_is_empty():
    data = _sales_rich()
    aid = sales_entities.activity_add(data, "opp-1", "visit")
    act = next(a for o in data["opportunities"]
               for a in o.get("activities", []) if a["id"] == aid)
    assert "created_at" in act
    assert act["created_at"] == ""


def test_find_work_item_found_and_missing_paths():
    data = _dev_rich()
    item = occupation.add_work_item(data, "ms-1", description="t")
    assert occupation._find_work_item(data, "ms-1", item["id"]) is item
    assert occupation._find_work_item(data, "ms-1", "e-nope") is None
    assert occupation._find_work_item(data, "ms-404", item["id"]) is None


def test_work_item_frontends_registry_keys_are_reachable_kinds():
    valid = {work_model.target_kind(pfx + "1")
             for pfx in work_model.known_target_prefixes()}
    for kind in occupation._WORK_ITEM_FRONTENDS:
        assert kind in valid, f"{kind!r} is not a reachable target kind"


def test_missing_target_raises():
    with pytest.raises(ValueError, match="not found"):
        occupation.add_work_item(_dev_rich(), "ms-99", description="x")


def test_task_id_matches_next_entry_id_across_operations():
    data = _dev_rich()
    expected = core.next_entry_id(data)
    item = occupation.add_work_item(data, "ms-1", description="z")
    assert item["id"] == expected == "e-6"


def test_activity_id_matches_next_activity_id():
    data = _sales_rich()
    expected = sales_entities.next_activity_id(data)
    item = occupation.add_work_item(data, "opp-1", description="z")
    assert item["id"] == expected == "act-3"


def test_no_prefix_crosstalk():
    data = {"id": "p", "profession": "sales",
            "opportunities": [{"id": "opp-1", "label": "O", "phase": "lead",
                               "activities": [{"id": "act-1", "description": "x"}]}],
            "milestones": [{"id": "ms-1", "entries": [{"id": "e-9", "type": "task"}]}]}
    item = occupation.add_work_item(data, "opp-1", description="z")
    assert item["id"] == "act-2"
