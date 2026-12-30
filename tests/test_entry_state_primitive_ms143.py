from __future__ import annotations

import sys
from pathlib import Path

import pytest

LIB = Path(__file__).parent.parent / "lib"
sys.path.insert(0, str(LIB))

import occupation
import work_base
import work_model

FIXED_TS = "2026-08-09T00:00:00Z"
ACTOR = "test-actor"


@pytest.fixture(autouse=True)
def _freeze(monkeypatch):
    monkeypatch.setattr(work_base, "now_iso", lambda: FIXED_TS)
    monkeypatch.setattr(work_base, "current_actor", lambda: ACTOR)


def _dev():
    return {"profession": "dev", "milestones": [
        {"id": "ms-1", "label": "M", "status": "in_progress", "entries": [
            {"id": "e-1", "type": "task", "description": "top", "status": "todo"},
            {"id": "e-2", "type": "task", "description": "parent", "status": "todo",
             "entries": [
                 {"id": "e-3", "type": "task", "description": "child", "status": "todo"},
             ]},
        ]},
    ]}


def _sales():
    return {"profession": "sales", "opportunities": [
        {"id": "opp-1", "label": "O", "phase": "lead", "activities": [
            {"id": "act-1", "description": "訪問", "status": "todo"},
        ]},
    ]}


def test_find_dev_top_level_task():
    data = _dev()
    hit = occupation.find_target_entry(data, "e-1")
    assert hit is not None
    target, arm_list, entry, idx = hit
    assert target["id"] == "ms-1"
    assert entry["id"] == "e-1"
    assert arm_list is data["milestones"][0]["entries"]
    assert idx == 0


def test_find_dev_nested_subtask():
    data = _dev()
    hit = occupation.find_target_entry(data, "e-3")
    assert hit is not None
    target, arm_list, entry, idx = hit
    assert target["id"] == "ms-1"
    assert entry["description"] == "child"
    assert arm_list is data["milestones"][0]["entries"][1]["entries"]
    assert idx == 0


def test_find_sales_activity():
    data = _sales()
    hit = occupation.find_target_entry(data, "act-1")
    assert hit is not None
    target, arm_list, entry, idx = hit
    assert target["id"] == "opp-1"
    assert entry["id"] == "act-1"
    assert arm_list is data["opportunities"][0]["activities"]


def test_find_missing_returns_none():
    assert occupation.find_target_entry(_dev(), "e-999") is None


def test_set_done_stamps_completion_attribution_dev():
    data = _dev()
    target, entry = occupation.set_entry_state(
        data, "e-1", "done", at=FIXED_TS, actor=ACTOR, reason="finished")
    assert target["id"] == "ms-1"
    assert entry["status"] == work_model.DONE_STATUS
    assert entry["done_at"] == FIXED_TS
    assert entry["meta"]["done_by"] == ACTOR
    assert entry["meta"]["done_reason"] == "finished"


def test_set_done_sales_activity_same_stamp():
    data = _sales()
    _target, act = occupation.set_entry_state(
        data, "act-1", "done", at=FIXED_TS, actor=ACTOR, reason="t")
    assert act["status"] == work_model.DONE_STATUS
    assert act["done_at"] == FIXED_TS
    assert act["meta"]["done_by"] == ACTOR


def test_set_todo_is_plain_status_set():
    data = _dev()
    occupation.set_entry_state(data, "e-1", "done", actor=ACTOR, reason="t")
    _t, entry = occupation.set_entry_state(data, "e-1", "todo")
    assert entry["status"] == work_model.TODO_STATUS


def test_set_nested_subtask_done():
    data = _dev()
    _t, entry = occupation.set_entry_state(data, "e-3", "done", actor=ACTOR, reason="t")
    assert entry["status"] == work_model.DONE_STATUS
    assert data["milestones"][0]["entries"][1]["entries"][0]["status"] == "done"


def test_set_cancelled_rejected():
    with pytest.raises(ValueError):
        occupation.set_entry_state(_dev(), "e-1", "cancelled", actor=ACTOR)


def test_set_missing_raises():
    with pytest.raises(ValueError):
        occupation.set_entry_state(_dev(), "e-999", "done")
