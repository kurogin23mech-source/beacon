from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).parent.parent / "lib"
sys.path.insert(0, str(LIB))

import commands
import sales_entities as se


def _read(cwd):
    return json.loads((cwd / ".beacon" / "project.json").read_text(encoding="utf-8"))


def _write(cwd, data):
    (cwd / ".beacon" / "project.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")


ALL_ENV = ("BEACON_DOC_ID", "BEACON_ACQ_ID", "BEACON_ACQ_LIST_TITLE",
           "BEACON_ACQ_LIST_PHASES", "BEACON_ACQ_STATUS", "BEACON_CANCEL_REASON",
           "BEACON_ACKNOWLEDGE", "BEACON_ACQ_TITLE",
           "BEACON_SEND_SUBJECT", "BEACON_SEND_MESSAGE", "BEACON_SEND_FROM_PHASE",
           "BEACON_SEND_LIMIT", "BEACON_CONFIRM", "BEACON_SEND_ACC_ID",
           "BEACON_SEND_MESSAGE_ID", "BEACON_OPP_TITLE", "BEACON_JSON",
           "BEACON_FILL_PHASE", "BEACON_COMM_SUMMARY")


def _run(monkeypatch, fn, capsys, **env):
    for k in ALL_ENV:
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("BEACON_JSON", "1")
    fn()
    out = capsys.readouterr().out
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return out


@pytest.fixture
def proj(tmp_path, monkeypatch):
    cwd = tmp_path / "proj"
    (cwd / ".beacon").mkdir(parents=True)
    data = se.build_sales_project("E2E", "close")
    se.acquisition_add(data, "獲得A")
    for name in ("未A", "未B"):
        aid = se.account_add(data, name, phase="未接触")
        se.find_account(data, aid)["contacts"] = [
            {"name": name, "email": f"{aid}@ex.com"}]
    _write(cwd, data)
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(cwd / ".beacon" / "project.json"))
    return cwd


def test_full_funnel_end_to_end(proj, monkeypatch, capsys):
    cwd = proj
    subj, msg = "初回のご案内", "はじめまして、ご提案があります。"

    doc_id = _run(monkeypatch, commands.cmd_acquisition_attach_list, capsys,
                  BEACON_ACQ_ID="acq-1", BEACON_ACQ_LIST_TITLE="攻略")["doc_id"]

    fill = _run(monkeypatch, commands.cmd_acquisition_attack_list_fill, capsys,
                BEACON_DOC_ID=doc_id)
    assert set(fill["target_ids"]) == {"acc-1", "acc-2"}

    plan = _run(monkeypatch, commands.cmd_acquisition_attack_list_send, capsys,
                BEACON_DOC_ID=doc_id, BEACON_SEND_SUBJECT=subj, BEACON_SEND_MESSAGE=msg)
    assert plan["status"] == "pending" and plan["recipient_count"] == 2
    _run(monkeypatch, commands.cmd_acquisition_attack_list_send, capsys,
         BEACON_DOC_ID=doc_id, BEACON_CONFIRM="1")
    for acc in ("acc-1", "acc-2"):
        rec = _run(monkeypatch, commands.cmd_acquisition_attack_list_send_record, capsys,
                   BEACON_DOC_ID=doc_id, BEACON_SEND_ACC_ID=acc,
                   BEACON_SEND_MESSAGE_ID=f"sent-{acc}", BEACON_SEND_SUBJECT=subj,
                   BEACON_SEND_MESSAGE=msg)
        assert rec["phase_driven_to"] == "連絡済"

    rep = _run(monkeypatch, commands.cmd_acquisition_attack_list_reply_record, capsys,
               BEACON_DOC_ID=doc_id, BEACON_SEND_ACC_ID="acc-1",
               BEACON_SEND_MESSAGE_ID="reply-1", BEACON_COMM_SUMMARY="興味あります")
    assert rep["phase_driven_to"] == "返信あり"

    promo = _run(monkeypatch, commands.cmd_acquisition_attack_list_promote, capsys,
                 BEACON_DOC_ID=doc_id, BEACON_SEND_ACC_ID="acc-1")
    assert promo["opportunity"].startswith("opp-")
    assert promo["account_phase"] == "リード"

    data = _read(cwd)
    acc1 = se.find_account(data, "acc-1")
    dirs = sorted(c["direction"] for c in acc1.get("communications", []))
    assert dirs == ["inbound", "outbound"]
    assert acc1["phase"] == "リード"
    assert any(o["account_id"] == "acc-1" for o in data["opportunities"])
    lists = _run(monkeypatch, commands.cmd_acquisition_lists, capsys,
                 BEACON_ACQ_ID="acq-1")["lists"]
    assert lists[0]["phase_counts"] == {"返信あり": 1, "連絡済": 1}


def test_acquisition_lifecycle_no_observing(proj, monkeypatch, capsys):
    cwd = proj
    assert "observing" not in se.ACQUISITION_STATUSES
    data = _read(cwd)
    with pytest.raises(ValueError):
        se.acquisition_set_status(data, "acq-1", "observing")
    se.acquisition_set_status(data, "acq-1", "in_progress")
    se.acquisition_set_status(data, "acq-1", "done", reason="t")
    assert se.find_acquisition(data, "acq-1")["status"] == "done"


def test_acquisition_discontinue_is_delete(proj, monkeypatch, capsys):
    _run(monkeypatch, commands.cmd_acquisition_delete, capsys,
         BEACON_ACQ_ID="acq-1", BEACON_CANCEL_REASON="方針変更で中止")
    acq = se.find_acquisition(_read(proj), "acq-1")
    assert acq["status"] == "cancelled"
    assert acq["meta"]["cancel_reason"] == "方針変更で中止"


def test_acknowledge_stamps_single_sourced_sentinel(proj, monkeypatch, capsys):
    _run(monkeypatch, commands.cmd_acquisition_delete, capsys,
         BEACON_ACQ_ID="acq-1", BEACON_ACKNOWLEDGE="1")
    acq = se.find_acquisition(_read(proj), "acq-1")
    assert acq["status"] == "cancelled"
    assert acq["meta"]["cancel_reason"] == commands._ACKNOWLEDGED_REASON


def test_ack_sentinel_is_single_source_across_bash_and_python():
    bin_beacon = (Path(__file__).parent.parent / "bin" / "beacon").read_text("utf-8")
    m = re.search(r'BEACON_ACK_SENTINEL="([^"]*)"', bin_beacon)
    assert m, "BEACON_ACK_SENTINEL not found in bin/beacon"
    assert m.group(1) == commands._ACKNOWLEDGED_REASON


def test_acquisition_list_is_an_inventory_shows_cancelled(proj, monkeypatch, capsys):
    _run(monkeypatch, commands.cmd_acquisition_add, capsys, BEACON_ACQ_TITLE="獲得B")
    _run(monkeypatch, commands.cmd_acquisition_delete, capsys,
         BEACON_ACQ_ID="acq-1", BEACON_ACKNOWLEDGE="1")
    listed = _run(monkeypatch, commands.cmd_acquisition_list, capsys)
    by_id = {a["id"]: a for a in listed}
    assert "acq-1" in by_id and "acq-2" in by_id
    assert by_id["acq-1"]["status"] == "cancelled"
