from __future__ import annotations

import sys
from pathlib import Path

LIB = Path(__file__).parent.parent / "lib"
sys.path.insert(0, str(LIB))

import sales_entities as se

PROGRESS_PHASES = [p for p in se.DEFAULT_OPPORTUNITY_PHASES if not p.get("terminal")]


def _anchors(pdef):
    return se.phase_activity_anchors(pdef)


def test_every_progress_phase_seeds_at_least_two_steps():
    assert PROGRESS_PHASES, "進行フェーズの seed が空"
    for pdef in PROGRESS_PHASES:
        assert len(_anchors(pdef)) >= 2, pdef["name"]


def test_no_synonym_or_containment_duplication_within_a_phase():
    for pdef in PROGRESS_PHASES:
        cores = [a["desc"].split("（")[0] for a in _anchors(pdef)]
        assert len(cores) == len(set(cores)), f"{pdef['name']}: 同一文言の重複"
        for i, a in enumerate(cores):
            for j, b in enumerate(cores):
                if i != j:
                    assert a not in b, f"{pdef['name']}: '{a}' が '{b}' に包含 (重複の疑い)"


def test_non_meeting_seeds_state_their_purpose():
    for pdef in PROGRESS_PHASES:
        for a in _anchors(pdef):
            if a["kind"] == se.ANCHOR_KIND_MEETING:
                continue
            assert "（" in a["desc"] and a["desc"].rstrip().endswith("）"), \
                f"{pdef['name']}: '{a['desc']}' に目的が無い"


def test_meeting_anchor_wording_stays_stable():
    meetings = [a["desc"] for pdef in PROGRESS_PHASES for a in _anchors(pdef)
                if a["kind"] == se.ANCHOR_KIND_MEETING]
    assert meetings == ["初回面談を実施", "提案面談を実施"]


def test_the_agreement_phase_has_two_distinct_steps_not_synonyms():
    pdef = next(p for p in PROGRESS_PHASES if p["name"] == "先方検討中")
    descs = [a["desc"] for a in _anchors(pdef)]
    assert len(descs) == 2
    assert "期限" in descs[0]
    assert "可否" in descs[1]
    assert "合意確認日を確定" not in descs and "合意の確認を取る" not in descs


def test_settlement_seed_points_at_the_real_contract_verb():
    pdef = next(p for p in PROGRESS_PHASES if p["name"] == "合意済み")
    last = _anchors(pdef)[-1]["desc"]
    assert "contract sign" in last
    root = Path(__file__).parent.parent
    assert "cmd_opportunity_contract_sign() {" in \
        (root / "bin" / "lib" / "cmd_opportunity.sh").read_text(encoding="utf-8")


def test_seeding_a_new_deal_creates_the_improved_steps_once():
    data = se.build_sales_project("Seed Sales", "close deals")
    se.account_add(data, "顧客A", phase="リード")
    oid = se.opportunity_add(data, "商談X", account_id="acc-1")
    first = se.instantiate_phase_activities(data, oid)
    assert len(first) == 3
    assert se.instantiate_phase_activities(data, oid) == []
    descs = [a["description"] for a in se.find_opportunity(data, oid)["activities"]]
    assert all("（" in d or d.endswith("実施") for d in descs)
