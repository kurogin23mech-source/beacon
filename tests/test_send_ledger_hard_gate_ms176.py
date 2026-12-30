from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).parent.parent / "lib"
sys.path.insert(0, str(LIB))

import commands
import sales_entities as se

FROM = "sales@corp.example"


def _sales(with_ledger: bool = False):
    data = se.build_sales_project("Gate Sales", "close deals")
    se.set_send_identity(data, FROM)
    if with_ledger:
        se.add_send_account(data, "会社", FROM)
        se.set_send_identity(data, "会社")
    return data


def test_empty_ledger_blocks_even_when_the_legacy_pin_matches():
    data = _sales()
    ok, msg = se.check_send_from(data, FROM)
    assert ok is False
    assert "台帳が空" in msg
    assert "beacon sales identity add" in msg
    assert "commands.py" not in msg


def test_registering_the_account_lets_the_send_through():
    data = _sales(with_ledger=True)
    ok, msg = se.check_send_from(data, FROM)
    assert ok is True and "一致" in msg
    ok2, msg2 = se.check_send_from(data, "personal@gmail.example")
    assert ok2 is False and "取り違え" in msg2


def test_cli_gate_exits_nonzero_on_an_empty_ledger(tmp_path, monkeypatch, capsys):
    for with_ledger, expected_code in ((False, 1), (True, 0)):
        data = _sales(with_ledger=with_ledger)
        cwd = tmp_path / ("ledger" if with_ledger else "empty")
        (cwd / ".beacon").mkdir(parents=True)
        (cwd / ".beacon" / "project.json").write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8")
        monkeypatch.chdir(cwd)
        monkeypatch.setenv("BEACON_PROJECT_FILE",
                           str(cwd / ".beacon" / "project.json"))
        monkeypatch.setenv("BEACON_SEND_FROM", FROM)
        monkeypatch.delenv("BEACON_SEND_LABEL", raising=False)
        with pytest.raises(SystemExit) as exc:
            commands.cmd_sales_identity_check()
        assert exc.value.code == expected_code
        out = capsys.readouterr()
        assert ("BLOCK" in out.err) if expected_code else ("OK" in out.out)


@pytest.mark.parametrize("direction,channel,expected", [
    ("outbound", "email", True),
    ("outbound", "slack", True),
    ("inbound", "email", False),
    ("outbound", "meeting", False),
    ("outbound", "phone", False),
])
def test_gap_warning_only_for_outward_sends(direction, channel, expected):
    data = _sales()
    band = se.send_ledger_gap_warning(data, direction=direction, channel=channel)
    assert bool(band) is expected
    if expected:
        assert "台帳が空" in band
        assert "beacon sales identity add" in band
        assert "commands.py" not in band


def test_gap_warning_is_silent_once_the_ledger_exists():
    data = _sales(with_ledger=True)
    assert se.send_ledger_gap_warning(data, direction="outbound",
                                      channel="email") == ""


def test_recording_an_outward_send_without_a_ledger_warns_but_records(
        tmp_path, monkeypatch, capsys):
    data = _sales()
    se.account_add(data, "顧客A", phase="リード")
    opp = se.opportunity_add(data, "商談X", account_id="acc-1")
    cwd = tmp_path / "proj"
    (cwd / ".beacon").mkdir(parents=True)
    (cwd / ".beacon" / "project.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(cwd / ".beacon" / "project.json"))
    for k in ("BEACON_COMM_SOURCE_REF", "BEACON_COMM_SOURCE_URL",
              "BEACON_COMM_BODY", "BEACON_COMM_OCCURRED"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEACON_COMM_TARGET", opp)
    monkeypatch.setenv("BEACON_COMM_SUMMARY", "初回連絡を送付")
    monkeypatch.setenv("BEACON_COMM_DIRECTION", "outbound")
    monkeypatch.setenv("BEACON_COMM_CHANNEL", "email")

    commands.cmd_communication_add()
    out = capsys.readouterr().out
    assert "Recorded communication" in out
    assert "台帳が空" in out
    saved = json.loads((cwd / ".beacon" / "project.json").read_text(encoding="utf-8"))
    assert len(se.communications_of(se.find_opportunity(saved, opp))) == 1
