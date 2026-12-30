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
FIXED_ACTOR = "test-actor"


@pytest.fixture(autouse=True)
def _freeze(monkeypatch):
    monkeypatch.setattr(work_base, "now_iso", lambda: FIXED_TS)
    monkeypatch.setattr(work_base, "current_actor", lambda: FIXED_ACTOR)


def _dev():
    return {"id": "p", "name": "d", "profession": "dev", "milestones": []}


def _sales():
    return {"id": "p", "name": "s", "profession": "sales", "opportunities": []}


def test_create_milestone_via_generic_primitive():
    data = _dev()
    rec = occupation.create_target(
        data, "milestone", label="抽象MS", target_date="2026-09-01", commits=[])

    assert rec["id"] == "ms-1"
    assert data["milestones"] == [rec]
    assert rec["label"] == "抽象MS"
    assert rec["status"] == work_model.TODO_STATUS
    assert rec["created_at"] == FIXED_TS
    assert rec["created_by"] == FIXED_ACTOR
    assert rec["target_date"] == "2026-09-01"
    assert rec["commits"] == []


def test_create_opportunity_via_same_primitive():
    data = _sales()
    rec = occupation.create_target(
        data, "opportunity", label="A社商談", phase="lead", account_id=None)

    assert rec["id"] == "opp-1"
    assert data["opportunities"] == [rec]
    assert rec["label"] == "A社商談"
    assert rec["phase"] == "lead"


def test_id_spaces_are_independent_and_deterministic():
    data = {"id": "p", "profession": "dev",
            "milestones": [], "opportunities": []}
    m1 = occupation.create_target(data, "milestone", label="m1")
    o1 = occupation.create_target(data, "opportunity", label="o1")
    m2 = occupation.create_target(data, "milestone", label="m2")
    o2 = occupation.create_target(data, "opportunity", label="o2")

    assert [m1["id"], m2["id"]] == ["ms-1", "ms-2"]
    assert [o1["id"], o2["id"]] == ["opp-1", "opp-2"]


def test_next_target_id_is_max_plus_one_not_count():
    data = {"id": "p", "profession": "dev",
            "milestones": [{"id": "ms-1"}, {"id": "ms-5"}]}
    assert occupation.next_target_id(data, "milestone") == "ms-6"


def test_unknown_kind_raises():
    with pytest.raises(ValueError):
        occupation.next_target_id(_dev(), "nonesuch")
    with pytest.raises(ValueError):
        occupation.create_target(_dev(), "nonesuch", label="x")


def test_unknown_kind_error_names_valid_kinds():
    try:
        occupation.create_target(_dev(), "nonesuch", label="x")
        assert False, "should have raised"
    except ValueError as e:
        assert "milestone" in str(e)


def test_create_target_rejects_id_collision(monkeypatch):
    data = {"id": "p", "profession": "dev", "milestones": [{"id": "ms-1"}]}
    monkeypatch.setattr(occupation, "next_target_id", lambda d, k: "ms-1")
    with pytest.raises(ValueError, match="collision"):
        occupation.create_target(data, "milestone", label="dup")
    assert [m["id"] for m in data["milestones"]] == ["ms-1"]
