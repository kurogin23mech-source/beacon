from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).parent.parent / "lib"
sys.path.insert(0, str(LIB))

import commands
import occupation
import sales_entities as se
import work_model as wm


def _sales_data():
    data = se.build_sales_project("Weld Sales", "close deals")
    se.account_add(data, "顧客A", phase="リード")
    opp = se.opportunity_add(data, "商談X", account_id="acc-1")
    return data, opp


@pytest.fixture
def sales_cwd(tmp_path, monkeypatch):
    data, opp = _sales_data()
    cwd = tmp_path / "proj"
    (cwd / ".beacon").mkdir(parents=True)
    (cwd / ".beacon" / "project.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(cwd / ".beacon" / "project.json"))
    return cwd, opp


def _record_via_cli(monkeypatch, *, target, summary="やり取り", direction="outbound",
                    channel="email"):
    for k in ("BEACON_COMM_SOURCE_REF", "BEACON_COMM_SOURCE_URL",
              "BEACON_COMM_BODY", "BEACON_COMM_OCCURRED"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEACON_COMM_TARGET", target)
    monkeypatch.setenv("BEACON_COMM_SUMMARY", summary)
    monkeypatch.setenv("BEACON_COMM_DIRECTION", direction)
    monkeypatch.setenv("BEACON_COMM_CHANNEL", channel)
    commands.cmd_communication_add()


def test_target_grain_lists_only_open_work_items():
    data, opp = _sales_data()
    a_open = se.activity_add(data, opp, "提案書を送る")
    a_done = se.activity_add(data, opp, "初回面談を実施")
    a_cancelled = se.activity_add(data, opp, "不要になった打診")
    _, done_item = se.find_activity(data, a_done)
    wm.mark_done(done_item, at="2026-09-01T00:00:00Z", actor="t", reason="t")
    se.activity_cancel(data, a_cancelled, reason="不要")

    res = occupation.evidence_link_candidates(data, opp)
    assert res["grain"] == "target"
    assert res["container_id"] == opp
    assert res["arm"] == "activities"
    assert [c["id"] for c in res["candidates"]] == [a_open]
    assert res["candidates"][0]["description"] == "提案書を送る"


def test_work_item_grain_has_nothing_to_propose():
    data, opp = _sales_data()
    act = se.activity_add(data, opp, "提案書を送る")
    res = occupation.evidence_link_candidates(data, act)
    assert res["grain"] == "work-item"
    assert res["candidates"] == []


def test_account_grain_reads_the_nurturing_arm():
    data, _ = _sales_data()
    nrt = se.nurturing_add(data, "acc-1", "月次で情報提供")
    res = occupation.evidence_link_candidates(data, "acc-1")
    assert res["grain"] == "target" and res["arm"] == "nurturings"
    assert [c["id"] for c in res["candidates"]] == [nrt]


def test_unresolvable_parent_is_blank_not_an_error():
    data, _ = _sales_data()
    assert occupation.evidence_link_candidates(data, "mlst-1")["grain"] == ""
    assert occupation.evidence_link_candidates(data, "opp-99")["grain"] == ""


def test_detection_is_pure_read():
    data, opp = _sales_data()
    se.activity_add(data, opp, "提案書を送る")
    before = json.dumps(data, ensure_ascii=False, sort_keys=True)
    occupation.evidence_link_candidates(data, opp)
    assert json.dumps(data, ensure_ascii=False, sort_keys=True) == before


def test_format_is_empty_when_there_is_nothing_to_say():
    data, opp = _sales_data()
    assert occupation.format_evidence_link_echo(
        occupation.evidence_link_candidates(data, opp), evidence_id="comm-1") == ""
    act = se.activity_add(data, opp, "提案書を送る")
    assert occupation.format_evidence_link_echo(
        occupation.evidence_link_candidates(data, act), evidence_id="comm-1") == ""
    assert occupation.format_evidence_link_echo(
        occupation.evidence_link_candidates(data, "zzz-1"),
        evidence_id="comm-1") == ""


def test_format_names_the_refiling_command_with_ids_filled_in():
    data, opp = _sales_data()
    act = se.activity_add(data, opp, "提案書を送る")
    band = occupation.format_evidence_link_echo(
        occupation.evidence_link_candidates(data, opp), evidence_id="comm-7")
    assert act in band and "提案書を送る" in band
    assert "beacon communication retarget comm-7" in band
    assert "直付け" in band


def test_format_truncates_a_long_candidate_list():
    data, opp = _sales_data()
    for i in range(11):
        se.activity_add(data, opp, f"活動{i}")
    band = occupation.format_evidence_link_echo(
        occupation.evidence_link_candidates(data, opp), evidence_id="comm-1",
        limit=3)
    assert "… 他 8 件" in band


def test_cli_echoes_candidates_but_still_records(sales_cwd, monkeypatch, capsys):
    cwd, opp = sales_cwd
    data = json.loads((cwd / ".beacon" / "project.json").read_text(encoding="utf-8"))
    act = se.activity_add(data, opp, "提案書を送る")
    (cwd / ".beacon" / "project.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")

    _record_via_cli(monkeypatch, target=opp)
    out = capsys.readouterr().out
    assert "Recorded communication" in out
    assert act in out and "retarget" in out

    saved = json.loads((cwd / ".beacon" / "project.json").read_text(encoding="utf-8"))
    comms = se.communications_of(se.find_opportunity(saved, opp))
    assert len(comms) == 1 and comms[0]["linked_id"] == ""


def test_cli_is_silent_when_the_evidence_is_already_welded(sales_cwd, monkeypatch,
                                                          capsys):
    cwd, opp = sales_cwd
    data = json.loads((cwd / ".beacon" / "project.json").read_text(encoding="utf-8"))
    act = se.activity_add(data, opp, "提案書を送る")
    (cwd / ".beacon" / "project.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")

    _record_via_cli(monkeypatch, target=act)
    out = capsys.readouterr().out
    assert "Recorded communication" in out
    assert "retarget" not in out

    saved = json.loads((cwd / ".beacon" / "project.json").read_text(encoding="utf-8"))
    comms = se.communications_of(se.find_opportunity(saved, opp))
    assert len(comms) == 1 and comms[0]["linked_id"] == act


def test_cli_is_silent_when_the_deal_has_no_open_plan(sales_cwd, monkeypatch,
                                                     capsys):
    _cwd, opp = sales_cwd
    _record_via_cli(monkeypatch, target=opp)
    out = capsys.readouterr().out
    assert "Recorded communication" in out and "retarget" not in out


_EVIDENCE_WRITES = {"add_evidence", "communication_add"}
_DETECTION = "evidence_link_candidates"


def _cli_writers_missing_detection(source: str) -> list:
    tree = ast.parse(source)
    offenders = []
    for fn in [n for n in ast.walk(tree)
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        called = set()
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else (
                f.id if isinstance(f, ast.Name) else "")
            if name:
                called.add(name)
        if called & _EVIDENCE_WRITES and _DETECTION not in called:
            offenders.append(fn.name)
    return offenders


def test_cli_evidence_writers_consult_the_detection():
    offenders = _cli_writers_missing_detection(
        (LIB / "commands.py").read_text(encoding="utf-8"))
    assert offenders == [], (
        "証跡を書くのに紐付け候補の検知を通さない CLI 関数があります "
        f"(ms-176 e-6604 の echo が消える): {offenders}")


def test_the_guard_actually_fails_on_drift():
    drifted = (
        "import occupation\n"
        "def cmd_communication_add():\n"
        "    # evidence_link_candidates という名前はコメントにだけ在る\n"
        "    comm_id = occupation.add_evidence(data, t, summary=s)['id']\n"
        "    print('Recorded', comm_id)\n"
    )
    assert _cli_writers_missing_detection(drifted) == ["cmd_communication_add"]
    welded = (
        "import occupation\n"
        "def cmd_communication_add():\n"
        "    comm_id = occupation.add_evidence(data, t, summary=s)['id']\n"
        "    echo = occupation.format_evidence_link_echo(\n"
        "        occupation.evidence_link_candidates(data, t), evidence_id=comm_id)\n"
        "    print('Recorded', comm_id, echo)\n"
    )
    assert _cli_writers_missing_detection(welded) == []
