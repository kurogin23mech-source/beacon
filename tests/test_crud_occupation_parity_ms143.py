from __future__ import annotations

import sys
from pathlib import Path

import pytest

LIB = Path(__file__).parent.parent / "lib"
sys.path.insert(0, str(LIB))

import core
import sales_entities
import work_base
import work_model

FIXED_TS = "2026-08-09T00:00:00Z"
FIXED_ACTOR = "test-actor"

BASE_SKELETON_KEYS = {"id", "label", "status", "created_at"}

DEV_ONLY_SKELETON_KEYS = {"created_by"}

DONE_STAMP_KEYS = {"status", "done_at"}


@pytest.fixture(autouse=True)
def _freeze_time_and_actor(monkeypatch):
    monkeypatch.setattr(core, "_now_iso", lambda: FIXED_TS)
    monkeypatch.setattr(core, "_get_actor", lambda: FIXED_ACTOR)
    monkeypatch.setattr(work_base, "now_iso", lambda: FIXED_TS)
    monkeypatch.setattr(work_base, "current_actor", lambda: FIXED_ACTOR)
    if hasattr(work_model, "now_iso"):
        monkeypatch.setattr(work_model, "now_iso", lambda: FIXED_TS, raising=False)


def _dev_project() -> dict:
    return {"id": "p-dev", "name": "dev", "profession": "dev", "milestones": []}


def _sales_project() -> dict:
    return {"id": "p-sales", "name": "sales", "profession": "sales",
            "opportunities": [], "accounts": []}


def test_create_milestone_record_golden():
    data = _dev_project()
    ms_id = core.milestone_add(
        data, "抽象経路化MS", priority="high")

    assert ms_id == "ms-1"
    assert len(data["milestones"]) == 1
    rec = data["milestones"][0]

    assert rec == {
        "id": "ms-1",
        "label": "抽象経路化MS",
        "status": "todo",
        "created_at": FIXED_TS,
        "created_by": FIXED_ACTOR,
        "title": "抽象経路化MS",
        "target_date": "",
        "commits": [],
        "priority": "high",
    }


def test_create_opportunity_carries_base_skeleton():
    data = _sales_project()
    opp_id = sales_entities.opportunity_add(
        data, "A社商談", phase="lead", created_at=FIXED_TS)

    assert opp_id == "opp-1"
    assert len(data["opportunities"]) == 1
    rec = data["opportunities"][0]
    assert BASE_SKELETON_KEYS <= set(rec), \
        f"opportunity missing base skeleton: {BASE_SKELETON_KEYS - set(rec)}"
    assert rec["id"] == "opp-1"
    assert rec["label"] == "A社商談"


def test_create_cross_profession_base_parity():
    dev = _dev_project()
    core.milestone_add(dev, "M", priority="high")
    sales = _sales_project()
    sales_entities.opportunity_add(sales, "O", phase="lead", created_at=FIXED_TS)

    ms_keys = set(dev["milestones"][0])
    opp_keys = set(sales["opportunities"][0])
    assert BASE_SKELETON_KEYS <= ms_keys
    assert BASE_SKELETON_KEYS <= opp_keys


def test_created_by_is_dev_only_today():
    dev = _dev_project()
    core.milestone_add(dev, "M", priority="high")
    sales = _sales_project()
    sales_entities.opportunity_add(sales, "O", phase="lead", created_at=FIXED_TS)

    assert DEV_ONLY_SKELETON_KEYS <= set(dev["milestones"][0])
    assert not (DEV_ONLY_SKELETON_KEYS & set(sales["opportunities"][0])), \
        "opportunity gained created_by — this is a behavior change; confirm with " \
        "leader whether create_target should stamp it on sales targets."


def test_add_work_item_task_lands_under_milestone():
    data = _dev_project()
    core.milestone_add(data, "M", priority="high")
    eid = core.task_add(data, "ms-1", "抽象化タスク",
                        priority="high")

    entries = data["milestones"][0]["entries"]
    assert [e["id"] for e in entries] == [eid]
    task = entries[0]
    assert task["type"] == "task"
    assert task["description"] == "抽象化タスク"
    assert task["status"] == "todo"


def test_add_work_item_activity_lands_under_opportunity():
    data = _sales_project()
    sales_entities.opportunity_add(data, "O", phase="lead", created_at=FIXED_TS)
    aid = sales_entities.activity_add(data, "opp-1", "初回訪問",
                                      created_at=FIXED_TS)

    acts = data["opportunities"][0]["activities"]
    assert [a["id"] for a in acts if a["id"] == aid] == [aid]
    act = next(a for a in acts if a["id"] == aid)
    assert act["description"] == "初回訪問"
    assert act["status"] == "todo"


def test_set_state_task_done_stamp():
    data = _dev_project()
    core.milestone_add(data, "M", priority="high")
    eid = core.task_add(data, "ms-1", "完了対象",
                        priority="high")
    _ms, entry = core.task_done(data, eid, reason="t")

    assert entry["status"] == work_model.DONE_STATUS
    assert entry.get("done_at")
    assert DONE_STAMP_KEYS <= set(entry)


def test_set_state_activity_done_stamp():
    data = _sales_project()
    sales_entities.opportunity_add(data, "O", phase="lead", created_at=FIXED_TS)
    aid = sales_entities.activity_add(data, "opp-1", "完了対象活動",
                                      created_at=FIXED_TS)
    act = sales_entities.activity_set_status(data, aid, "done", at=FIXED_TS, reason="t")

    assert act["status"] == work_model.DONE_STATUS
    assert act.get("done_at")
    assert DONE_STAMP_KEYS <= set(act)


def test_set_state_done_stamp_parity_across_professions():
    dev = _dev_project()
    core.milestone_add(dev, "M", priority="high")
    e = core.task_add(dev, "ms-1", "t", priority="high")
    _ms, task = core.task_done(dev, e, reason="t")

    sales = _sales_project()
    sales_entities.opportunity_add(sales, "O", phase="lead", created_at=FIXED_TS)
    a = sales_entities.activity_add(sales, "opp-1", "a", created_at=FIXED_TS)
    act = sales_entities.activity_set_status(sales, a, "done", at=FIXED_TS, reason="t")

    assert DONE_STAMP_KEYS <= set(task)
    assert DONE_STAMP_KEYS <= set(act)


def test_find_reaches_dev_task():
    data = _dev_project()
    core.milestone_add(data, "M", priority="high")
    eid = core.task_add(data, "ms-1", "探索対象",
                        priority="high")
    found = core.find_entry(data, eid)
    assert found is not None
    _container, _entries, entry, _idx = found
    assert entry["id"] == eid


def test_find_reaches_sales_activity():
    data = _sales_project()
    sales_entities.opportunity_add(data, "O", phase="lead", created_at=FIXED_TS)
    aid = sales_entities.activity_add(data, "opp-1", "探索対象活動",
                                      created_at=FIXED_TS)
    opp, act = sales_entities.find_activity(data, aid)
    assert act is not None
    assert act["id"] == aid
    assert opp["id"] == "opp-1"
