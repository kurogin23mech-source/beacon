from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "server"))

import sales_entities as se
import mysql_client as mc


def _roundtrip(data: dict) -> dict:
    meta, tmaps, cmaps = mc.decompose_project_targets(data)
    return mc.assemble_project_targets(meta, tmaps, cmaps)


def test_funnel_edit_survives_decompose_assemble():
    data = se.build_sales_project("Cloud Sales", "close deals")
    se.account_add(data, "顧客A", phase="リード")
    se.insert_phase(data, "account", "最優先", index=0)
    se.rename_phase(data, "account", "リード", "見込み")
    se.add_phase(data, "opportunity", "内諾", probability=60)

    before_acc = [p["name"] for p in data["account_phases"]]
    before_opp = [p["name"] for p in data["opportunity_phases"]]

    restored = _roundtrip(data)

    assert [p["name"] for p in restored["account_phases"]] == before_acc
    assert [p["name"] for p in restored["opportunity_phases"]] == before_opp
    assert restored["accounts"][0]["phase"] == "見込み"
    naidaku = se._find_phase_def(restored["opportunity_phases"], "内諾")
    assert naidaku is not None and naidaku["probability"] == 60


def test_account_phases_ride_in_root_meta_not_a_child_table():
    import occupation
    assert "account_phases" not in occupation.TARGET_DECOMPOSITION
    assert "opportunity_phases" not in occupation.TARGET_DECOMPOSITION

    data = se.build_sales_project("S", "o")
    meta, _tmaps, _cmaps = mc.decompose_project_targets(data)
    assert "account_phases" in meta and "opportunity_phases" in meta
