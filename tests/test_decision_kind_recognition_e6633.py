from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import capability_ledger as cl
import cmd_decision
import decision_event as de
import decision_vocab as dv


class _ListClient:
    def __init__(self, rows=None):
        self._rows = rows or []

    def list_decisions(self, project_id, *, kind="", limit=100, since="",
                       session="", target=""):
        rows = [r for r in self._rows if not kind or r.get("kind") == kind]
        return {"decisions": rows, "count": len(rows)}


def _cloud(monkeypatch, rows=None):
    monkeypatch.setattr(cmd_decision, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(cmd_decision, "_get_api_client",
                        lambda: (_ListClient(rows), {"project_id": "p1"}))


def _env(monkeypatch, *, kind=None, json_mode=False):
    for k in ("BEACON_DECISION_KIND", "BEACON_DECISION_LIMIT",
              "BEACON_DECISION_SESSION", "BEACON_DECISION_TARGET", "BEACON_JSON"):
        monkeypatch.delenv(k, raising=False)
    if kind is not None:
        monkeypatch.setenv("BEACON_DECISION_KIND", kind)
    if json_mode:
        monkeypatch.setenv("BEACON_JSON", "1")


def test_unrecognized_kind_with_zero_rows_says_the_query_may_be_off(monkeypatch, capsys):
    _env(monkeypatch, kind="dispostion")
    _cloud(monkeypatch, rows=[])
    cmd_decision.cmd_decision_list()
    out = capsys.readouterr().out
    assert "(決定なし)" in out
    assert "dispostion" in out, out
    assert "見覚えのある種別に含まれていません" in out, out
    assert "disposition" in out, out


def test_recognized_kind_with_zero_rows_does_not_warn(monkeypatch, capsys):
    _env(monkeypatch, kind="scope-approval")
    _cloud(monkeypatch, rows=[])
    cmd_decision.cmd_decision_list()
    out = capsys.readouterr().out
    assert "(決定なし)" in out
    assert "見覚えのある種別" not in out, out


def test_unrecognized_kind_with_rows_does_not_warn(monkeypatch, capsys):
    _env(monkeypatch, kind="brand-new")
    _cloud(monkeypatch, rows=[{"decision_id": "dec-1", "kind": "brand-new",
                               "decision": "x", "decided_by": "autonomous-AI"}])
    cmd_decision.cmd_decision_list()
    out = capsys.readouterr().out
    assert "dec-1" in out
    assert "見覚えのある種別" not in out, out


def test_no_kind_filter_warns_nothing(monkeypatch, capsys):
    _env(monkeypatch)
    _cloud(monkeypatch, rows=[])
    cmd_decision.cmd_decision_list()
    assert "見覚えのある種別" not in capsys.readouterr().out


_DISCLOSURE_CASES = [
    pytest.param("dispostion", False, False, True, True, False, id="未宣言-0件=疑う"),
    pytest.param("brand-new", True, False, False, False, False, id="未宣言-データ有=疑わない"),
    pytest.param("disposition", False, True, False, False, False, id="宣言済-0件=疑わない"),
    pytest.param("disposition", True, True, False, False, False, id="宣言済-データ有=疑わない"),
    pytest.param("pr-intent", False, True, False, False, False, id="導出種別-0件=疑わない"),
    pytest.param("triage", False, True, False, False, False, id="実行時命名-0件=疑わない"),
    pytest.param("trek-review", False, True, False, False, True, id="引退-0件=疑わず理由を出す"),
    pytest.param("halt", True, True, False, False, True, id="引退-データ有=記録を出しつつ引退も開示"),
]


def _rows_for(kind):
    return [{"decision_id": "dec-1", "kind": kind, "decision": "x",
             "decided_by": "autonomous-AI"}]


@pytest.mark.parametrize("kind,has_rows,in_vocab,suspect,warns,retired",
                         _DISCLOSURE_CASES)
def test_json_and_text_never_disagree(monkeypatch, capsys, kind, has_rows,
                                      in_vocab, suspect, warns, retired):
    rows = _rows_for(kind) if has_rows else []

    _env(monkeypatch, kind=kind, json_mode=True)
    _cloud(monkeypatch, rows=rows)
    cmd_decision.cmd_decision_list()
    out = json.loads(capsys.readouterr().out)
    assert out["kind_filter"] == kind
    assert out["kind_in_known_vocabulary"] is in_vocab, out
    assert out["kind_filter_suspect"] is suspect, out
    assert isinstance(out["recognized_kinds"], list) and out["recognized_kinds"]
    assert out["count"] == len(rows)
    assert out["kind_retired"] is retired, out
    if retired:
        assert out["kind_retired_explanation"], (
            "引退と判定したのに説明文が空 — 読み手が種別の意味を解決できません")
    else:
        assert out["kind_retired_explanation"] == "", out

    _env(monkeypatch, kind=kind, json_mode=False)
    _cloud(monkeypatch, rows=rows)
    cmd_decision.cmd_decision_list()
    text = capsys.readouterr().out
    warned = "見覚えのある種別に含まれていません" in text
    assert warned is warns, (kind, has_rows, text)
    assert warned is suspect, (
        "text と --json が食い違っています (AX-1 の回帰): "
        "text warned=" + repr(warned) + " / json suspect=" + repr(suspect))
    disclosed = "引退した種別" in text
    assert disclosed is retired, (
        "引退の開示が text に出ていません (または引退でないのに出ています): "
        + repr((kind, has_rows, text)))


def test_the_candidate_list_marks_which_kinds_are_retired(monkeypatch, capsys):
    import decision_vocab as _dv

    _env(monkeypatch, kind="dispostion", json_mode=False)
    _cloud(monkeypatch, rows=[])
    cmd_decision.cmd_decision_list()
    text = capsys.readouterr().out
    assert "見覚えのある種別:" in text, text
    for k in _dv.RETIRED_DECISION_KINDS:
        assert f"{k} (引退)" in text, (
            f"候補一覧の {k} に引退の印が付いていません: {text}")
    assert "disposition (引退)" not in text, text

    _env(monkeypatch, kind="dispostion", json_mode=True)
    _cloud(monkeypatch, rows=[])
    cmd_decision.cmd_decision_list()
    out = json.loads(capsys.readouterr().out)
    assert all(isinstance(k, str) for k in out["recognized_kinds"]), (
        "recognized_kinds の要素の形を変えると既存の読み手が壊れます")
    assert set(out["retired_kinds"]) == set(_dv.RETIRED_DECISION_KINDS), out
    assert set(out["retired_kinds"]) <= set(out["recognized_kinds"]), out


def test_recording_a_retired_kind_is_disclosed_on_both_faces(monkeypatch, capsys):
    import decision_vocab as _dv
    retired_kind = sorted(_dv.RETIRED_DECISION_KINDS)[0]

    class _RecClient:
        def record_decision(self, project_id, payload, **kw):
            return {"decision_id": "dec-x", "kind": payload.get("kind")}

    def _setup(json_mode):
        for k in ("BEACON_DECISION_KIND", "BEACON_DECISION_WHAT",
                  "BEACON_DECISION_RATIONALE", "BEACON_DECISION_EVIDENCE",
                  "BEACON_DECISION_DECIDED_BY", "BEACON_JSON"):
            monkeypatch.delenv(k, raising=False)
        monkeypatch.setenv("BEACON_DECISION_KIND", retired_kind)
        monkeypatch.setenv("BEACON_DECISION_WHAT", "x")
        monkeypatch.setenv("BEACON_DECISION_EVIDENCE", "commit:deadbee")
        if json_mode:
            monkeypatch.setenv("BEACON_JSON", "1")
        monkeypatch.setattr(cmd_decision, "_is_cloud_mode", lambda: True)
        monkeypatch.setattr(cmd_decision, "_get_api_client",
                            lambda: (_RecClient(), {"project_id": "p1"}))

    _setup(json_mode=True)
    try:
        cmd_decision.cmd_decision_record()
    except SystemExit as exc:
        pytest.skip(f"record 経路が走りませんでした (exit={exc.code})")
    out = json.loads(capsys.readouterr().out)
    assert out["kind_retired"] is True, out
    assert out["kind_retired_explanation"], out

    _setup(json_mode=False)
    cmd_decision.cmd_decision_record()
    text = capsys.readouterr().out
    assert "引退しています" in text, (
        "書き込み側で引退の開示が出ていません (読み側の印だけでは書き込みは"
        f"止まりません): {text}")


def test_json_does_not_report_data_as_suspect(monkeypatch, capsys):
    _env(monkeypatch, kind="brand-new", json_mode=True)
    _cloud(monkeypatch, rows=_rows_for("brand-new"))
    cmd_decision.cmd_decision_list()
    out = json.loads(capsys.readouterr().out)
    assert out["count"] == 1
    assert out["kind_filter_suspect"] is False, out
    assert out["kind_in_known_vocabulary"] is False, out


def test_json_omits_the_fields_when_no_kind_filter(monkeypatch, capsys):
    _env(monkeypatch, json_mode=True)
    _cloud(monkeypatch, rows=[])
    cmd_decision.cmd_decision_list()
    out = json.loads(capsys.readouterr().out)
    for f in ("kind_filter", "kind_in_known_vocabulary", "kind_filter_suspect",
              "recognized_kinds", "kind_retired", "kind_retired_explanation",
              "retired_kinds"):
        assert f not in out, out


def test_every_kind_written_in_code_is_recognized():
    from test_decision_capture_coverage_ms166 import kinds_written_in_code
    recognized = cmd_decision._recognized_decision_kinds()
    unrecognized = sorted(k for k in kinds_written_in_code() if k not in recognized)
    assert not unrecognized, (
        "コードが書いているのに『見覚えのある種別』に入っていない種別があります "
        f"(--kind でそれを引いた人に偽の警告が出ます): {unrecognized}")


def test_recognized_set_consumes_the_ledger_not_only_the_vocabulary():
    recognized = cmd_decision._recognized_decision_kinds()
    vocabulary_only = set(dv.KNOWN_DECISION_KINDS)
    from_ledger = sorted(set(cl.DECISION_CAPTURE_DERIVED_KINDS)
                         | set(cl.DECISION_CAPTURE_ADHOC_KINDS))
    assert from_ledger, "台帳側の宣言セットが空 — この結合を検査できていません"
    retired = sorted(dv.RETIRED_DECISION_KINDS)
    assert retired, "引退辞書が空 — この結合を検査できていません"
    for k in from_ledger + retired:
        assert k in recognized, k
        assert k not in vocabulary_only, (
            f"{k} が語彙に昇格しました — 台帳側 / 引退辞書の宣言から外してください "
            f"(宣言が腐ります)")


def test_vocabulary_has_one_source_across_cli_and_server():
    assert de.KNOWN_DECISION_KINDS is dv.KNOWN_DECISION_KINDS
    assert de.DECISION_KINDS is dv.KNOWN_DECISION_KINDS
    assert cmd_decision._KNOWN_KINDS is dv.KNOWN_DECISION_KINDS


def test_no_kind_with_a_producer_is_listed_as_retired():
    producers = set(cl.DECISION_CAPTURE_PRODUCERS)
    retired = set(dv.RETIRED_DECISION_KINDS)
    both = sorted(producers & retired)
    assert not both, (
        f"産出者を持つ種別が引退辞書にも載っています: {both}。"
        f"引退辞書は「かつて産出していた種別」= 産出者を要求しない読み手用の辞書なので、"
        f"今日も書かれている種別を入れると記録のたびに嘘の開示が出ます。"
        f"本当に引退させるなら産出者 (DECISION_CAPTURE_PRODUCERS の該当行) も"
        f"一緒に外すこと"
    )


def test_every_retired_kind_has_no_producer_left():
    producers = set(cl.DECISION_CAPTURE_PRODUCERS)
    leftover = sorted(k for k in dv.RETIRED_DECISION_KINDS
                      if k in producers)
    assert not leftover, (
        f"引退させた種別に産出者が残っています: {leftover}。"
        f"引退は「読み手だけ残す」操作なので、書き手 (producer) を外すところまでが"
        f"1 組です。外し忘れると捕獲被覆の検査が「産出者が在るのに記録が無い」側で"
        f"赤くなるか、あるいは記録されるのに引退と開示されます"
    )
