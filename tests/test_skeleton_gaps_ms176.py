from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).parent.parent / "lib"
sys.path.insert(0, str(LIB))

import commands
import sales_entities as se


def _deal(**kwargs):
    data = se.build_sales_project("Skeleton Sales", "close deals")
    se.account_add(data, "顧客A", phase="リード")
    opp_id = se.opportunity_add(data, "商談X", account_id="acc-1", **kwargs)
    return data, opp_id


def _opp(data, opp_id):
    return se.find_opportunity(data, opp_id)


def test_both_skeleton_fields_are_reported_when_empty():
    data, opp_id = _deal()
    gaps = se.skeleton_field_gaps(data, _opp(data, opp_id))
    assert [g["field"] for g in gaps] == ["goal_amount", "deadline"]
    for g in gaps:
        assert g["why"] and g["how"]


def test_filled_fields_drop_out_one_by_one():
    data, opp_id = _deal(goal_amount=3_000_000)
    assert [g["field"] for g in se.skeleton_field_gaps(data, _opp(data, opp_id))] \
        == ["deadline"]
    se.set_opportunity_deadline(data, opp_id, "2026-12-31")
    assert se.skeleton_field_gaps(data, _opp(data, opp_id)) == []


def test_probability_is_deliberately_not_nagged_about():
    data, opp_id = _deal(goal_amount=1, deadline="2026-12-31")
    opp = _opp(data, opp_id)
    assert opp.get("probability") in (None, "")
    assert se.skeleton_field_gaps(data, opp) == []


def test_detection_is_pure_read():
    data, opp_id = _deal()
    before = json.dumps(data, ensure_ascii=False, sort_keys=True)
    se.skeleton_field_gaps(data, _opp(data, opp_id))
    assert json.dumps(data, ensure_ascii=False, sort_keys=True) == before


def test_format_is_empty_when_nothing_is_missing():
    assert se.format_skeleton_gap_echo([], event="面談を確定しました") == ""


def test_format_names_the_event_and_says_it_is_optional():
    data, opp_id = _deal()
    band = se.format_skeleton_gap_echo(
        se.skeleton_field_gaps(data, _opp(data, opp_id)),
        event="面談を確定しました")
    assert "面談を確定しました" in band
    assert "任意" in band
    assert f"beacon opportunity amount {opp_id}" in band
    assert f"beacon opportunity deadline {opp_id}" in band


def test_deadline_can_be_set_and_cleared_after_creation():
    data, opp_id = _deal()
    se.set_opportunity_deadline(data, opp_id, "2026-12-31")
    assert _opp(data, opp_id)["deadline"] == "2026-12-31"
    se.set_opportunity_deadline(data, opp_id, "")
    assert _opp(data, opp_id)["deadline"] == ""


def test_deadline_rejects_a_non_iso_date():
    data, opp_id = _deal()
    with pytest.raises(ValueError):
        se.set_opportunity_deadline(data, opp_id, "2026/12/31")


def test_deadline_is_not_the_gates_transition_date():
    data, opp_id = _deal(goal_amount=1)
    se.set_transition_date(data, opp_id, "2026-11-01")
    assert [g["field"] for g in se.skeleton_field_gaps(data, _opp(data, opp_id))] \
        == ["deadline"]


