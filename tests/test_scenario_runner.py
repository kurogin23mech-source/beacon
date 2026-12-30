from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import scenario_runner as sr


BALL_SELF_SRC = "SPEC §6: 最新 inbound → ボールは自分 (BALL_SELF)"
BALL_CP_SRC = "SPEC §6: 最新 outbound → ボールは相手 (BALL_COUNTERPART)"
BALL_OBS = ("communication list --json の 'ball' フィールド。SPEC のユーザー可視概念"
            "『ボール(手番)』を直接表す派生値なので対応する。")


def _sales_reply_journey():
    return {
        "name": "初回提案→返信で ball 復帰",
        "spec_ref": "y2gy76tVfnzKVfFy4elM",
        "seed": {"profession": "sales", "name": "Acme Sales",
                 "objective": "close deals"},
        "steps": [
            {"kind": "persona_cli", "argv": ["opportunity", "add", "Acme Deal"],
             "label": "商談を立てる"},
            {"kind": "persona_cli",
             "argv": ["communication", "add", "opp-1", "提案を送付",
                      "--direction", "outbound", "--channel", "email"],
             "label": "提案を送る"},
            {"kind": "persona_cli",
             "argv": ["communication", "list", "opp-1", "--json"],
             "label": "送信後の ball を観測"},
            {"kind": "assert", "assert": "json_path", "path": "ball",
             "value": "counterpart", "spec_source": BALL_CP_SRC,
             "observation_basis": BALL_OBS},
            {"kind": "inbound_stimulus", "target": "opp-1",
             "summary": "検討します、と返信あり", "channel": "email",
             "expect_ingested": True, "label": "顧客が返信 (環境刺激)"},
            {"kind": "persona_cli",
             "argv": ["communication", "list", "opp-1", "--json"],
             "label": "取り込み後の ball を観測"},
            {"kind": "assert", "assert": "json_path", "path": "ball",
             "value": "self", "spec_source": BALL_SELF_SRC,
             "observation_basis": BALL_OBS},
        ],
    }


def test_full_sales_journey_passes(tmp_path):
    report = sr.run_scenario(_sales_reply_journey(), workdir=str(tmp_path))
    assert report["passed"] is True, report["failure"]
    assert report["failure"] is None
    assert len(report["steps"]) == 7
    assert all(s["ok"] for s in report["steps"])
    inj = next(s for s in report["steps"] if s["kind"] == "inbound_stimulus")
    assert inj["inject"]["ingested"] is True
    assert inj["inject"]["ball_before"] == "counterpart"
    assert inj["inject"]["ball_after"] == "self"


def test_project_is_local_mode_no_outward(tmp_path):
    sr.run_scenario(_sales_reply_journey(), workdir=str(tmp_path))
    assert (tmp_path / ".beacon" / "project.json").exists()
    assert not (tmp_path / ".beacon" / "cloud.json").exists()


def test_assertion_mismatch_is_reported_not_raised(tmp_path):
    scenario = _sales_reply_journey()
    scenario["steps"][-1]["value"] = "counterpart"
    report = sr.run_scenario(scenario, workdir=str(tmp_path))
    assert report["passed"] is False
    assert report["failure"]["index"] == 6
    assert report["failure"]["kind"] == "assert"
    assert report["failure"]["spec_source"] == BALL_SELF_SRC
    assert report["failure"]["observation_basis"] == BALL_OBS


def test_persona_cli_unexpected_error_is_failure(tmp_path):
    scenario = {
        "seed": {"profession": "sales", "name": "S", "objective": "o"},
        "steps": [
            {"kind": "persona_cli",
             "argv": ["communication", "list", "opp-999", "--json"],
             "label": "存在しない商談を観測 (壊れた操作)"},
        ],
    }
    report = sr.run_scenario(scenario, workdir=str(tmp_path))
    assert report["passed"] is False
    assert report["failure"]["index"] == 0
    assert report["failure"]["kind"] == "persona_cli"


def test_assert_without_spec_source_raises(tmp_path):
    scenario = {
        "seed": {"profession": "sales", "name": "S", "objective": "o"},
        "steps": [
            {"kind": "persona_cli", "argv": ["opportunity", "add", "D"]},
            {"kind": "persona_cli",
             "argv": ["communication", "list", "opp-1", "--json"]},
            {"kind": "assert", "assert": "json_path", "path": "target",
             "value": "opp-1"},
        ],
    }
    with pytest.raises(sr.ScenarioError):
        sr.run_scenario(scenario, workdir=str(tmp_path))


def test_assert_without_observation_basis_raises(tmp_path):
    scenario = {
        "seed": {"profession": "sales", "name": "S", "objective": "o"},
        "steps": [
            {"kind": "persona_cli", "argv": ["opportunity", "add", "D"]},
            {"kind": "persona_cli",
             "argv": ["communication", "list", "opp-1", "--json"]},
            {"kind": "assert", "assert": "json_path", "path": "target",
             "value": "opp-1", "spec_source": "SPEC: 対象商談に紐づく"},
        ],
    }
    with pytest.raises(sr.ScenarioError):
        sr.run_scenario(scenario, workdir=str(tmp_path))


def test_unknown_step_kind_raises(tmp_path):
    scenario = {"steps": [{"kind": "teleport", "argv": []}]}
    with pytest.raises(sr.ScenarioError):
        sr.run_scenario(scenario, workdir=str(tmp_path))


def test_structural_invariant_no_cloud_json_passes(tmp_path):
    scenario = {
        "seed": {"profession": "sales", "name": "S", "objective": "o"},
        "steps": [
            {"kind": "persona_cli", "argv": ["opportunity", "add", "D"]},
            {"kind": "assert", "assert": "structural_invariant",
             "invariant": "no_cloud_json",
             "spec_source": "AC4: 本物の外部送信は一切起きない",
             "observation_basis": "structural-invariant: cloud.json 不在=local維持"},
        ],
    }
    report = sr.run_scenario(scenario, workdir=str(tmp_path))
    assert report["passed"] is True, report["failure"]
    inv_step = report["steps"][-1]
    assert inv_step["assert"] == "structural_invariant"
    assert inv_step["ok"] is True


def test_unknown_structural_invariant_raises(tmp_path):
    scenario = {
        "seed": {"profession": "sales", "name": "S", "objective": "o"},
        "steps": [
            {"kind": "assert", "assert": "structural_invariant",
             "invariant": "no_such_invariant",
             "spec_source": "x", "observation_basis": "y"},
        ],
    }
    with pytest.raises(sr.ScenarioError):
        sr.run_scenario(scenario, workdir=str(tmp_path))


def test_dev_seed_journey_runs(tmp_path):
    scenario = {
        "name": "dev seed smoke",
        "seed": {"profession": "dev", "name": "Devproj", "objective": "ship"},
        "steps": [
            {"kind": "persona_cli",
             "argv": ["milestone", "add", "First MS", "--priority", "high"],
             "label": "MS を立てる"},
            {"kind": "persona_cli", "argv": ["status", "--json"],
             "label": "状態を JSON で観測"},
            {"kind": "assert", "assert": "json_path", "path": "profession",
             "value": "dev",
             "spec_source": "SPEC スコープ: profession-agnostic に journey を回す",
             "observation_basis": "status --json の 'profession' フィールド"},
        ],
    }
    report = sr.run_scenario(scenario, workdir=str(tmp_path))
    assert report["passed"] is True, report["failure"]
