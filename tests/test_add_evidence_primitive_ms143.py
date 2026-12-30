from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).parent.parent / "lib"
sys.path.insert(0, str(LIB))

import occupation
import sales_entities

FIXED = "2026-08-10T00:00:00Z"


def _sales():
    return {
        "id": "p", "profession": "sales",
        "opportunities": [
            {"id": "opp-1", "phase": "商談中",
             "activities": [{"id": "act-1", "description": "call"}],
             "communications": []},
        ],
        "accounts": [
            {"id": "acc-1", "phase": "接触",
             "nurturings": [{"id": "nrt-1", "description": "touch"}],
             "communications": []},
        ],
    }


def _add(data, parent_id, **kw):
    kw.setdefault("summary", "s")
    kw.setdefault("direction", "outbound")
    kw.setdefault("channel", "email")
    kw.setdefault("created_at", FIXED)
    return occupation.add_evidence(data, parent_id, **kw)["id"]


def test_opp_grain_records_at_target_level():
    data = _sales()
    cid = _add(data, "opp-1", source={"ref": "m1"})
    assert cid == "comm-1"
    opp = data["opportunities"][0]
    assert opp["activities"][0].get("communications", []) == []
    assert opp["communications"] == [{
        "id": "comm-1", "direction": "outbound", "channel": "email",
        "summary": "s", "source": {"ref": "m1"}, "linked_id": "",
        "occurred_at": "", "created_at": FIXED, "created_in_phase": "商談中",
    }]


def test_activity_grain_nests_under_work_item():
    data = _sales()
    cid = _add(data, "act-1")
    opp = data["opportunities"][0]
    assert opp["communications"] == []
    assert opp["activities"][0]["communications"] == [{
        "id": cid, "direction": "outbound", "channel": "email",
        "summary": "s", "source": {}, "linked_id": "act-1",
        "occurred_at": "", "created_at": FIXED, "created_in_phase": "商談中",
    }]


def test_account_grain_records_at_target_level():
    data = _sales()
    _add(data, "acc-1", direction="inbound")
    acc = data["accounts"][0]
    assert acc["nurturings"][0].get("communications", []) == []
    rec = acc["communications"][0]
    assert rec["linked_id"] == "" and rec["created_in_phase"] == "接触"
    assert rec["direction"] == "inbound"


def test_nurturing_grain_nests_under_work_item():
    data = _sales()
    _add(data, "nrt-1")
    acc = data["accounts"][0]
    assert acc["communications"] == []
    rec = acc["nurturings"][0]["communications"][0]
    assert rec["linked_id"] == "nrt-1" and rec["created_in_phase"] == "接触"


def test_body_written_only_when_present():
    data = _sales()
    _add(data, "opp-1", body="  full text  ")
    assert data["opportunities"][0]["communications"][0]["body"] == "full text"
    _add(data, "opp-1", body="   ")
    assert "body" not in data["opportunities"][0]["communications"][1]


def test_created_in_phase_explicit_overrides_container_default():
    data = _sales()
    _add(data, "opp-1", created_in_phase="提案")
    assert data["opportunities"][0]["communications"][0]["created_in_phase"] == "提案"


def test_comm_ids_are_global_by_prefix_across_containers():
    data = _sales()
    assert _add(data, "opp-1") == "comm-1"
    assert _add(data, "acc-1") == "comm-2"
    assert _add(data, "act-1") == "comm-3"


def test_unresolvable_parent_raises_first():
    data = _sales()
    with pytest.raises(ValueError, match="Communication target not found"):
        occupation.add_evidence(data, "opp-404", summary="", direction="bad")


def test_empty_summary_raises_before_direction():
    data = _sales()
    with pytest.raises(ValueError, match="summary is required"):
        occupation.add_evidence(data, "opp-1", summary="   ", direction="bad")


def test_invalid_direction_raises():
    data = _sales()
    with pytest.raises(ValueError, match="direction must be one of"):
        occupation.add_evidence(data, "opp-1", summary="s", direction="sideways")


def test_communication_add_shim_matches_add_evidence():
    for parent in ("opp-1", "acc-1", "act-1", "nrt-1"):
        via_prim = _sales()
        occupation.add_evidence(via_prim, parent, summary="s",
                                direction="outbound", channel="email",
                                source={"ref": "x"}, created_at=FIXED)
        via_shim = _sales()
        sales_entities.communication_add(via_shim, parent, "s",
                                         direction="outbound", channel="email",
                                         source={"ref": "x"}, created_at=FIXED)
        assert via_prim == via_shim, parent
