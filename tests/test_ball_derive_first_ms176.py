from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).parent.parent / "lib"
sys.path.insert(0, str(LIB))

import commands
import sales_entities as se

SELF, THEIRS = se.BALL_SELF, se.BALL_COUNTERPART


def _deal_with_two_activities():
    data = se.build_sales_project("Ball Sales", "close deals")
    se.account_add(data, "顧客A", phase="リード")
    opp_id = se.opportunity_add(data, "商談X", account_id="acc-1")
    a1 = se.activity_add(data, opp_id, "提案書を送る")
    a2 = se.activity_add(data, opp_id, "会食を設定する")
    return data, opp_id, a1, a2


def _act(data, act_id):
    return se.find_activity(data, act_id)[1]


def test_derive_ball_narrows_to_one_work_item_with_the_same_rule():
    data, opp_id, a1, a2 = _deal_with_two_activities()
    opp = se.find_opportunity(data, opp_id)
    se.communication_add(data, a1, "提案書を送付", direction="outbound", channel="email")

    assert se.derive_ball(opp) == THEIRS
    assert se.derive_ball(opp, linked_id=a1) == THEIRS
    assert se.derive_ball(opp, linked_id=a2) is None


def test_effective_ball_prefers_evidence_and_falls_back_to_the_declaration():
    data, opp_id, a1, a2 = _deal_with_two_activities()
    opp = se.find_opportunity(data, opp_id)
    assert se.effective_ball(opp) == SELF
    assert se.effective_ball(opp, _act(data, a1)) == SELF

    se.communication_add(data, a1, "提案書を送付", direction="outbound", channel="email")
    assert se.effective_ball(opp) == THEIRS
    assert se.effective_ball(opp, _act(data, a1)) == THEIRS
    assert se.effective_ball(opp, _act(data, a2)) == SELF

    se.communication_add(data, a1, "返信あり", direction="inbound", channel="email")
    assert se.effective_ball(opp, _act(data, a1)) == SELF


def test_declaration_cannot_override_the_evidence():
    data, opp_id, a1, _a2 = _deal_with_two_activities()
    opp = se.find_opportunity(data, opp_id)
    se.communication_add(data, a1, "提案書を送付", direction="outbound", channel="email")
    se.activity_update(data, a1, who_has_the_ball=SELF)
    assert _act(data, a1)["who_has_the_ball"] == SELF
    assert se.effective_ball(opp, _act(data, a1)) == THEIRS


def test_no_reader_writes_the_ball_back_onto_the_record():
    data, opp_id, a1, _a2 = _deal_with_two_activities()
    se.communication_add(data, a1, "提案書を送付", direction="outbound", channel="email")
    before = json.dumps(data, ensure_ascii=False, sort_keys=True)
    se.project_targets(data)
    se.overdue_activities(data, "2099-01-01")
    se.opportunities_awaiting_judgement(data, "2099-01-01")
    assert json.dumps(data, ensure_ascii=False, sort_keys=True) == before


def test_target_projection_surfaces_the_derived_ball():
    data, opp_id, a1, _a2 = _deal_with_two_activities()
    row = next(t for t in se.project_targets(data) if t["id"] == opp_id)
    assert row["detail"]["who_has_the_ball"] == SELF
    se.communication_add(data, a1, "提案書を送付", direction="outbound", channel="email")
    row = next(t for t in se.project_targets(data) if t["id"] == opp_id)
    assert row["detail"]["who_has_the_ball"] == THEIRS


def test_overdue_activities_surface_the_derived_ball_per_activity():
    data, opp_id, a1, a2 = _deal_with_two_activities()
    se.activity_update(data, a1, deadline="2026-01-01")
    se.activity_update(data, a2, deadline="2026-01-01")
    se.communication_add(data, a1, "提案書を送付", direction="outbound", channel="email")
    rows = {r["act_id"]: r["who_has_the_ball"]
            for r in se.overdue_activities(data, "2026-06-01")}
    assert rows[a1] == THEIRS
    assert rows[a2] == SELF


def test_opportunity_list_json_surfaces_the_derived_ball(tmp_path, monkeypatch,
                                                        capsys):
    data, opp_id, a1, _a2 = _deal_with_two_activities()
    se.communication_add(data, a1, "提案書を送付", direction="outbound", channel="email")
    cwd = tmp_path / "proj"
    (cwd / ".beacon").mkdir(parents=True)
    (cwd / ".beacon" / "project.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(cwd / ".beacon" / "project.json"))
    monkeypatch.setenv("BEACON_JSON", "1")
    monkeypatch.delenv("BEACON_OPP_ALL", raising=False)

    commands.cmd_opportunity_list()
    rows = json.loads(capsys.readouterr().out)
    row = next(r for r in rows if r["id"] == opp_id)
    assert row["who_has_the_ball"] == THEIRS


def test_cancelling_the_evidence_takes_the_ball_back():
    data, opp_id, a1, _a2 = _deal_with_two_activities()
    opp = se.find_opportunity(data, opp_id)
    comm_id = se.communication_add(data, a1, "誤記録", direction="outbound",
                                   channel="email")
    assert se.effective_ball(opp, _act(data, a1)) == THEIRS
    se.communication_cancel(data, comm_id, reason="そんな送信はしていない")
    assert se.effective_ball(opp, _act(data, a1)) == SELF
    assert se.effective_ball(opp) == SELF


def test_refiling_the_evidence_moves_the_ball_with_it():
    data, opp_id, a1, a2 = _deal_with_two_activities()
    opp = se.find_opportunity(data, opp_id)
    comm_id = se.communication_add(data, a1, "提案書を送付", direction="outbound",
                                   channel="email")
    se.communication_retarget(data, comm_id, a2, reason="綴じ先を間違えた")
    assert se.effective_ball(opp, _act(data, a1)) == SELF
    assert se.effective_ball(opp, _act(data, a2)) == THEIRS


def test_activity_update_discloses_when_the_declaration_is_overridden(tmp_path,
                                                                     monkeypatch,
                                                                     capsys):
    data, opp_id, a1, _a2 = _deal_with_two_activities()
    se.communication_add(data, a1, "提案書を送付", direction="outbound", channel="email")
    cwd = tmp_path / "proj"
    (cwd / ".beacon").mkdir(parents=True)
    (cwd / ".beacon" / "project.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(cwd / ".beacon" / "project.json"))
    monkeypatch.setenv("BEACON_ACT_ID", a1)
    monkeypatch.setenv("BEACON_ACTIVITY_BALL", SELF)
    for k in ("BEACON_ACTIVITY_DESC", "BEACON_ACTIVITY_DEADLINE"):
        monkeypatch.delenv(k, raising=False)

    commands.cmd_activity_update()
    out = capsys.readouterr().out
    assert "導出値" in out and THEIRS in out
    assert "communication cancel" in out and "retarget" in out
    assert f"ball={THEIRS}" in out and f"ball={SELF}" not in out
    assert "<comm-id>" not in out
    comm_id = se.communications_of(se.find_opportunity(data, opp_id),
                                   linked_id=a1, include_cancelled=False)[-1]["id"]
    assert f"communication cancel {comm_id}" in out
