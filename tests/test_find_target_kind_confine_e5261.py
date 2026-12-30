from __future__ import annotations

import sys
from pathlib import Path

import pytest

LIB = Path(__file__).parent.parent / "lib"
sys.path.insert(0, str(LIB))

import occupation
import sales_entities as se


def _mixed_project():
    data = se.build_sales_project("S", "obj")
    opp_id = se.opportunity_add(data, "Deal", created_at="T0")
    data.setdefault("milestones", []).append(
        {"id": "ms-1", "title": "M", "status": "in_progress", "entries": []})
    return data, opp_id, "ms-1"


def test_kind_confines_to_its_collection():
    data, opp_id, ms_id = _mixed_project()
    assert occupation.find_target(data, opp_id, kind="opportunity")["id"] == opp_id
    assert occupation.find_target(data, ms_id, kind="milestone")["id"] == ms_id


def test_wrong_kind_returns_none_not_foreign_record():
    data, opp_id, ms_id = _mixed_project()
    assert occupation.find_target(data, opp_id, kind="milestone") is None
    assert occupation.find_target(data, ms_id, kind="opportunity") is None


def test_unknown_id_with_kind_returns_none():
    data, _opp, _ms = _mixed_project()
    assert occupation.find_target(data, "opp-999", kind="opportunity") is None


def test_unknown_kind_returns_none():
    data, opp_id, _ms = _mixed_project()
    assert occupation.find_target(data, opp_id, kind="no-such-class") is None


def test_no_kind_spans_all_unchanged():
    data, opp_id, ms_id = _mixed_project()
    assert occupation.find_target(data, opp_id)["id"] == opp_id
    assert occupation.find_target(data, ms_id)["id"] == ms_id
    assert occupation.find_target(data, "nope-1") is None
