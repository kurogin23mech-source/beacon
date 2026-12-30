from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import sales_entities as se


def _opp_with_open_gate():
    data = se.build_sales_project("Acme Sales", "close deals")
    opp = se.opportunity_add(data, "Deal", created_at="T0")
    assert se.current_gate(data, opp) is not None
    return data, opp


def test_anchor_links_activity_and_syncs_transition_date():
    data, opp = _opp_with_open_gate()
    act = se.activity_add(data, opp, "send proposal", deadline="2026-09-01")
    gate, changed, synced = se.anchor_opportunity_gate(data, opp, act, at="T1")
    assert changed is True
    assert gate["anchor"] == act
    assert gate["transition_date"] == "2026-09-01"
    assert synced == "2026-09-01"
    assert se.current_gate(data, opp)["anchor"] == act
    assert any(h.get("action") == "anchored" and h.get("anchor") == act
               for h in gate.get("history", []))


def test_anchor_activity_without_deadline_does_not_clobber_transition_date():
    data, opp = _opp_with_open_gate()
    se.set_transition_date(data, opp, "2026-08-15", at="T1")
    act = se.activity_add(data, opp, "call")
    gate, changed, synced = se.anchor_opportunity_gate(data, opp, act, at="T2")
    assert changed is True
    assert gate["anchor"] == act
    assert gate["transition_date"] == "2026-08-15"
    assert synced == ""


def test_anchor_same_work_item_is_idempotent_and_reports_no_change():
    data, opp = _opp_with_open_gate()
    act = se.activity_add(data, opp, "send proposal", deadline="2026-09-01")
    se.anchor_opportunity_gate(data, opp, act, at="T1")
    before = len(se.current_gate(data, opp).get("history", []))
    gate, changed, synced = se.anchor_opportunity_gate(data, opp, act, at="T2")
    assert changed is False
    assert synced == ""
    assert gate["anchor"] == act
    assert len(gate.get("history", [])) == before


def test_anchor_different_work_item_relinks_and_is_audited():
    data, opp = _opp_with_open_gate()
    a1 = se.activity_add(data, opp, "call", deadline="2026-09-01")
    a2 = se.activity_add(data, opp, "email", deadline="2026-09-05")
    se.anchor_opportunity_gate(data, opp, a1, at="T1")
    gate, changed, synced = se.anchor_opportunity_gate(data, opp, a2, at="T2")
    assert changed is True
    assert gate["anchor"] == a2
    assert synced == "2026-09-05"
    anchors = [h.get("anchor") for h in gate.get("history", [])
               if h.get("action") == "anchored"]
    assert anchors[-2:] == [a1, a2]


def test_anchor_raises_when_no_open_gate():
    data, opp = _opp_with_open_gate()
    act = se.activity_add(data, opp, "call", deadline="2026-09-01")
    se.jump_transition(data, opp, "不成立", at="T1")
    assert se.current_gate(data, opp) is None
    with pytest.raises(ValueError, match="no open advance gate"):
        se.anchor_opportunity_gate(data, opp, act, at="T2")


def test_anchor_rejects_unknown_work_item():
    data, opp = _opp_with_open_gate()
    with pytest.raises(ValueError, match="not found"):
        se.anchor_opportunity_gate(data, opp, "act-999", at="T1")


def test_anchor_rejects_foreign_work_item():
    data, opp1 = _opp_with_open_gate()
    opp2 = se.opportunity_add(data, "Other Deal", created_at="T0")
    foreign = se.activity_add(data, opp2, "their call", deadline="2026-09-01")
    with pytest.raises(ValueError, match="belongs to"):
        se.anchor_opportunity_gate(data, opp1, foreign, at="T1")
    assert (se.current_gate(data, opp1).get("anchor") or "") == ""


def test_anchor_rejects_nurturing_with_recovery_hint():
    data, opp = _opp_with_open_gate()
    acc = se.account_add(data, "Globex", created_at="T0")
    nrt = se.nurturing_add(data, acc, "quarterly check-in")
    with pytest.raises(ValueError, match="nurturing"):
        se.anchor_opportunity_gate(data, opp, nrt, at="T1")
    assert (se.current_gate(data, opp).get("anchor") or "") == ""


def test_anchor_rejects_non_work_item_id():
    data, opp = _opp_with_open_gate()
    with pytest.raises(ValueError, match="meeting or activity"):
        se.anchor_opportunity_gate(data, opp, opp, at="T1")