def _cwd_with(data, tmp_path, monkeypatch, name="proj"):
    cwd = tmp_path / name
    (cwd / ".beacon").mkdir(parents=True)
    (cwd / ".beacon" / "project.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(cwd / ".beacon" / "project.json"))
    return cwd


def test_setting_the_amount_offers_the_remaining_gap(tmp_path, monkeypatch, capsys):
    data, opp_id = _deal()
    _cwd_with(data, tmp_path, monkeypatch)
    monkeypatch.setenv("BEACON_OPP_ID", opp_id)
    monkeypatch.setenv("BEACON_OPP_AMOUNT", "3000000")

    commands.cmd_opportunity_amount()
    out = capsys.readouterr().out
    assert "Set amount" in out
    assert "期日 が未設定" in out
    assert "想定金額 が未設定" not in out


def test_confirming_a_meeting_offers_the_gaps(tmp_path, monkeypatch, capsys):
    data, opp_id = _deal()
    _cwd_with(data, tmp_path, monkeypatch)
    monkeypatch.setenv("BEACON_MTG_OPP", opp_id)
    monkeypatch.setenv("BEACON_MTG_AT", "2026-11-05T10:00:00+09:00")
    for k in ("BEACON_MTG_END", "BEACON_MTG_LOCATION", "BEACON_MTG_EVENT_ID",
              "BEACON_MTG_CAL_NS", "BEACON_MTG_CAL_ACCT", "BEACON_MTG_SET_TRANSITION"):
        monkeypatch.delenv(k, raising=False)

    commands.cmd_meeting_schedule()
    out = capsys.readouterr().out
    assert "Scheduled meeting" in out
    assert "想定金額 が未設定" in out and "期日 が未設定" in out
    assert "任意" in out


def test_no_echo_when_the_skeleton_is_complete(tmp_path, monkeypatch, capsys):
    data, opp_id = _deal(goal_amount=3_000_000, deadline="2026-12-31")
    _cwd_with(data, tmp_path, monkeypatch)
    monkeypatch.setenv("BEACON_MTG_OPP", opp_id)
    monkeypatch.setenv("BEACON_MTG_AT", "2026-11-05T10:00:00+09:00")
    for k in ("BEACON_MTG_END", "BEACON_MTG_LOCATION", "BEACON_MTG_EVENT_ID",
              "BEACON_MTG_CAL_NS", "BEACON_MTG_CAL_ACCT", "BEACON_MTG_SET_TRANSITION"):
        monkeypatch.delenv(k, raising=False)

    commands.cmd_meeting_schedule()
    out = capsys.readouterr().out
    assert "Scheduled meeting" in out and "未設定" not in out


def _local_project(tmp_path, data, name="cliproj"):
    cwd = tmp_path / name
    (cwd / ".beacon").mkdir(parents=True)
    (cwd / ".beacon" / "project.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return cwd


def test_date_and_clear_are_refused_together_on_both_frontends(tmp_path):
    import subprocess
    root = Path(__file__).parent.parent
    data, opp_id = _deal()
    se.set_opportunity_deadline(data, opp_id, "2026-12-31")
    cwd = _local_project(tmp_path, data)

    def _stored():
        saved = json.loads(
            (cwd / ".beacon" / "project.json").read_text(encoding="utf-8"))
        return se.find_opportunity(saved, opp_id)["deadline"]

    r = subprocess.run(["bash", str(root / "bin" / "beacon"), "opportunity", "deadline",
                        opp_id, "2027-03-01", "--clear"],
                       cwd=str(cwd), capture_output=True, text=True)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "排他" in r.stderr
    assert _stored() == "2026-12-31"

    sys.path.insert(0, str(root))
    from beacon_cli import dispatch as d
    import os
    prev = os.getcwd()
    os.chdir(cwd)
    try:
        assert d.dispatch(root, ["opportunity", "deadline", opp_id,
                                 "2027-03-01", "--clear"]) == 2
    finally:
        os.chdir(prev)
    assert _stored() == "2026-12-31"

    r_ok = subprocess.run(["bash", str(root / "bin" / "beacon"), "opportunity", "deadline",
                           opp_id, "2027-03-01"],
                          cwd=str(cwd), capture_output=True, text=True)
    assert r_ok.returncode == 0, r_ok.stdout + r_ok.stderr
    assert _stored() == "2027-03-01"


def test_the_deadline_verb_is_wired_on_both_cli_frontends():
    root = Path(__file__).parent.parent
    assert "deadline) shift 2; cmd_opportunity_deadline" in \
        (root / "bin" / "beacon").read_text(encoding="utf-8")
    assert "cmd_opportunity_deadline()" in \
        (root / "bin" / "lib" / "cmd_opportunity.sh").read_text(encoding="utf-8")
    dispatch_src = (root / "beacon_cli" / "dispatch.py").read_text(encoding="utf-8")
    assert 'opp_sub.add_parser("deadline"' in dispatch_src
    assert '"opportunity_deadline", env' in dispatch_src
    commands_src = (LIB / "commands.py").read_text(encoding="utf-8")
    assert "opportunity_deadline" in commands_src
    assert "beacon opportunity deadline <opp-id> <YYYY-MM-DD>" in commands_src
    assert "beacon opportunity deadline <opp-id> <YYYY-MM-DD>" in \
        (root / "README.md").read_text(encoding="utf-8")
