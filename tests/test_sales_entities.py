from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import core
import sales_entities as se
import occupation


def _fresh():
    return se.build_sales_project("Acme Sales", "close deals")


def test_sales_template_shape():
    data = se.build_sales_project("S", "obj")
    assert data["profession"] == "sales"
    assert data["milestones"] == []
    assert data["opportunities"] == []
    assert data["accounts"] == []


def test_sales_template_seeds_phase_funnels():
    data = _fresh()
    assert [p["name"] for p in data["account_phases"]] == ["未接触", "リード", "未成約顧客", "成約顧客"]
    opp_names = [p["name"] for p in data["opportunity_phases"]]
    assert opp_names == ["商談準備", "提案準備", "先方検討中", "合意済み", "成約", "失注", "不成立"]
    won = se._find_phase_def(data["opportunity_phases"], "成約")
    assert won["terminal"] is True and won["outcome"] == "won"
    prep = se._find_phase_def(data["opportunity_phases"], "商談準備")
    assert prep["allowed_terminals"] == ["不成立"]


def test_sales_template_passes_shared_validator():
    core.validate_project(se.build_sales_project("S", "obj"))


def test_opportunity_phase_frame_seeded_and_configurable():
    data = _fresh()
    assert data["opportunity_phase_frame"] == se.OPPORTUNITY_PHASE_MACRO_FRAME
    frame = se.opportunity_phase_frame(data)
    assert "前進ゲート" in frame and "次のフェーズへ抜けさせる" in frame
    data["opportunity_phase_frame"] = "自社の言葉での前進の定義"
    assert se.opportunity_phase_frame(data) == "自社の言葉での前進の定義"
    data["opportunity_phase_frame"] = ""
    assert se.opportunity_phase_frame(data) == se.OPPORTUNITY_PHASE_MACRO_FRAME
    assert se.opportunity_phase_frame({}) == se.OPPORTUNITY_PHASE_MACRO_FRAME


def test_seed_phases_carry_methodology():
    data = _fresh()
    m = se.opportunity_phase_methodology(data, "商談準備")
    assert m["goal"] and "transition_signal" not in m
    assert "初回面談を実施" in m["activity_template"] and m["default_lead"] == 7
    agree = se.opportunity_phase_methodology(data, "合意済み")
    assert len(agree["activity_template"]) == 2
    assert agree["activity_template"][0].startswith("契約書を送付")
    assert agree["activity_template"][1].startswith("締結を記録")
    kentou = se.opportunity_phase_methodology(data, "先方検討中")
    assert kentou["goal"] == "先方の実行合意を取る" and kentou["default_lead"] == 14


def test_account_add_defaults_to_first_phase():
    data = _fresh()
    a1 = se.account_add(data, "Globex", created_at="T0")
    assert a1 == "acc-1"
    acc = se.find_account(data, a1)
    assert acc["phase"] == "未接触"
    assert acc["phase_history"] == [{"phase": "未接触", "at": "T0", "note": "initial"}]


def test_account_name_required():
    data = _fresh()
    with pytest.raises(ValueError):
        se.account_add(data, "   ")


def test_account_transcript_source_declare_read_and_validate():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    assert se.get_account_transcript_source(data, acc) is None
    se.set_account_transcript_source(data, acc, "drive_folder",
                                     folder_id="  1AbC  ", naming="議事録_")
    assert se.get_account_transcript_source(data, acc) == {
        "type": "drive_folder", "folder_id": "1AbC", "naming": "議事録_"}
    se.set_account_transcript_source(data, acc, "meet_calendar")
    assert se.get_account_transcript_source(data, acc) == {"type": "meet_calendar"}
    with pytest.raises(ValueError):
        se.set_account_transcript_source(data, acc, "dropbox")
    with pytest.raises(ValueError):
        se.set_account_transcript_source(data, "acc-99", "manual")


def test_transcript_source_blank_type_no_longer_silently_clears():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    se.set_account_transcript_source(data, acc, "meet_calendar")
    for blank in ("", "   "):
        with pytest.raises(ValueError):
            se.set_account_transcript_source(data, acc, blank)
    assert se.get_account_transcript_source(data, acc) == {"type": "meet_calendar"}


def test_transcript_source_explicit_clear():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    se.set_account_transcript_source(data, acc, "manual")
    se.set_account_transcript_source(data, acc, "", clear=True)
    assert "transcript_source" not in se.find_account(data, acc)
    assert se.get_account_transcript_source(data, acc) is None


def test_transcript_source_drive_folder_requires_folder_id():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    with pytest.raises(ValueError):
        se.set_account_transcript_source(data, acc, "drive_folder")
    with pytest.raises(ValueError):
        se.set_account_transcript_source(data, acc, "drive_folder", folder_id="  ")
    se.set_account_transcript_source(data, acc, "drive_folder", folder_id="F1")
    assert se.get_account_transcript_source(data, acc)["folder_id"] == "F1"


def test_transcript_source_type_list_matches_skill_doc_no_drift():
    import re
    from pathlib import Path
    md = (Path(__file__).parent.parent / "skills"
          / "beacon-sales-meeting-wrap.md").read_text(encoding="utf-8")
    m = re.search(r"`type`\s*\(([^)]*)\)", md)
    assert m is not None, "skill md に `type` (...) の type 列挙が見つからない (doc drift)"
    md_types = set(re.findall(r"`(\w+)`", m.group(1)))
    assert md_types == set(se.VALID_TRANSCRIPT_SOURCE_TYPES)


def test_transcript_source_clear_rejects_coexisting_value():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    se.set_account_transcript_source(data, acc, "meet_calendar")
    for kw in (dict(source_type="drive_folder", folder_id="F"),
               dict(source_type="manual"),
               dict(source_type="", folder_id="F"),
               dict(source_type="", tool="tl;dv")):
        with pytest.raises(ValueError):
            se.set_account_transcript_source(data, acc, clear=True, **kw)
    assert se.get_account_transcript_source(data, acc) == {"type": "meet_calendar"}
    se.set_account_transcript_source(data, acc, "", clear=True)
    assert se.get_account_transcript_source(data, acc) is None


def test_transcript_source_external_requires_tool():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    with pytest.raises(ValueError):
        se.set_account_transcript_source(data, acc, "external")
    with pytest.raises(ValueError):
        se.set_account_transcript_source(data, acc, "external", naming="rec_")
    se.set_account_transcript_source(data, acc, "external", tool="tl;dv")
    assert se.get_account_transcript_source(data, acc) == {"type": "external", "tool": "tl;dv"}


def test_account_add_created_at_defaults_when_omitted():
    data = _fresh()
    aid = se.account_add(data, "Globex")
    acc = se.find_account(data, aid)
    assert acc["created_at"]
    assert acc["phase_history"][0]["at"] == acc["created_at"]


def test_opportunity_add_created_at_defaults_when_omitted():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    opp = se.find_opportunity(data, oid)
    assert opp["created_at"]


def test_account_phase_transition_is_append_only():
    data = _fresh()
    acc = se.account_add(data, "Globex", created_at="T0")
    se.phase_set(data, acc, "未成約顧客", at="T1")
    se.phase_set(data, acc, "成約顧客", at="T2")
    a = se.find_account(data, acc)
    assert a["phase"] == "成約顧客"
    assert [h["phase"] for h in a["phase_history"]] == ["未接触", "未成約顧客", "成約顧客"]


def test_contact_nested_under_account():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    se.contact_add(data, acc, "Alice", role="CTO", email="a@globex.com",
                   phone="03-1234-5678")
    contacts = se.find_account(data, acc)["contacts"]
    assert contacts == [{"name": "Alice", "role": "CTO", "email": "a@globex.com",
                         "phone": "03-1234-5678"}]


def test_contact_unknown_account():
    data = _fresh()
    with pytest.raises(ValueError):
        se.contact_add(data, "acc-99", "Alice")


def test_opportunity_add_defaults_to_funnel_entry():
    data = _fresh()
    opp = se.opportunity_add(data, "Big deal", created_at="T0")
    assert opp == "opp-1"
    o = se.find_opportunity(data, opp)
    assert o["phase"] == "商談準備"
    assert o["status"] == "open"
    g = se.current_gate(data, opp)
    assert g is not None and g["phase"] == "商談準備" and g["status"] == se.GATE_OPEN


def test_opportunity_reference_to_account_validated():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    opp = se.opportunity_add(data, "Deal", account_id=acc)
    assert se.find_opportunity(data, opp)["account_id"] == acc


def test_opportunity_reference_unknown_account_rejected():
    data = _fresh()
    with pytest.raises(ValueError):
        se.opportunity_add(data, "Deal", account_id="acc-42")


def test_opportunity_rejects_bad_ball():
    data = _fresh()
    with pytest.raises(ValueError):
        se.opportunity_add(data, "Deal", who_has_the_ball="nobody")


def test_opportunity_phase_advance_history_on_gates():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal", created_at="T0")
    se.advance_transition(data, opp, at="T1")
    se.advance_transition(data, opp, at="T2")
    o = se.find_opportunity(data, opp)
    assert o["phase"] == "先方検討中"
    assert "phase_history" not in o and "transition_date" not in o
    assert [g["phase"] for g in se.phase_change_history(data, opp)] == ["商談準備", "提案準備"]
    assert se.current_gate(data, opp)["phase"] == "先方検討中"


def test_terminal_phase_mirrors_outcome_status():
    data = _fresh()
    for phase, expected in [("成約", "won"), ("失注", "lost"), ("不成立", "abandoned")]:
        opp = se.opportunity_add(data, f"Deal-{phase}")
        se.phase_set(data, opp, phase, at="T9")
        assert se.find_opportunity(data, opp)["status"] == expected


def test_phase_set_unknown_target_prefix():
    data = _fresh()
    with pytest.raises(ValueError):
        se.phase_set(data, "xyz-1", "成約")


def test_phase_set_unknown_opportunity():
    data = _fresh()
    with pytest.raises(ValueError):
        se.phase_set(data, "opp-9", "成約")


def test_no_warning_for_valid_terminal_from_proposal():
    data = _fresh()
    assert se.opportunity_phase_warnings(data, "提案準備", "成約") == []
    assert se.opportunity_phase_warnings(data, "合意済み", "失注") == []


def test_warning_when_terminal_violates_stage_rule():
    data = _fresh()
    warns = se.opportunity_phase_warnings(data, "商談準備", "成約")
    assert warns and "不成立" in warns[0]


def test_warning_for_unknown_phase_name():
    data = _fresh()
    warns = se.opportunity_phase_warnings(data, "商談準備", "存在しない段階")
    assert warns and "語彙" in warns[0]


def test_warnings_do_not_block_declaration():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    se.phase_set(data, opp, "成約", at="T1")
    assert se.find_opportunity(data, opp)["phase"] == "成約"


def test_account_phase_warning_unknown():
    data = _fresh()
    warns = se.account_phase_warnings(data, "存在しない")
    assert warns and "語彙" in warns[0]
    assert se.account_phase_warnings(data, "成約顧客") == []


def test_activity_add_under_opportunity():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    act = se.activity_add(data, opp, "send proposal", deadline="2026-08-01")
    assert act == "act-1"
    activities = se.find_opportunity(data, opp)["activities"]
    assert activities[0]["description"] == "send proposal"
    assert activities[0]["status"] == "todo"


def test_activity_ids_are_global_across_opportunities():
    data = _fresh()
    o1 = se.opportunity_add(data, "D1")
    o2 = se.opportunity_add(data, "D2")
    assert se.activity_add(data, o1, "call") == "act-1"
    assert se.activity_add(data, o2, "email") == "act-2"


def test_activity_unknown_opportunity():
    data = _fresh()
    with pytest.raises(ValueError):
        se.activity_add(data, "opp-9", "call")


def test_opportunity_cancel_soft_keeps_record_and_children():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    se.activity_add(data, opp, "call")
    se.opportunity_cancel(data, opp, reason="重複起票")
    rec = se.find_opportunity(data, opp)
    assert rec is not None
    assert rec["status"] == se.work_base.CANCELLED_STATUS
    assert rec["meta"]["cancel_reason"] == "重複起票"
    assert rec["meta"].get("cancelled_by")
    assert rec["meta"].get("cancelled_at")
    assert rec["activities"]
    assert opp not in [o["id"] for o in se.live_opportunities(data)]
    assert opp in [o["id"] for o in data["opportunities"]]


def test_opportunity_cancel_closes_open_gate():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    assert se.current_gate(data, opp) is not None
    se.opportunity_cancel(data, opp, reason="t")
    assert se.current_gate(data, opp) is None


def test_opportunity_cancel_unknown():
    data = _fresh()
    with pytest.raises(ValueError):
        se.opportunity_cancel(data, "opp-9")


def test_account_cancel_unreferenced():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    orphaned = se.account_cancel(data, acc, reason="重複")
    assert orphaned == []
    rec = se.find_account(data, acc)
    assert rec is not None
    assert rec["status"] == se.work_base.CANCELLED_STATUS


def test_account_cancel_referenced_refused_without_force():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    se.opportunity_add(data, "Deal", account_id=acc)
    with pytest.raises(ValueError):
        se.account_cancel(data, acc)
    assert se.find_account(data, acc).get("status") != se.work_base.CANCELLED_STATUS


def test_account_cancel_force_orphans_opportunities():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    opp = se.opportunity_add(data, "Deal", account_id=acc)
    orphaned = se.account_cancel(data, acc, force=True, reason="t")
    assert orphaned == [opp]
    assert se.find_account(data, acc)["status"] == se.work_base.CANCELLED_STATUS
    assert se.find_opportunity(data, opp)["account_id"] is None
    assert se.find_opportunity(data, opp)["status"] != se.work_base.CANCELLED_STATUS


def test_account_cancel_referenced_by_cancelled_opp_allowed():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    opp = se.opportunity_add(data, "Deal", account_id=acc)
    se.opportunity_cancel(data, opp, reason="t")
    orphaned = se.account_cancel(data, acc, reason="t")
    assert orphaned == []


def test_account_cancel_unknown():
    data = _fresh()
    with pytest.raises(ValueError):
        se.account_cancel(data, "acc-9")


def test_send_identity_default_empty():
    assert se.get_send_identity(_fresh()) == ""


def test_send_identity_set_and_get():
    data = _fresh()
    se.set_send_identity(data, "sales@corp.example")
    assert se.get_send_identity(data) == "sales@corp.example"


def test_send_identity_set_requires_value():
    data = _fresh()
    with pytest.raises(ValueError):
        se.set_send_identity(data, "   ")


def test_check_send_from_no_pin_blocks():
    ok, msg = se.check_send_from(_fresh(), "anyone@corp.example")
    assert ok is False and "台帳が空" in msg
    data = _fresh()
    se.add_send_account(data, "会社", "sales@corp.example")
    ok, msg = se.check_send_from(data, "anyone@corp.example")
    assert ok is False and "未設定" in msg


def _legacy_pin(data, pinned: str):
    se.add_send_account(data, "別アカウント", "other@corp.example")
    se.set_send_identity(data, pinned)


def test_check_send_from_empty_from_blocks():
    data = _fresh()
    _legacy_pin(data, "sales@corp.example")
    ok, msg = se.check_send_from(data, "")
    assert ok is False and "空" in msg


def test_check_send_from_match_ok():
    data = _fresh()
    _legacy_pin(data, "Sales@Corp.Example")
    ok, _ = se.check_send_from(data, "sales@corp.example")
    assert ok is True


def test_check_send_from_mismatch_blocks():
    data = _fresh()
    _legacy_pin(data, "sales@corp.example")
    ok, msg = se.check_send_from(data, "personal@gmail.example")
    assert ok is False and "取り違え" in msg


def _with_ledger():
    data = _fresh()
    se.add_send_account(data, "会社", "sales@corp.example", routes={
        "gmail": {"namespace": "mcp__gmail"},
        "calendar": {"namespace": "mcp__google-calendar", "alias": "work"},
        "drive": {"namespace": "mcp__google-drive", "alias": "work"},
    })
    se.add_send_account(data, "個人", "me@gmail.example", routes={
        "calendar": {"namespace": "mcp__google-calendar-personal", "alias": "personal"},
    })
    se.set_send_identity(data, "会社")
    return data


def test_ledger_default_empty():
    assert se.list_send_accounts(_fresh()) == []


def test_ledger_add_and_get_by_label_and_email():
    data = _with_ledger()
    assert len(se.list_send_accounts(data)) == 2
    assert se.get_send_account(data, "会社")["email"] == "sales@corp.example"
    assert se.get_send_account(data, "ME@GMAIL.EXAMPLE")["label"] == "個人"
    assert se.get_send_account(data, "missing") is None


def test_ledger_add_requires_label_and_email():
    data = _fresh()
    with pytest.raises(ValueError):
        se.add_send_account(data, "", "x@y.z")
    with pytest.raises(ValueError):
        se.add_send_account(data, "会社", "  ")


def test_ledger_add_is_idempotent_on_label():
    data = _fresh()
    se.add_send_account(data, "会社", "old@corp.example")
    se.add_send_account(data, "会社", "new@corp.example",
                        routes={"gmail": {"namespace": "mcp__gmail"}})
    assert len(se.list_send_accounts(data)) == 1
    assert se.get_send_account(data, "会社")["email"] == "new@corp.example"


def test_resolve_route_default_label():
    data = _with_ledger()
    r = se.resolve_route(data, "calendar")
    assert r["namespace"] == "mcp__google-calendar" and r["alias"] == "work"
    assert r["label"] == "会社" and r["email"] == "sales@corp.example"


def test_resolve_route_explicit_label_switch():
    data = _with_ledger()
    r = se.resolve_route(data, "calendar", "個人")
    assert r["namespace"] == "mcp__google-calendar-personal"
    assert r["alias"] == "personal"


def test_resolve_route_gmail_has_no_alias():
    data = _with_ledger()
    r = se.resolve_route(data, "gmail", "会社")
    assert r["namespace"] == "mcp__gmail" and r["alias"] is None


def test_resolve_route_missing_service_returns_none():
    data = _with_ledger()
    assert se.resolve_route(data, "drive", "個人") is None


def test_resolve_route_unknown_account_returns_none():
    data = _with_ledger()
    assert se.resolve_route(data, "gmail", "存在しない") is None


def test_gmail_permalink_happy_strips_brackets_and_encodes():
    url = se.build_gmail_permalink("sales@corp.example", "<abc.123@mail.gmail.com>")
    assert url == ("https://mail.google.com/mail/u/sales@corp.example/#search/"
                   "rfc822msgid%3Aabc.123%40mail.gmail.com")


def test_gmail_permalink_empty_from_raises_wiring_bug():
    with pytest.raises(se.PermalinkIdentityMissing):
        se.build_gmail_permalink("", "<abc@x>")
    with pytest.raises(se.PermalinkIdentityMissing):
        se.build_gmail_permalink("   ", "<abc@x>")


def test_gmail_permalink_empty_message_id_returns_empty():
    assert se.build_gmail_permalink("me@x.example", "") == ""
    assert se.build_gmail_permalink("me@x.example", "  <>  ") == ""


def test_gmail_permalink_threadid_without_at_returns_empty():
    assert se.build_gmail_permalink("me@x.example", "1899abcdef0123") == ""


def test_gmail_permalink_encodes_special_chars():
    url = se.build_gmail_permalink("a@b.example", "id+with/special@h.example")
    assert url.startswith("https://mail.google.com/mail/u/a@b.example/#search/")
    assert "rfc822msgid%3A" in url
    assert "%2F" in url
    assert "%2B" in url


def test_send_account_signature_set_and_resolve():
    data = _with_ledger()
    assert se.resolve_route(data, "gmail", "会社")["signature"] == ""
    a = se.set_account_signature(data, "会社", "  ── 営業部 太郎\ncorp.example  ")
    assert a["signature"] == "── 営業部 太郎\ncorp.example"
    assert se.resolve_route(data, "gmail", "会社")["signature"] == "── 営業部 太郎\ncorp.example"
    assert se.resolve_route(data, "calendar", "個人")["signature"] == ""
    with pytest.raises(ValueError):
        se.set_account_signature(data, "存在しない", "x")


def test_send_account_signature_blank_no_longer_silently_clears():
    data = _with_ledger()
    se.set_account_signature(data, "会社", "既存署名")
    for blank in ("", "   ", "\n"):
        with pytest.raises(ValueError):
            se.set_account_signature(data, "会社", blank)
    assert se.get_send_account(data, "会社")["signature"] == "既存署名"


def test_send_account_signature_explicit_clear():
    data = _with_ledger()
    se.set_account_signature(data, "会社", "署名A")
    se.set_account_signature(data, "会社", "", clear=True)
    assert "signature" not in se.get_send_account(data, "会社")
    assert se.resolve_route(data, "gmail", "会社")["signature"] == ""


def test_send_account_signature_clear_rejects_coexisting_value():
    data = _with_ledger()
    se.set_account_signature(data, "会社", "既存")
    with pytest.raises(ValueError):
        se.set_account_signature(data, "会社", "新しい署名", clear=True)
    assert se.get_send_account(data, "会社")["signature"] == "既存"


def test_resolve_route_slack_namespace_only():
    data = _fresh()
    se.add_send_account(data, "会社", "sales@corp.example",
                        routes={"slack": {"namespace": "slack-ga"}})
    se.set_send_identity(data, "会社")
    r = se.resolve_route(data, "slack")
    assert r["namespace"] == "slack-ga" and r["alias"] is None


def test_resolve_route_rejects_unknown_service():
    with pytest.raises(ValueError):
        se.resolve_route(_with_ledger(), "teams")


def test_set_account_route_updates_in_place():
    data = _with_ledger()
    se.set_account_route(data, "個人", "gmail", "mcp__gmail_personal")
    r = se.resolve_route(data, "gmail", "個人")
    assert r["namespace"] == "mcp__gmail_personal"


def test_set_account_route_unknown_account_raises():
    with pytest.raises(ValueError):
        se.set_account_route(_fresh(), "会社", "gmail", "mcp__gmail")


def test_clean_routes_drops_unknown_service_and_empty_ns():
    data = _fresh()
    se.add_send_account(data, "会社", "a@b.c", routes={
        "gmail": {"namespace": "mcp__gmail"},
        "teams": {"namespace": "mcp__teams"},
        "drive": {"namespace": ""},
    })
    routes = se.get_send_account(data, "会社")["routes"]
    assert set(routes.keys()) == {"gmail"}


def test_remove_send_account():
    data = _with_ledger()
    se.remove_send_account(data, "個人")
    assert se.get_send_account(data, "個人") is None
    with pytest.raises(ValueError):
        se.remove_send_account(data, "個人")


def test_check_send_from_ledger_match_by_email():
    data = _with_ledger()
    ok, msg = se.check_send_from(data, "sales@corp.example")
    assert ok is True and "会社" in msg


def test_check_send_from_ledger_label_switch_match():
    data = _with_ledger()
    ok, _ = se.check_send_from(data, "me@gmail.example", label="個人")
    assert ok is True


def test_check_send_from_ledger_mismatch_blocks():
    data = _with_ledger()
    ok, msg = se.check_send_from(data, "me@gmail.example")
    assert ok is False and "取り違え" in msg


def test_phase_methodology_defaults_for_bare_phase():
    m = se.phase_methodology({"name": "商談準備"})
    assert m["goal"] == ""
    assert m["activity_template"] == []
    assert "transition_signal" not in m
    assert m["on_fail"] is None
    assert m["default_lead"] is None


def test_phase_methodology_defaults_for_none():
    m = se.phase_methodology(None)
    assert m == {"goal": "", "activity_template": [], "on_fail": None,
                 "default_lead": None}


def test_phase_methodology_reads_configured_fields():
    pdef = {
        "name": "提案準備", "terminal": False, "allowed_terminals": ["成約", "失注"],
        "goal": "提案内容に合意をとる",
        "activity_template": ["提案書ドラフト", "見積提示"],
        "on_fail": {"terminals": ["失注"], "retry": True},
        "default_lead": 7,
    }
    m = se.phase_methodology(pdef)
    assert m["goal"] == "提案内容に合意をとる"
    assert m["activity_template"] == ["提案書ドラフト", "見積提示"]
    assert "transition_signal" not in m
    assert m["on_fail"] == {"terminals": ["失注"], "retry": True}
    assert m["default_lead"] == 7


def test_phase_default_lead_coerces_and_guards():
    assert se.phase_default_lead({"default_lead": "5"}) == 5
    assert se.phase_default_lead({"default_lead": "oops"}) is None
    assert se.phase_default_lead({}) is None


def test_phase_on_fail_ignores_non_dict():
    assert se.phase_on_fail({"on_fail": "nope"}) is None
    assert se.phase_on_fail({"on_fail": {"retry": True}}) == {"retry": True}


def test_opportunity_phase_methodology_by_name():
    data = _fresh()
    prep = se._find_phase_def(data["opportunity_phases"], "商談準備")
    prep["goal"] = "面談を確定する"
    prep["default_lead"] = 3
    m = se.opportunity_phase_methodology(data, "商談準備")
    assert m["goal"] == "面談を確定する" and m["default_lead"] == 3
    assert se.opportunity_phase_methodology(data, "無い")["goal"] == ""


def test_opportunity_phase_is_terminal():
    data = _fresh()
    assert se.opportunity_phase_is_terminal(data, "成約") is True
    assert se.opportunity_phase_is_terminal(data, "商談準備") is False
    assert se.opportunity_phase_is_terminal(data, "未知") is False


def test_opportunity_add_defaults_transition_date_empty():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal", created_at="T0")
    assert se.get_transition_date(data, opp) == ""
    assert se.needs_transition_date(data, opp) is True


def test_opportunity_add_with_transition_date_seeds_gate():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal", transition_date="2026-08-01", created_at="T0")
    assert se.get_transition_date(data, opp) == "2026-08-01"
    assert se.current_gate(data, opp)["transition_date"] == "2026-08-01"


def test_set_and_get_transition_date_is_append_only_on_gate():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal", created_at="T0")
    se.set_transition_date(data, opp, "2026-08-01", note="面談日", at="T1")
    se.set_transition_date(data, opp, "2026-08-10", note="reschedule", at="T2")
    assert se.get_transition_date(data, opp) == "2026-08-10"
    g = se.current_gate(data, opp)
    dates = [h["transition_date"] for h in g["history"]
             if h.get("action") == "transition-date"]
    assert dates == ["2026-08-01", "2026-08-10"]


def test_set_transition_date_clear_is_logged_on_gate():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal", transition_date="2026-08-01", created_at="T0")
    rec = se.set_transition_date(data, opp, "", note="cleared", at="T1")
    assert rec["transition_date"] == ""
    assert se.get_transition_date(data, opp) == ""
    last = se.current_gate(data, opp)["history"][-1]
    assert last["action"] == "transition-date" and last["note"] == "cleared"


def test_transition_date_unknown_opportunity():
    data = _fresh()
    with pytest.raises(ValueError):
        se.set_transition_date(data, "opp-9", "2026-08-01")
    with pytest.raises(ValueError):
        se.get_transition_date(data, "opp-9")


def test_transition_date_rejects_non_opportunity_target():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    with pytest.raises(ValueError):
        se.set_transition_date(data, acc, "2026-08-01")


def test_needs_transition_date_true_when_unset_in_stage():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal", created_at="T0")
    assert se.needs_transition_date(data, opp) is True


def test_needs_transition_date_false_once_set():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal", created_at="T0")
    se.set_transition_date(data, opp, "2026-08-01", at="T1")
    assert se.needs_transition_date(data, opp) is False


def test_needs_transition_date_false_in_terminal_phase():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal", created_at="T0")
    se.terminal_transition(data, opp, "不成立", at="T1")
    assert se.needs_transition_date(data, opp) is False


def test_needs_transition_date_false_for_unknown_or_account():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    assert se.needs_transition_date(data, acc) is False
    assert se.needs_transition_date(data, "opp-99") is False


def _opp_in_stage(data, stage="商談準備", date=""):
    opp = se.opportunity_add(data, "Deal", phase=stage, transition_date=date, created_at="T0")
    return opp


def test_transition_status_unset_and_scheduled():
    data = _fresh()
    opp = _opp_in_stage(data)
    assert se.transition_status(data, opp, "2026-08-01") == se.TRANSITION_UNSET
    se.set_transition_date(data, opp, "2026-08-10", at="T1")
    assert se.transition_status(data, opp, "2026-08-01") == se.TRANSITION_SCHEDULED


def test_transition_status_due_and_overdue():
    data = _fresh()
    opp = _opp_in_stage(data, date="2026-08-01")
    assert se.transition_status(data, opp, "2026-08-01") == se.TRANSITION_DUE
    assert se.transition_status(data, opp, "2026-08-02") == se.TRANSITION_OVERDUE
    assert se.transition_status(data, opp, "2026-07-31") == se.TRANSITION_SCHEDULED


def test_transition_status_settled_in_terminal_regardless_of_date():
    data = _fresh()
    opp = _opp_in_stage(data, date="2026-08-01")
    se.phase_set(data, opp, "不成立", at="T1")
    assert se.transition_status(data, opp, "2027-01-01") == se.TRANSITION_SETTLED


def test_next_opportunity_phase_order_and_end():
    data = _fresh()
    assert se.next_opportunity_phase(data, "商談準備") == "提案準備"
    assert se.next_opportunity_phase(data, "先方検討中") == "合意済み"
    assert se.next_opportunity_phase(data, "合意済み") is None
    assert se.next_opportunity_phase(data, "成約") is None
    assert se.next_opportunity_phase(data, "未知") is None


def test_advance_moves_phase_and_clears_date_when_none_given():
    data = _fresh()
    opp = _opp_in_stage(data, date="2026-08-01")
    res = se.advance_transition(data, opp, at="T1")
    assert res["phase"] == "提案準備"
    o = se.find_opportunity(data, opp)
    assert o["phase"] == "提案準備"
    assert se.get_transition_date(data, opp) == ""
    assert se.needs_transition_date(data, opp) is True
    assert [g["outcome"] for g in se.phase_change_history(data, opp)] == ["advance"]


def test_advance_sets_next_date_when_given():
    data = _fresh()
    opp = _opp_in_stage(data, date="2026-08-01")
    se.advance_transition(data, opp, next_transition_date="2026-09-01", at="T1")
    assert se.get_transition_date(data, opp) == "2026-09-01"


def test_advance_from_last_stage_raises():
    data = _fresh()
    opp = _opp_in_stage(data, stage="合意済み", date="2026-08-01")
    with pytest.raises(ValueError):
        se.advance_transition(data, opp, at="T1")


def test_retry_keeps_phase_new_date_and_requires_date():
    data = _fresh()
    opp = _opp_in_stage(data, date="2026-08-01")
    se.retry_transition(data, opp, "2026-08-20", note="粘る", at="T1")
    o = se.find_opportunity(data, opp)
    assert o["phase"] == "商談準備"
    assert se.get_transition_date(data, opp) == "2026-08-20"
    assert [g["outcome"] for g in se.gate_history(data, opp)] == ["retry"]
    assert se.phase_change_history(data, opp) == []
    with pytest.raises(ValueError):
        se.retry_transition(data, opp, "", at="T2")


def test_allowed_terminals_for_current_phase():
    data = _fresh()
    opp = _opp_in_stage(data, stage="提案準備")
    assert se.allowed_terminals_for(data, opp) == ["成約", "失注"]


def test_terminal_transition_settles_and_clears_date():
    data = _fresh()
    opp = _opp_in_stage(data, stage="提案準備", date="2026-08-01")
    se.terminal_transition(data, opp, "失注", at="T1")
    o = se.find_opportunity(data, opp)
    assert o["phase"] == "失注" and o["status"] == "lost"
    assert se.get_transition_date(data, opp) == ""
    assert se.current_gate(data, opp) is None
    assert se.transition_status(data, opp, "2026-08-02") == se.TRANSITION_SETTLED
    last = se.gate_history(data, opp)[-1]
    assert last["outcome"] == "terminal" and last["phase"] == "提案準備"


def test_terminal_transition_rejects_non_terminal_phase():
    data = _fresh()
    opp = _opp_in_stage(data, stage="提案準備")
    with pytest.raises(ValueError):
        se.terminal_transition(data, opp, "先方検討中")


def test_build_seeds_acquisitions_collection():
    data = se.build_sales_project("S", "obj")
    assert data["acquisitions"] == []


def test_acquisition_add_uses_standard_lifecycle_and_prose_goal():
    data = _fresh()
    acq = se.acquisition_add(data, "Xアカウント整備",
                             description="20社アタック→5社アポ")
    rec = se.find_acquisition(data, acq)
    assert rec["status"] == "todo"
    assert rec["label"] == "Xアカウント整備"
    assert rec["description"] == "20社アタック→5社アポ"
    assert "phase" not in rec and "goal_amount" not in rec


def test_acquisition_status_transitions_and_rejects_unknown():
    data = _fresh()
    acq = se.acquisition_add(data, "資料整備")
    se.acquisition_set_status(data, acq, "in_progress")
    assert se.find_acquisition(data, acq)["status"] == "in_progress"
    se.acquisition_set_status(data, acq, "done", at="T9", reason="t")
    done = se.find_acquisition(data, acq)
    assert done["status"] == "done" and done.get("done_at") == "T9"
    with pytest.raises(ValueError):
        se.acquisition_set_status(data, acq, "成約")


def test_acquisition_projects_as_separate_lane():
    data = _fresh()
    se.opportunity_add(data, "Acme商談")
    acq = se.acquisition_add(data, "リスト精査", description="候補20社")
    kinds = {t["kind"] for t in se.project_targets(data)}
    assert kinds == {"opportunity", "acquisition"}
    a = next(t for t in se.project_targets(data) if t["kind"] == "acquisition")
    assert a["id"] == acq and a["status"] == "todo"
    assert a["detail"] == {"description": "候補20社"}


def test_fold_auto_closes_evidence_linked_and_surfaces_the_rest():
    data = _fresh()
    acc = se.account_add(data, "Acme")
    opp = se.opportunity_add(data, "Deal", account_id=acc, phase="商談準備")
    a_done = se.activity_add(data, opp, "初回面談を実施")
    a_open = se.activity_add(data, opp, "余計な準備")
    se.communication_add(data, a_done, "面談の議事録",
                         direction="inbound", channel="meeting")
    res = se.advance_transition(data, opp, at="T1")
    fold = res["fold"]
    assert fold["auto_done"] == [a_done]
    _, done_act = se.find_activity(data, a_done)
    assert done_act["status"] == "done"
    assert [d["id"] for d in fold["needs_decision"]] == [a_open]
    _, open_act = se.find_activity(data, a_open)
    assert open_act["status"] == "todo"


def test_fold_only_touches_the_leaving_phase():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal", phase="商談準備")
    a_prev = se.activity_add(data, opp, "旧フェーズの活動")
    se.communication_add(data, a_prev, "証跡", direction="outbound", channel="email")
    se.advance_transition(data, opp, at="T1")
    a_new = se.activity_add(data, opp, "新フェーズの活動")
    se.communication_add(data, a_new, "証跡2", direction="outbound", channel="email")
    res = se.advance_transition(data, opp, at="T2")
    assert a_new in res["fold"]["auto_done"]
    _, prev = se.find_activity(data, a_prev)
    assert prev["status"] == "done"


def test_suggest_transition_date_from_default_lead():
    data = _fresh()
    prep = se._find_phase_def(data["opportunity_phases"], "提案準備")
    prep["default_lead"] = 7
    assert se.suggest_transition_date(data, "提案準備", "2026-08-01") == "2026-08-08"
    se._find_phase_def(data["opportunity_phases"], "商談準備")["default_lead"] = None
    assert se.suggest_transition_date(data, "商談準備", "2026-08-01") is None
    assert se.suggest_transition_date(data, "提案準備", "nope") is None


def test_opportunities_awaiting_judgement_scan_and_sort():
    data = _fresh()
    a = se.opportunity_add(data, "A", transition_date="2026-08-05", created_at="T0")
    b = se.opportunity_add(data, "B", transition_date="2026-08-01", created_at="T0")
    c = se.opportunity_add(data, "C", transition_date="2026-08-03", created_at="T0")
    se.opportunity_add(data, "D", created_at="T0")
    rows = se.opportunities_awaiting_judgement(data, "2026-08-03")
    assert [r["id"] for r in rows] == [b, c]
    assert rows[0]["transition_status"] == se.TRANSITION_OVERDUE
    assert rows[1]["transition_status"] == se.TRANSITION_DUE


def test_overdue_persists_until_judged():
    data = _fresh()
    opp = _opp_in_stage(data, date="2026-08-01")
    assert se.transition_status(data, opp, "2026-08-10") == se.TRANSITION_OVERDUE
    se.retry_transition(data, opp, "2026-08-20", at="T1")
    assert se.transition_status(data, opp, "2026-08-10") == se.TRANSITION_SCHEDULED


def _with_anchor(data, phase="提案準備", anchors=None):
    pdef = se._find_phase_def(data["opportunity_phases"], phase)
    pdef["activity_template"] = anchors if anchors is not None else ["提案書を作成する"]


def test_advance_instantiates_next_phase_anchor_activities():
    data = _fresh()
    _with_anchor(data, "提案準備", ["提案書を作成する", "見積を用意する"])
    opp = se.opportunity_add(data, "Deal", phase="商談準備", transition_date="2026-08-01", created_at="T0")
    res = se.advance_transition(data, opp, at="T1")
    assert res["phase"] == "提案準備"
    acts = se.find_opportunity(data, opp)["activities"]
    assert [a["description"] for a in acts] == ["提案書を作成する", "見積を用意する"]
    assert all(a["source"] == "template-anchor" and a["status"] == "todo" for a in acts)
    assert res["activities"] == [a["id"] for a in acts]


def test_advance_into_phase_without_template_creates_nothing():
    data = _fresh()
    se._find_phase_def(data["opportunity_phases"], "提案準備")["activity_template"] = []
    opp = se.opportunity_add(data, "Deal", phase="商談準備", transition_date="2026-08-01", created_at="T0")
    se.advance_transition(data, opp, at="T1")
    assert se.find_opportunity(data, opp)["activities"] == []


def test_instantiate_phase_activities_is_idempotent_by_description():
    data = _fresh()
    _with_anchor(data, "商談準備", ["面談を打診する"])
    opp = se.opportunity_add(data, "Deal", phase="商談準備", created_at="T0")
    first = se.instantiate_phase_activities(data, opp, at="T1")
    second = se.instantiate_phase_activities(data, opp, at="T2")
    assert len(first) == 1 and second == []
    assert len(se.find_opportunity(data, opp)["activities"]) == 1


def test_instantiate_skips_anchor_matching_existing_but_readds_if_done():
    data = _fresh()
    _with_anchor(data, "商談準備", ["面談を打診する"])
    opp = se.opportunity_add(data, "Deal", phase="商談準備", created_at="T0")
    aid = se.instantiate_phase_activities(data, opp, at="T1")[0]
    se.find_opportunity(data, opp)["activities"][0]["status"] = "done"
    again = se.instantiate_phase_activities(data, opp, at="T2")
    assert len(again) == 1 and again[0] != aid


def test_activity_add_records_source():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal", created_at="T0")
    a = se.activity_add(data, opp, "手動タスク", source="ai", created_at="T1")
    act = se.find_opportunity(data, opp)["activities"][0]
    assert act["source"] == "ai"


def test_temporal_status_pure_generic():
    assert se.temporal_status("", "2026-08-01") == se.TRANSITION_UNSET
    assert se.temporal_status("2026-08-01", "2026-08-01") == se.TRANSITION_DUE
    assert se.temporal_status("2026-07-30", "2026-08-01") == se.TRANSITION_OVERDUE
    assert se.temporal_status("2026-08-10", "2026-08-01") == se.TRANSITION_SCHEDULED
    assert se.temporal_status("2020-01-01", "2026-08-01", settled=True) == se.TRANSITION_SETTLED


def test_scan_overdue_generic_over_arbitrary_items():
    items = [
        {"k": "A", "date": "2026-08-05", "done": False},
        {"k": "B", "date": "2026-08-01", "done": False},
        {"k": "C", "date": "2026-08-03", "done": False},
        {"k": "D", "date": "", "done": False},
        {"k": "E", "date": "2026-07-01", "done": True},
    ]
    pairs = se.scan_overdue(items, lambda it: it["date"], lambda it: it["done"], "2026-08-03")
    assert [it["k"] for it, _ in pairs] == ["B", "C"]
    assert pairs[0][1] == se.TRANSITION_OVERDUE and pairs[1][1] == se.TRANSITION_DUE


def test_transition_status_still_matches_after_refactor():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal", phase="商談準備", transition_date="2026-08-01", created_at="T0")
    assert se.transition_status(data, opp, "2026-08-02") == se.TRANSITION_OVERDUE
    se.phase_set(data, opp, "不成立", at="T1")
    assert se.transition_status(data, opp, "2027-01-01") == se.TRANSITION_SETTLED


def test_awaiting_judgement_carries_ball_dimension():
    data = _fresh()
    a = se.opportunity_add(data, "A", transition_date="2026-08-01",
                           who_has_the_ball=se.BALL_SELF, created_at="T0")
    b = se.opportunity_add(data, "B", transition_date="2026-08-01",
                           who_has_the_ball=se.BALL_COUNTERPART, created_at="T0")
    rows = se.opportunities_awaiting_judgement(data, "2026-08-05")
    by_id = {r["id"]: r for r in rows}
    assert by_id[a]["who_has_the_ball"] == se.BALL_SELF
    assert by_id[b]["who_has_the_ball"] == se.BALL_COUNTERPART


def test_assignee_on_opportunity_and_account():
    data = _fresh()
    acc = se.account_add(data, "Globex", assignee="kida")
    opp = se.opportunity_add(data, "Deal", account_id=acc, assignee="sato")
    assert se.find_account(data, acc)["assignee"] == "kida"
    assert se.find_opportunity(data, opp)["assignee"] == "sato"


def test_set_assignee_dispatch_and_clear():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    opp = se.opportunity_add(data, "Deal", account_id=acc)
    se.set_assignee(data, acc, "kida")
    se.set_assignee(data, opp, "sato")
    assert se.find_account(data, acc)["assignee"] == "kida"
    assert se.find_opportunity(data, opp)["assignee"] == "sato"
    se.set_assignee(data, opp, "")
    assert se.find_opportunity(data, opp)["assignee"] == ""


def test_set_assignee_unknown_target():
    data = _fresh()
    with pytest.raises(ValueError):
        se.set_assignee(data, "opp-99", "kida")
    with pytest.raises(ValueError):
        se.set_assignee(data, "xxx-1", "kida")


def test_nurturing_add_nested_under_account():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    nid = se.nurturing_add(data, acc, "年賀状を送る", deadline="2026-12-25",
                           created_at="T0")
    assert nid == "nrt-1"
    nurt = se.find_account(data, acc)["nurturings"]
    assert nurt == [{"id": "nrt-1", "description": "年賀状を送る",
                     "deadline": "2026-12-25", "status": "todo",
                     "who_has_the_ball": se.BALL_SELF, "source": "",
                     "created_at": "T0",
                     "created_in_phase": se.find_account(data, acc)["phase"]}]


def test_nurturing_add_requires_account_and_desc():
    data = _fresh()
    with pytest.raises(ValueError):
        se.nurturing_add(data, "acc-99", "x")
    acc = se.account_add(data, "Globex")
    with pytest.raises(ValueError):
        se.nurturing_add(data, acc, "   ")


def test_nurturing_ids_are_account_global():
    data = _fresh()
    a1 = se.account_add(data, "A")
    a2 = se.account_add(data, "B")
    assert se.nurturing_add(data, a1, "x") == "nrt-1"
    assert se.nurturing_add(data, a2, "y") == "nrt-2"


def test_derive_account_phase_untouched_then_lead_on_first_deal():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    assert se.derive_account_phase(data, acc) == "未接触"
    se.opportunity_add(data, "Deal", account_id=acc)
    assert se.derive_account_phase(data, acc) == "リード"


def test_account_auto_advances_up_on_opportunity_progress():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    assert se.find_account(data, acc)["phase"] == "未接触"
    opp = se.opportunity_add(data, "Deal", account_id=acc, created_at="T0")
    assert se.find_account(data, acc)["phase"] == "リード"
    se.phase_set(data, opp, "提案準備", at="T1")
    assert se.find_account(data, acc)["phase"] == "未成約顧客"
    se.phase_set(data, opp, "成約", at="T2")
    assert se.find_account(data, acc)["phase"] == "成約顧客"


def test_derive_maps_from_end_so_legacy_3phase_config_still_correct():
    data = _fresh()
    data["account_phases"] = [{"name": "リード"}, {"name": "未成約顧客"},
                              {"name": "成約顧客"}]
    acc = se.account_add(data, "LegacyCo")
    assert se.find_account(data, acc)["phase"] == "リード"
    assert se.derive_account_phase(data, acc) == "リード"
    opp = se.opportunity_add(data, "Deal", account_id=acc, created_at="T0")
    se.phase_set(data, opp, "提案準備", at="T1")
    assert se.derive_account_phase(data, acc) == "未成約顧客"
    se.phase_set(data, opp, "成約", at="T2")
    assert se.derive_account_phase(data, acc) == "成約顧客"


def test_account_phase_never_auto_downgrades():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    won = se.opportunity_add(data, "Won deal", account_id=acc, created_at="T0")
    se.phase_set(data, won, "成約", at="T1")
    assert se.find_account(data, acc)["phase"] == "成約顧客"
    fresh = se.opportunity_add(data, "New deal", account_id=acc, created_at="T2")
    se.phase_set(data, fresh, "商談準備", at="T3")
    assert se.find_account(data, acc)["phase"] == "成約顧客"


def test_lost_deal_marks_account_as_prospect():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    opp = se.opportunity_add(data, "Deal", account_id=acc, created_at="T0")
    se.phase_set(data, opp, "提案準備", at="T1")
    se.phase_set(data, opp, "失注", at="T2")
    assert se.find_account(data, acc)["phase"] == "未成約顧客"


def test_account_auto_advance_records_history_note():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    opp = se.opportunity_add(data, "Deal", account_id=acc, created_at="T0")
    se.phase_set(data, opp, "提案準備", at="T1")
    hist = se.find_account(data, acc)["phase_history"]
    assert hist[-1]["phase"] == "未成約顧客"
    assert "自動昇格" in hist[-1]["note"]


def test_seed_phase_probabilities():
    data = _fresh()
    probs = {p["name"]: p.get("probability") for p in data["opportunity_phases"]}
    assert probs["商談準備"] == 10 and probs["提案準備"] == 20
    assert probs["先方検討中"] == 40 and probs["合意済み"] == 80
    assert probs["成約"] == 100 and probs["失注"] == 0 and probs["不成立"] == 0


def test_set_opportunity_amount():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    se.set_opportunity_amount(data, opp, 1500000)
    assert se.find_opportunity(data, opp)["goal_amount"] == 1500000
    with pytest.raises(ValueError):
        se.set_opportunity_amount(data, "opp-99", 1)


def test_set_phase_probability():
    data = _fresh()
    se.set_phase_probability(data, "商談準備", 15)
    assert se._find_phase_def(data["opportunity_phases"], "商談準備")["probability"] == 15
    with pytest.raises(ValueError):
        se.set_phase_probability(data, "存在しない", 10)


def test_weighted_pipeline_total_and_per_assignee():
    data = _fresh()
    a = se.account_add(data, "A")
    o1 = se.opportunity_add(data, "D1", account_id=a, assignee="kida")
    se.set_opportunity_amount(data, o1, 1000000)
    o2 = se.opportunity_add(data, "D2", account_id=a, assignee="kida")
    se.phase_set(data, o2, "提案準備")
    se.set_opportunity_amount(data, o2, 2000000)
    o3 = se.opportunity_add(data, "D3", account_id=a, assignee="sato")
    se.phase_set(data, o3, "合意済み")
    se.set_opportunity_amount(data, o3, 5000000)
    assert se.weighted_pipeline(data) == 4500000.0
    assert se.weighted_pipeline(data, assignee="kida") == 500000.0
    assert se.weighted_pipeline(data, assignee="sato") == 4000000.0


def test_weighted_pipeline_excludes_terminal_and_amountless():
    data = _fresh()
    o = se.opportunity_add(data, "Won", assignee="kida")
    se.set_opportunity_amount(data, o, 9000000)
    se.phase_set(data, o, "成約")
    noamt = se.opportunity_add(data, "NoAmount", assignee="kida")
    se.phase_set(data, noamt, "提案準備")
    assert se.weighted_pipeline(data) == 0.0


def test_sales_targets_sparse_set_get_clear():
    data = _fresh()
    assert se.get_sales_target(data, "kida") is None
    se.set_sales_target(data, "kida", 3000000)
    assert se.get_sales_target(data, "kida") == 3000000
    assert se.get_sales_target(data, "sato") is None
    se.set_sales_target(data, "kida", None)
    assert se.get_sales_target(data, "kida") is None
    with pytest.raises(ValueError):
        se.set_sales_target(data, "  ", 1)


def test_communication_add_under_opportunity():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    cid = se.communication_add(data, opp, "日程を打診", direction="outbound",
                               channel="email",
                               source={"ref": "<m1@x>", "url": "https://x/1"},
                               occurred_at="2026-07-15T10:00:00+09:00")
    assert cid == "comm-1"
    c = se.find_opportunity(data, opp)["communications"][0]
    assert c["direction"] == "outbound" and c["channel"] == "email"
    assert c["summary"] == "日程を打診"
    assert c["source"] == {"ref": "<m1@x>", "url": "https://x/1"}
    assert c["occurred_at"] == "2026-07-15T10:00:00+09:00"


def test_communication_add_under_account():
    data = _fresh()
    acc = se.account_add(data, "Acme")
    cid = se.communication_add(data, acc, "御礼メール受領", direction="inbound")
    assert cid == "comm-1"
    c = se.find_account(data, acc)["communications"][0]
    assert c["channel"] == "other"
    assert c["direction"] == "inbound"


def test_communication_body_optional_and_forward_compatible():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    c1 = se.communication_add(data, opp, "議事録", direction="inbound",
                              channel="meeting", body="  論点A\n宿題B  ")
    rec1 = se.find_opportunity(data, opp)["communications"][0]
    assert rec1["body"] == "論点A\n宿題B"
    se.communication_add(data, opp, "短い連絡", direction="outbound")
    rec2 = se.find_opportunity(data, opp)["communications"][1]
    assert "body" not in rec2
    se.communication_add(data, opp, "空本文", direction="outbound", body="   ")
    rec3 = se.find_opportunity(data, opp)["communications"][2]
    assert "body" not in rec3
    assert c1 == "comm-1"


def test_communication_ids_global_across_targets():
    data = _fresh()
    acc = se.account_add(data, "Acme")
    opp = se.opportunity_add(data, "Deal", account_id=acc)
    assert se.communication_add(data, opp, "a", direction="outbound") == "comm-1"
    assert se.communication_add(data, acc, "b", direction="inbound") == "comm-2"
    assert se.communication_add(data, opp, "c", direction="inbound") == "comm-3"


def test_communication_unknown_target():
    data = _fresh()
    with pytest.raises(ValueError):
        se.communication_add(data, "opp-9", "x", direction="inbound")
    with pytest.raises(ValueError):
        se.communication_add(data, "acc-9", "x", direction="inbound")
    with pytest.raises(ValueError):
        se.communication_add(data, "mlst-1", "x", direction="inbound")


def test_communication_validates_direction_but_channel_is_free_text():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    with pytest.raises(ValueError):
        se.communication_add(data, opp, "x", direction="sideways")
    with pytest.raises(ValueError):
        se.communication_add(data, opp, "  ", direction="inbound")
    c1 = se.communication_add(data, opp, "Messengerで日程調整", direction="inbound",
                              channel="Facebook Messenger")
    c2 = se.communication_add(data, opp, "電話で確認", direction="inbound", channel="  LINE  ")
    c3 = se.communication_add(data, opp, "媒体不明", direction="inbound", channel="")
    comms = {c["id"]: c for c in se.find_opportunity(data, opp)["communications"]}
    assert comms[c1]["channel"] == "facebook messenger"
    assert comms[c2]["channel"] == "line"
    assert comms[c3]["channel"] == "other"


def test_communications_of_orders_by_occurred_then_insertion():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    se.communication_add(data, opp, "third", direction="inbound", occurred_at="2026-07-15T14:00")
    se.communication_add(data, opp, "first", direction="outbound", occurred_at="2026-07-15T09:00")
    se.communication_add(data, opp, "notime", direction="inbound")
    ordered = se.communications_of(se.find_opportunity(data, opp))
    assert [c["summary"] for c in ordered] == ["first", "third", "notime"]


def test_derive_ball_from_latest_communication():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    assert se.derive_ball(se.find_opportunity(data, opp)) is None
    se.communication_add(data, opp, "sent", direction="outbound", occurred_at="2026-07-15T09:00")
    assert se.derive_ball(se.find_opportunity(data, opp)) == se.BALL_COUNTERPART
    se.communication_add(data, opp, "reply", direction="inbound", occurred_at="2026-07-15T14:00")
    assert se.derive_ball(se.find_opportunity(data, opp)) == se.BALL_SELF


def test_opportunity_cancel_keeps_communications():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    se.communication_add(data, opp, "x", direction="inbound")
    se.opportunity_cancel(data, opp, reason="t")
    rec = se.find_opportunity(data, opp)
    assert rec is not None
    assert rec["status"] == se.work_base.CANCELLED_STATUS
    assert rec.get("communications") or any(
        c for a in rec.get("activities", []) for c in a.get("communications", []))


def test_meeting_schedule_sets_id_and_status():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    mid = se.meeting_schedule(data, opp, "2026-07-20T14:00:00+09:00",
                              end_at="2026-07-20T15:00:00+09:00", location="オンライン",
                              calendar_event_id="ev-abc", at="T0")
    assert mid == "mtg-1"
    o, m = se.find_meeting(data, mid)
    assert o["id"] == opp and m["status"] == "scheduled"
    assert m["calendar_event_id"] == "ev-abc"
    assert m["history"][0]["action"] == "scheduled"


def test_meeting_schedule_set_transition_updates_transition_date():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    se.meeting_schedule(data, opp, "2026-07-20T14:00:00+09:00",
                        set_transition=True, at="T0")
    assert se.get_transition_date(data, opp) == "2026-07-20"


def test_meeting_ids_global_across_opportunities():
    data = _fresh()
    o1 = se.opportunity_add(data, "D1")
    o2 = se.opportunity_add(data, "D2")
    assert se.meeting_schedule(data, o1, "2026-07-20T10:00") == "mtg-1"
    assert se.meeting_schedule(data, o2, "2026-07-21T10:00") == "mtg-2"


def test_meeting_schedule_requires_time_and_known_opp():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    with pytest.raises(ValueError):
        se.meeting_schedule(data, opp, "  ")
    with pytest.raises(ValueError):
        se.meeting_schedule(data, "opp-9", "2026-07-20T10:00")


def test_meeting_reschedule_moves_time_and_transition():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    mid = se.meeting_schedule(data, opp, "2026-07-20T14:00", set_transition=True, at="T0")
    se.meeting_reschedule(data, mid, "2026-07-25T16:00", set_transition=True, at="T1")
    _, m = se.find_meeting(data, mid)
    assert m["scheduled_at"] == "2026-07-25T16:00"
    assert m["history"][-1]["action"] == "rescheduled"
    assert se.get_transition_date(data, opp) == "2026-07-25"


def test_meeting_mark_ended_is_idempotent():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    mid = se.meeting_schedule(data, opp, "2026-07-20T14:00", at="T0")
    se.meeting_mark_ended(data, mid, at="T1")
    _, m = se.find_meeting(data, mid)
    assert m["status"] == "ended"
    hist_len = len(m["history"])
    se.meeting_mark_ended(data, mid, at="T2")
    _, m2 = se.find_meeting(data, mid)
    assert m2["status"] == "ended" and len(m2["history"]) == hist_len


def test_meeting_calendar_tag_roundtrips():
    tag = se.meeting_calendar_tag("mtg-7")
    assert "mtg-7" in tag
    desc = f"面談です。\n\n{tag}\nよろしくお願いします。"
    assert se.parse_meeting_tag(desc) == "mtg-7"
    assert se.parse_meeting_tag("no tag here") is None
    assert se.parse_meeting_tag("beacon-meeting-id: garbage") is None


def test_opportunity_meetings_ordered_by_scheduled_time():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    se.meeting_schedule(data, opp, "2026-07-25T10:00")
    se.meeting_schedule(data, opp, "2026-07-20T10:00")
    ordered = se.opportunity_meetings(se.find_opportunity(data, opp))
    assert [m["scheduled_at"] for m in ordered] == ["2026-07-20T10:00", "2026-07-25T10:00"]


def test_communication_links_to_activity_stored_under_opportunity():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    act = se.activity_add(data, opp, "提案書を送る")
    cid = se.communication_add(data, act, "提案書を送付した", direction="outbound", channel="email")
    o = se.find_opportunity(data, opp)
    assert o.get("communications", []) == []
    _, a = se.find_activity(data, act)
    assert [c["id"] for c in a["communications"]] == [cid]
    assert a["communications"][0]["linked_id"] == act
    assert [c["id"] for c in se.communications_of(o)] == [cid]


def test_communication_links_to_nurturing_stored_under_account():
    data = _fresh()
    acc = se.account_add(data, "Acme")
    nrt = se.nurturing_add(data, acc, "年始の挨拶を送る")
    cid = se.communication_add(data, nrt, "年賀メールを送った", direction="outbound", channel="email")
    a = se.find_account(data, acc)
    assert a.get("communications", []) == []
    _, n = se.find_nurturing(data, nrt)
    assert n["communications"][0]["id"] == cid
    assert n["communications"][0]["linked_id"] == nrt
    assert [c["id"] for c in se.communications_of(a)] == [cid]


def test_communication_target_grain_has_empty_linked_id():
    data = _fresh()
    acc = se.account_add(data, "Acme")
    opp = se.opportunity_add(data, "Deal", account_id=acc)
    c_acc = se.communication_add(data, acc, "a", direction="inbound")
    c_opp = se.communication_add(data, opp, "b", direction="inbound")
    assert se.find_account(data, acc)["communications"][0]["linked_id"] == ""
    assert se.find_opportunity(data, opp)["communications"][0]["linked_id"] == ""


def test_communications_of_filters_by_linked_id():
    data = _fresh()
    acc = se.account_add(data, "Acme")
    n1 = se.nurturing_add(data, acc, "n1")
    n2 = se.nurturing_add(data, acc, "n2")
    se.communication_add(data, n1, "for n1", direction="outbound")
    se.communication_add(data, acc, "account-level", direction="inbound")
    se.communication_add(data, n2, "for n2", direction="outbound")
    a = se.find_account(data, acc)
    assert len(se.communications_of(a)) == 3
    only_n1 = se.communications_of(a, linked_id=n1)
    assert [c["summary"] for c in only_n1] == ["for n1"]


def test_resolve_communication_target_all_prefixes():
    data = _fresh()
    acc = se.account_add(data, "Acme")
    opp = se.opportunity_add(data, "Deal", account_id=acc)
    act = se.activity_add(data, opp, "call")
    nrt = se.nurturing_add(data, acc, "greet")
    assert se.resolve_communication_target(data, opp) == (se.find_opportunity(data, opp), "")
    assert se.resolve_communication_target(data, acc) == (se.find_account(data, acc), "")
    c_opp, l_act = se.resolve_communication_target(data, act)
    assert c_opp["id"] == opp and l_act == act
    c_acc, l_nrt = se.resolve_communication_target(data, nrt)
    assert c_acc["id"] == acc and l_nrt == nrt
    assert se.resolve_communication_target(data, "nrt-99") == (None, None)
    assert se.resolve_communication_target(data, "mlst-1") == (None, None)


def test_communication_unknown_work_item_raises():
    data = _fresh()
    with pytest.raises(ValueError):
        se.communication_add(data, "act-99", "x", direction="inbound")
    with pytest.raises(ValueError):
        se.communication_add(data, "nrt-99", "x", direction="inbound")


def test_derive_ball_includes_work_item_linked_comms():
    data = _fresh()
    acc = se.account_add(data, "Acme")
    nrt = se.nurturing_add(data, acc, "greet")
    se.communication_add(data, nrt, "sent greeting", direction="outbound", occurred_at="2026-07-15T09:00")
    assert se.derive_ball(se.find_account(data, acc)) == se.BALL_COUNTERPART


def test_scan_ended_meetings_by_end_at_timezone_aware():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    m_past = se.meeting_schedule(data, opp, "2026-07-20T14:00:00+09:00",
                                 end_at="2026-07-20T15:00:00+09:00")
    se.meeting_schedule(data, opp, "2026-07-25T14:00:00+09:00",
                        end_at="2026-07-25T15:00:00+09:00")
    now = "2026-07-20T09:00:00+00:00"
    ended = se.scan_ended_meetings(data, now)
    assert [m["id"] for _, m in ended] == [m_past]


def test_scan_ended_meetings_falls_back_to_scheduled_at_when_no_end():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    m = se.meeting_schedule(data, opp, "2026-07-20T10:00:00+00:00")
    assert se.scan_ended_meetings(data, "2026-07-20T09:00:00+00:00") == []
    ended = se.scan_ended_meetings(data, "2026-07-20T11:00:00+00:00")
    assert [mm["id"] for _, mm in ended] == [m]


def test_scan_ended_meetings_idempotent_by_status():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    m = se.meeting_schedule(data, opp, "2026-07-20T10:00:00+00:00")
    now = "2026-07-20T12:00:00+00:00"
    assert len(se.scan_ended_meetings(data, now)) == 1
    se.meeting_mark_ended(data, m)
    assert se.scan_ended_meetings(data, now) == []
    m2 = se.meeting_schedule(data, opp, "2026-07-20T10:00:00+00:00")
    se.meeting_cancel(data, m2, reason="先約と重複")
    assert se.scan_ended_meetings(data, now) == []


def test_scan_ended_meetings_ordered_earliest_end_first():
    data = _fresh()
    o1 = se.opportunity_add(data, "D1")
    o2 = se.opportunity_add(data, "D2")
    late = se.meeting_schedule(data, o1, "2026-07-20T10:00:00+00:00", end_at="2026-07-20T11:00:00+00:00")
    early = se.meeting_schedule(data, o2, "2026-07-20T08:00:00+00:00", end_at="2026-07-20T09:00:00+00:00")
    ended = se.scan_ended_meetings(data, "2026-07-20T12:00:00+00:00")
    assert [m["id"] for _, m in ended] == [early, late]


def test_scan_ended_meetings_bad_now_returns_empty():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    se.meeting_schedule(data, opp, "2026-07-20T10:00:00+00:00")
    assert se.scan_ended_meetings(data, "") == []
    assert se.scan_ended_meetings(data, "not-a-date") == []


def test_set_and_clear_watch_on_activity():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    act = se.activity_add(data, opp, "日程を打診")
    w = se.set_watch(data, act, channel="Email", thread_ref="<thr-1>", cadence_minutes=60, at="T0")
    assert w["enabled"] is True and w["channel"] == "email" and w["thread_ref"] == "<thr-1>"
    a = se.find_opportunity(data, opp)["activities"][0]
    assert a["watch"]["enabled"] is True
    se.clear_watch(data, act, at="T1")
    assert a["watch"]["enabled"] is False and a["watch"]["cleared_at"] == "T1"


def test_set_watch_on_nurturing_and_unknown():
    data = _fresh()
    acc = se.account_add(data, "Acme")
    nrt = se.nurturing_add(data, acc, "年始挨拶")
    se.set_watch(data, nrt, channel="slack")
    assert se.find_account(data, acc)["nurturings"][0]["watch"]["enabled"] is True
    with pytest.raises(ValueError):
        se.set_watch(data, "act-99", channel="email")
    with pytest.raises(ValueError):
        se.set_watch(data, nrt, channel="")


def test_watched_work_items_awaiting_reply_filter():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    act = se.activity_add(data, opp, "打診")
    se.set_watch(data, act, channel="email")
    assert se.watched_work_items(data) == [(se.find_opportunity(data, opp),
                                            se.find_opportunity(data, opp)["activities"][0])] \
        or len(se.watched_work_items(data)) == 1
    assert se.watched_work_items(data, awaiting_reply_only=True) == []
    se.communication_add(data, act, "打診メール送信", direction="outbound", occurred_at="2026-07-15T09:00")
    awaiting = se.watched_work_items(data, awaiting_reply_only=True)
    assert [wi["id"] for _, wi in awaiting] == [act]
    se.communication_add(data, act, "返信あり", direction="inbound", occurred_at="2026-07-15T14:00")
    assert se.watched_work_items(data, awaiting_reply_only=True) == []


def test_watched_work_items_excludes_disabled():
    data = _fresh()
    acc = se.account_add(data, "Acme")
    nrt = se.nurturing_add(data, acc, "挨拶")
    se.set_watch(data, nrt, channel="email")
    se.clear_watch(data, nrt)
    assert se.watched_work_items(data) == []


def test_activity_set_status_marks_done():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    aid = se.activity_add(data, opp, "初回面談を打診")
    act = se.activity_set_status(data, aid, "done", at="T1", reason="t")
    assert act["status"] == "done" and act["done_at"] == "T1"


def test_activity_done_stamps_done_by_via_base():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    aid = se.activity_add(data, opp, "初回面談を打診")
    act = se.activity_set_status(data, aid, "done", at="T1", reason="t")
    assert act["meta"]["done_by"]


def test_activity_set_status_todo_does_not_stamp_done():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    aid = se.activity_add(data, opp, "初回面談を打診")
    se.activity_set_status(data, aid, "done", at="T1", reason="t")
    act = se.activity_set_status(data, aid, "todo")
    assert act["status"] == "todo"


def test_activity_set_status_validates():
    data = _fresh()
    opp = se.opportunity_add(data, "Deal")
    aid = se.activity_add(data, opp, "x")
    import pytest as _pt
    with _pt.raises(ValueError):
        se.activity_set_status(data, aid, "bogus")
    with _pt.raises(ValueError):
        se.activity_set_status(data, "act-999", "done")


def test_activity_cancel_soft_cancels_via_base(monkeypatch):
    monkeypatch.setenv("BEACON_CLAUDE_CODE", "1")
    data = _fresh()
    oid = se.opportunity_add(data, "Deal", created_at="T0")
    aid = se.activity_add(data, oid, "初回連絡", created_at="T0")
    out = se.activity_cancel(data, aid, reason="誤起票")
    assert out["status"] == "cancelled"
    assert out["meta"]["cancelled_by"] == "claude"
    assert out["meta"]["cancel_reason"] == "誤起票"
    _, act = se.find_activity(data, aid)
    assert act is not None and act["status"] == "cancelled"
    assert act["description"] == "初回連絡"


def test_activity_cancel_unknown_id_raises():
    data = _fresh()
    with pytest.raises(ValueError):
        se.activity_cancel(data, "act-999")


def test_communication_cancel_soft_and_excluded_from_ball(monkeypatch):
    monkeypatch.setenv("BEACON_CLAUDE_CODE", "1")
    data = _fresh()
    oid = se.opportunity_add(data, "Deal", created_at="T0")
    cid = se.communication_add(data, oid, "送ったつもりのメール",
                               direction=se.COMM_OUTBOUND, created_at="T1")
    out = se.communication_cancel(data, cid, reason="そもそも送ってない")
    assert out["status"] == "cancelled"
    assert out["meta"]["cancel_reason"] == "そもそも送ってない"
    opp = se.find_opportunity(data, oid)
    assert any(c["id"] == cid for c in se.communications_of(opp))
    assert se.communications_of(opp, include_cancelled=False) == []
    assert se.derive_ball(opp) is None


def test_ball_uses_latest_non_cancelled(monkeypatch):
    monkeypatch.setenv("BEACON_CLAUDE_CODE", "1")
    data = _fresh()
    oid = se.opportunity_add(data, "Deal", created_at="T0")
    se.communication_add(data, oid, "こちらから連絡",
                         direction=se.COMM_OUTBOUND, occurred_at="2026-07-01")
    c2 = se.communication_add(data, oid, "返信(実は誤記録)",
                              direction=se.COMM_INBOUND, occurred_at="2026-07-02")
    opp = se.find_opportunity(data, oid)
    assert se.derive_ball(opp) == se.BALL_SELF
    se.communication_cancel(data, c2, reason="誤記録")
    assert se.derive_ball(opp) == se.BALL_COUNTERPART


def test_communication_cancel_unknown_raises():
    data = _fresh()
    with pytest.raises(ValueError):
        se.communication_cancel(data, "comm-999")


def test_communication_retarget_moves_record_fact_intact():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    a1 = se.activity_add(data, oid, "初回連絡")
    a2 = se.activity_add(data, oid, "提案")
    cid = se.communication_add(data, a1, "議事録", direction=se.COMM_INBOUND,
                               channel="meeting", occurred_at="2026-07-03")
    _, _, before = se.find_communication(data, cid)
    assert before["linked_id"] == a1
    se.communication_retarget(data, cid, a2)
    _, _, after = se.find_communication(data, cid)
    assert after["linked_id"] == a2
    assert after["summary"] == "議事録"
    assert after["direction"] == se.COMM_INBOUND
    assert after["occurred_at"] == "2026-07-03"
    opp = se.find_opportunity(data, oid)
    assert len([c for c in se._gather_communications(opp) if c["id"] == cid]) == 1
    act1 = next(a for a in opp["activities"] if a["id"] == a1)
    act2 = next(a for a in opp["activities"] if a["id"] == a2)
    assert not any(c["id"] == cid for c in act1.get("communications", []))
    assert any(c["id"] == cid for c in act2.get("communications", []))


def test_communication_retarget_audits_the_move():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    a1 = se.activity_add(data, oid, "初回連絡")
    a2 = se.activity_add(data, oid, "提案")
    cid = se.communication_add(data, a1, "議事録", direction=se.COMM_INBOUND)
    se.communication_retarget(data, cid, a2, reason="誤って初回連絡に紐づけた",
                              actor="kida", at="2026-07-17")
    _, _, comm = se.find_communication(data, cid)
    hist = comm.get("meta", {}).get("retarget_history", [])
    assert len(hist) == 1
    row = hist[0]
    assert row["kind"] == "retarget"
    assert row["from_linked"] == a1
    assert row["to_linked"] == a2
    assert row["reason"] == "誤って初回連絡に紐づけた"
    assert row["actor"] == "kida"
    assert row["at"] == "2026-07-17"


def test_communication_retarget_audit_defaults_actor_and_time():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    a1 = se.activity_add(data, oid, "初回連絡")
    cid = se.communication_add(data, a1, "メール", direction=se.COMM_OUTBOUND)
    se.communication_retarget(data, cid, oid)
    _, _, comm = se.find_communication(data, cid)
    hist = comm["meta"]["retarget_history"]
    assert hist[-1]["from_linked"] == a1
    assert hist[-1]["to_linked"] == ""
    assert hist[-1].get("actor")
    assert hist[-1].get("at")


def test_cancelled_opportunity_excluded_from_pipeline_and_attention():
    data = _fresh()
    live = se.opportunity_add(data, "Live", assignee="kida")
    se.set_opportunity_amount(data, live, 1000000)
    se.phase_set(data, live, "提案準備")
    doomed = se.opportunity_add(data, "Doomed", assignee="kida")
    se.set_opportunity_amount(data, doomed, 5000000)
    se.phase_set(data, doomed, "提案準備")
    before = se.weighted_pipeline(data)
    se.opportunity_cancel(data, doomed, reason="流れた")
    after = se.weighted_pipeline(data)
    assert after < before
    ready = se.opportunities_awaiting_gate_judgement(data, "2026-07-17")
    assert doomed not in [r["id"] for r in ready]


def test_communication_retarget_to_target_grain():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    a1 = se.activity_add(data, oid, "初回連絡")
    cid = se.communication_add(data, a1, "メール", direction=se.COMM_OUTBOUND)
    se.communication_retarget(data, cid, oid)
    _, _, comm = se.find_communication(data, cid)
    assert comm["linked_id"] == ""
    opp = se.find_opportunity(data, oid)
    assert any(c["id"] == cid for c in opp.get("communications", []))


def test_communication_retarget_unknown_target_raises():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    cid = se.communication_add(data, oid, "x", direction=se.COMM_OUTBOUND)
    with pytest.raises(ValueError):
        se.communication_retarget(data, cid, "opp-999")


def test_watched_work_items_skips_cancelled():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    a1 = se.activity_add(data, oid, "日程打診")
    se.set_watch(data, a1, channel="email")
    assert any(a["id"] == a1 for _, a in se.watched_work_items(data))
    se.activity_cancel(data, a1, reason="誤り")
    assert not any(a["id"] == a1 for _, a in se.watched_work_items(data))


def test_activity_created_in_phase_defaults_to_current():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    cur = se.find_opportunity(data, oid)["phase"]
    aid = se.activity_add(data, oid, "初回連絡")
    _, act = se.find_activity(data, aid)
    assert act["created_in_phase"] == cur


def test_activity_created_in_phase_explicit_seed_wins():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    aid = se.activity_add(data, oid, "先出し", created_in_phase="提案準備")
    _, act = se.find_activity(data, aid)
    assert act["created_in_phase"] == "提案準備"


def test_activity_created_in_phase_immutable_across_phase_change():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    opp = se.find_opportunity(data, oid)
    first = opp["phase"]
    aid = se.activity_add(data, oid, "x")
    opp["phase"] = "別フェーズ"
    _, act = se.find_activity(data, aid)
    assert act["created_in_phase"] == first


def test_communication_created_in_phase_from_container():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    cur = se.find_opportunity(data, oid)["phase"]
    cid = se.communication_add(data, oid, "メール", direction=se.COMM_OUTBOUND)
    _, _, comm = se.find_communication(data, cid)
    assert comm["created_in_phase"] == cur


def test_communication_created_in_phase_survives_retarget():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    opp = se.find_opportunity(data, oid)
    cur = opp["phase"]
    a1 = se.activity_add(data, oid, "初回")
    cid = se.communication_add(data, a1, "議事録", direction=se.COMM_INBOUND)
    opp["phase"] = "提案準備"
    a2 = se.activity_add(data, oid, "提案")
    se.communication_retarget(data, cid, a2)
    _, _, comm = se.find_communication(data, cid)
    assert comm["created_in_phase"] == cur


def test_nurturing_created_in_phase_from_account():
    data = _fresh()
    acc = se.account_add(data, "Globex")
    cur = se.find_account(data, acc)["phase"]
    nid = se.nurturing_add(data, acc, "定期フォロー")
    _, nrt = se.find_nurturing(data, nid)
    assert nrt["created_in_phase"] == cur


def _opp_phase_def(data, name):
    return se._find_phase_def(se.opportunity_phases(data), name)


def test_phase_activity_template_stays_string_list_backcompat():
    data = _fresh()
    tpl = se.phase_activity_template(_opp_phase_def(data, "商談準備"))
    assert [t.split("（")[0] for t in tpl] == [
        "初回面談を打診", "初回面談を実施", "提案の方向性を確定"]


def test_phase_activity_anchors_marks_meeting_kind():
    data = _fresh()
    anchors = se.phase_activity_anchors(_opp_phase_def(data, "商談準備"))
    kinds = {a["desc"].split("（")[0]: a["kind"] for a in anchors}
    assert kinds["初回面談を実施"] == "meeting"
    assert kinds["初回面談を打診"] == ""


def test_phase_activity_anchors_tolerates_legacy_bare_strings():
    pdef = {"activity_template": ["A面談を実施", "B"]}
    assert se.phase_activity_anchors(pdef) == [
        {"desc": "A面談を実施", "kind": ""}, {"desc": "B", "kind": ""}]


def test_instantiate_seeds_unscheduled_meeting_for_meeting_anchor():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    se.instantiate_phase_activities(data, oid)
    opp = se.find_opportunity(data, oid)
    meet_act = next(a for a in opp["activities"] if a["description"] == "初回面談を実施")
    o, m = se.find_meeting_by_linked(data, meet_act["id"])
    assert m is not None
    assert m["status"] == se.MEETING_UNSCHEDULED
    assert m["scheduled_at"] == ""
    assert m["linked_id"] == meet_act["id"]
    non = next(a for a in opp["activities"]
               if a["description"].startswith("初回面談を打診"))
    assert se.find_meeting_by_linked(data, non["id"]) == (None, None)


def test_instantiate_idempotent_no_duplicate_meeting():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    se.instantiate_phase_activities(data, oid)
    se.instantiate_phase_activities(data, oid)
    opp = se.find_opportunity(data, oid)
    assert len(opp.get("meetings", [])) == 1


def test_seeded_meeting_confirmed_by_reschedule_same_record():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    se.instantiate_phase_activities(data, oid)
    opp = se.find_opportunity(data, oid)
    mtg = opp["meetings"][0]
    assert mtg["status"] == se.MEETING_UNSCHEDULED
    se.meeting_reschedule(data, mtg["id"], "2026-08-01T10:00")
    assert mtg["status"] == se.MEETING_SCHEDULED
    assert mtg["scheduled_at"] == "2026-08-01T10:00"
    assert len(opp["meetings"]) == 1


def test_scan_ended_meetings_ignores_unscheduled():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    se.instantiate_phase_activities(data, oid)
    assert se.scan_ended_meetings(data, "2030-01-01T00:00") == []


def test_meeting_seed_unknown_opp_raises():
    data = _fresh()
    with pytest.raises(ValueError):
        se.meeting_seed(data, "opp-999")


def test_opportunity_add_opens_initial_gate():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal", phase="提案準備", created_at="T0")
    g = se.current_gate(data, oid)
    assert g["id"] == "adv-1" and g["status"] == se.GATE_OPEN
    assert g["phase"] == "提案準備"
    assert g["anchor"] == "" and g["outcome"] is None
    assert g["history"][0]["action"] == "opened"


def test_open_second_gate_while_one_open_raises():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    with pytest.raises(ValueError):
        se.open_advance_gate(data, oid, at="T1")


def test_settled_gate_frees_slot_for_next():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal", phase="商談準備", created_at="T0")
    g1 = se.current_gate(data, oid)["id"]
    se.settle_gate(data, g1, outcome=se.GATE_ADVANCE, reason="初回面談OK",
                   actor="alice", at="T1")
    assert se.current_gate(data, oid) is None
    g2 = se.open_advance_gate(data, oid, phase="提案準備", at="T2")
    assert se.current_gate(data, oid)["id"] == g2


def test_gate_ids_global_across_opportunities():
    data = _fresh()
    o1 = se.opportunity_add(data, "D1")
    o2 = se.opportunity_add(data, "D2")
    assert se.current_gate(data, o1)["id"] == "adv-1"
    assert se.current_gate(data, o2)["id"] == "adv-2"


def test_settle_gate_stamps_outcome_and_evidence():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal", phase="商談準備", created_at="T0")
    gid = se.current_gate(data, oid)["id"]
    se.settle_gate(data, gid, outcome=se.GATE_RETRY, reason="返事待ち",
                   actor="bob", at="T1")
    _, g = se.find_gate(data, gid)
    assert g["status"] == se.GATE_DONE and g["outcome"] == se.GATE_RETRY
    row = g["history"][-1]
    assert row["kind"] == "settled" and row["actor"] == "bob"
    assert row["at"] == "T1" and row["reason"] == "返事待ち" and row["outcome"] == "retry"


def test_settle_gate_rejects_bad_outcome_and_double_settle():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    gid = se.current_gate(data, oid)["id"]
    with pytest.raises(ValueError):
        se.settle_gate(data, gid, outcome="nope")
    se.settle_gate(data, gid, outcome=se.GATE_TERMINAL, at="T1")
    with pytest.raises(ValueError):
        se.settle_gate(data, gid, outcome=se.GATE_ADVANCE)


def test_ensure_open_gate_is_idempotent():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    g_a = se.ensure_open_gate(data, oid, at="T0")
    g_b = se.ensure_open_gate(data, oid, at="T1")
    assert g_a["id"] == g_b["id"]
    opp = se.find_opportunity(data, oid)
    assert len(opp["gates"]) == 1


def test_anchor_gate_links_work_item_and_validates():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    act = se.activity_add(data, oid, "初回面談を打診")
    gid = se.current_gate(data, oid)["id"]
    se.anchor_gate(data, gid, act, at="T1")
    _, g = se.find_gate(data, gid)
    assert g["anchor"] == act
    assert g["history"][-1] == {"at": "T1", "action": "anchored", "anchor": act}
    with pytest.raises(ValueError):
        se.anchor_gate(data, gid, "opp-1")
    with pytest.raises(ValueError):
        se.anchor_gate(data, gid, "act-999")


def test_anchor_requires_open_gate():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    act = se.activity_add(data, oid, "act")
    gid = se.current_gate(data, oid)["id"]
    se.settle_gate(data, gid, outcome=se.GATE_ADVANCE, at="T1")
    with pytest.raises(ValueError):
        se.anchor_gate(data, gid, act)


def test_cancel_gate_frees_slot_and_is_audited():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    gid = se.current_gate(data, oid)["id"]
    se.cancel_gate(data, gid, reason="商談中止")
    _, g = se.find_gate(data, gid)
    assert g["status"] == se.GATE_CANCELLED
    assert g["meta"]["cancel_reason"] == "商談中止" and g["meta"]["cancelled_by"]
    assert se.current_gate(data, oid) is None
    assert se.open_advance_gate(data, oid, at="T1")


def test_gate_history_returns_only_done_in_order():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal", phase="商談準備", created_at="T0")
    g1 = se.current_gate(data, oid)["id"]
    se.settle_gate(data, g1, outcome=se.GATE_ADVANCE, at="T1")
    g2 = se.open_advance_gate(data, oid, phase="提案準備", at="T2")
    se.settle_gate(data, g2, outcome=se.GATE_ADVANCE, at="T3")
    se.open_advance_gate(data, oid, phase="先方検討中", at="T4")
    hist = se.gate_history(data, oid)
    assert [g["phase"] for g in hist] == ["商談準備", "提案準備"]


def test_current_gate_present_after_add_and_unknown_raises():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    assert se.current_gate(data, oid) is not None
    assert se.find_gate(data, "adv-9") == (None, None)
    with pytest.raises(ValueError):
        se.current_gate(data, "opp-999")


def _legacy_opp(data, *, phase, transition_date="", phase_seq=None):
    seq = phase_seq or [phase]
    data.setdefault("opportunities", []).append({
        "id": occupation.next_target_id(data, "opportunity"), "title": "Legacy", "account_id": None,
        "phase": phase, "status": se._opportunity_status_for_phase(data, phase),
        "phase_history": [{"phase": p, "at": f"T{i}", "note": ""}
                          for i, p in enumerate(seq)],
        "transition_date": transition_date,
        "transition_date_history": ([{"transition_date": transition_date, "at": "T0"}]
                                    if transition_date else []),
        "activities": [],
    })
    return data["opportunities"][-1]["id"]


def test_migration_non_terminal_folds_date_onto_open_gate():
    data = _fresh()
    oid = _legacy_opp(data, phase="提案準備", transition_date="2026-09-01",
                      phase_seq=["商談準備", "提案準備"])
    assert se.get_transition_date(data, oid) == "2026-09-01"
    o = se.find_opportunity(data, oid)
    assert "phase_history" not in o and "transition_date" not in o
    assert "transition_date_history" not in o
    g = se.current_gate(data, oid)
    assert g["phase"] == "提案準備" and g["transition_date"] == "2026-09-01"
    assert [x["phase"] for x in se.phase_change_history(data, oid)] == ["商談準備"]


def test_migration_terminal_deal_has_no_open_gate():
    data = _fresh()
    oid = _legacy_opp(data, phase="失注", phase_seq=["商談準備", "提案準備", "失注"])
    assert se.current_gate(data, oid) is None
    hist = se.gate_history(data, oid)
    assert hist[-1]["phase"] == "提案準備" and hist[-1]["outcome"] == "terminal"
    assert se.transition_status(data, oid, "2027-01-01") == se.TRANSITION_SETTLED


def test_migration_is_idempotent_and_skips_new_deals():
    data = _fresh()
    new = se.opportunity_add(data, "New")
    gates_before = se.find_opportunity(data, new)["gates"]
    se._migrate_opp_gates(data, se.find_opportunity(data, new))
    assert se.find_opportunity(data, new)["gates"] is gates_before


def test_transition_signal_vocabulary_removed():
    assert not hasattr(se, "SIGNAL_MANUAL")
    assert not hasattr(se, "phase_transition_signal")
    for p in se.DEFAULT_OPPORTUNITY_PHASES:
        assert "transition_signal" not in p


def test_work_item_completed_meeting_and_activity():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    mid = se.meeting_schedule(data, oid, "2026-08-01T14:00:00+09:00",
                              end_at="2026-08-01T15:00:00+09:00", at="T0")
    assert se.work_item_completed(data, mid, "2026-08-01T14:30:00+09:00") is False
    assert se.work_item_completed(data, mid, "2026-08-01T16:00:00+09:00") is True
    se.meeting_mark_ended(data, mid, at="T1")
    assert se.work_item_completed(data, mid, "") is True
    act = se.activity_add(data, oid, "提案書を準備")
    assert se.work_item_completed(data, act, "") is False
    se.activity_set_status(data, act, "done", at="T2", reason="t")
    assert se.work_item_completed(data, act, "") is True


def test_gate_judgement_ready_only_fires_on_the_anchor():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    gid = se.current_gate(data, oid)["id"]
    anchored = se.meeting_schedule(data, oid, "2026-08-01T14:00:00+09:00",
                                   end_at="2026-08-01T15:00:00+09:00", at="T0")
    stray = se.meeting_schedule(data, oid, "2026-08-02T14:00:00+09:00",
                                end_at="2026-08-02T15:00:00+09:00", at="T0")
    se.anchor_gate(data, gid, anchored, at="T0")
    se.meeting_mark_ended(data, stray, at="T1")
    assert se.gate_judgement_ready(data, oid, "2026-08-01T14:30:00+09:00") is False
    se.meeting_mark_ended(data, anchored, at="T2")
    assert se.gate_judgement_ready(data, oid, "2026-08-01T14:30:00+09:00") is True


def test_gate_judgement_ready_activity_anchor_and_date_fallback():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    gid = se.current_gate(data, oid)["id"]
    act = se.activity_add(data, oid, "合意の確認を取る", deadline="2026-08-10")
    se.anchor_gate(data, gid, act, at="T0")
    assert se.get_transition_date(data, oid) == "2026-08-10"
    assert se.gate_judgement_ready(data, oid, "2026-08-11T00:00:00Z") is False
    se.activity_set_status(data, act, "done", at="T1", reason="t")
    assert se.gate_judgement_ready(data, oid, "2026-08-11T00:00:00Z") is True
    oid2 = se.opportunity_add(data, "Deal2", transition_date="2026-08-01")
    assert se.gate_judgement_ready(data, oid2, "2026-07-01T00:00:00Z") is False
    assert se.gate_judgement_ready(data, oid2, "2026-08-01T00:00:00Z") is True


def test_awaiting_gate_judgement_lists_ready_deals_oldest_first():
    data = _fresh()
    a = se.opportunity_add(data, "A", transition_date="2026-08-05")
    b = se.opportunity_add(data, "B", transition_date="2026-08-01")
    se.opportunity_add(data, "C", transition_date="2026-12-31")
    rows = se.opportunities_awaiting_gate_judgement(data, "2026-08-10T00:00:00Z")
    assert [r["id"] for r in rows] == [b, a]


def test_meeting_schedule_anchors_open_gate_when_set_transition():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal", phase="提案準備")
    assert se.current_gate(data, oid)["anchor"] == ""
    mid = se.meeting_schedule(data, oid, "2026-07-22T14:00:00+09:00",
                              end_at="2026-07-22T15:00:00+09:00",
                              set_transition=True, at="T1")
    g = se.current_gate(data, oid)
    assert g["anchor"] == mid
    assert g["transition_date"] == "2026-07-22"
    assert se.meeting_is_gate_anchor(data, mid) is True
    n_anchor = sum(1 for h in g["history"] if h.get("action") == "anchored")
    se.meeting_reschedule(data, mid, "2026-07-23T14:00:00+09:00",
                          set_transition=True, at="T2")
    g2 = se.current_gate(data, oid)
    assert g2["anchor"] == mid
    assert sum(1 for h in g2["history"] if h.get("action") == "anchored") == n_anchor


def test_meeting_is_gate_anchor_routes_structurally():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")
    gid = se.current_gate(data, oid)["id"]
    anchored = se.meeting_schedule(data, oid, "2026-08-01T14:00:00+09:00", at="T0")
    stray = se.meeting_schedule(data, oid, "2026-08-02T14:00:00+09:00", at="T0")
    se.anchor_gate(data, gid, anchored, at="T0")
    assert se.meeting_is_gate_anchor(data, anchored) is True
    assert se.meeting_is_gate_anchor(data, stray) is False
    assert se.meeting_is_gate_anchor(data, "mtg-999") is False


def test_phase_entry_anchors_gate_to_seeded_meeting():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal", phase="商談準備", created_at="T0")
    se.instantiate_phase_activities(data, oid, at="T0")
    gate = se.current_gate(data, oid)
    assert gate["anchor"].startswith("mtg-")
    mtg = gate["anchor"]
    _, m = se.find_meeting(data, mtg)
    assert m["status"] == se.MEETING_UNSCHEDULED
    assert se.gate_judgement_ready(data, oid, "2026-09-01T00:00:00Z") is False
    se.meeting_reschedule(data, mtg, "2026-08-01T14:00:00+09:00",
                          end_at="2026-08-01T15:00:00+09:00", set_transition=True, at="T1")
    assert se.get_transition_date(data, oid) == "2026-08-01"
    se.meeting_mark_ended(data, mtg, at="T2")
    assert se.gate_judgement_ready(data, oid, "2026-08-02T00:00:00+09:00") is True


class TestBackfillTargetLabels:
    def test_backfills_accounts_and_opportunities(self):
        data = {
            "accounts": [{"id": "a-1", "name": "Acme"}],
            "opportunities": [{"id": "o-1", "title": "Deal"}, {"id": "o-2", "title": "X", "label": "X"}],
        }
        n = se.backfill_target_labels(data)
        assert n == 2
        assert data["accounts"][0]["label"] == "Acme"
        assert data["opportunities"][0]["label"] == "Deal"

    def test_idempotent_and_missing_collections(self):
        data = {"accounts": [{"id": "a-1", "name": "Acme"}]}
        assert se.backfill_target_labels(data) == 1
        assert se.backfill_target_labels(data) == 0
        assert se.backfill_target_labels({}) == 0


def _open_gates(data, opp_id):
    opp = se.find_opportunity(data, opp_id)
    return [g for g in opp.get("gates", []) if g.get("status") == "open"]


def _done_gates(data, opp_id):
    opp = se.find_opportunity(data, opp_id)
    return [g for g in opp.get("gates", []) if g.get("status") == "done"]


def test_jump_transition_settles_gate_and_preserves_note():
    data = se.build_sales_project("Acme", "close")
    oid = se.opportunity_add(data, "Deal")
    phases = [p["name"] for p in se.opportunity_phases(data)
              if not p.get("terminal")]
    target = phases[-1] if len(phases) > 1 else phases[0]
    se.jump_transition(data, oid, target, note="顧客都合で一気に前進", at="2026-07-18")
    done = _done_gates(data, oid)
    assert done, "manual jump must settle the previous open gate"
    last_done = done[-1]
    assert last_done["outcome"] == "advance"
    hist = last_done.get("history", [])
    assert any("顧客都合" in (h.get("reason") or "") for h in hist), \
        "the note must survive as gate evidence (not discarded)"
    opens = _open_gates(data, oid)
    assert len(opens) == 1 and opens[0]["phase"] == target
    assert se.find_opportunity(data, oid)["phase"] == target


def test_jump_transition_to_terminal_opens_no_new_gate():
    data = se.build_sales_project("Acme", "close")
    oid = se.opportunity_add(data, "Deal")
    terminals = [p["name"] for p in se.opportunity_phases(data)
                 if p.get("terminal") and p.get("outcome") != "won"]
    if not terminals:
        return
    se.jump_transition(data, oid, terminals[0], note="失注", at="2026-07-18")
    assert _open_gates(data, oid) == []
    done = _done_gates(data, oid)
    assert done and done[-1]["outcome"] == "terminal"


def test_gate_settle_records_human_actor():
    data = se.build_sales_project("Acme", "close")
    oid = se.opportunity_add(data, "Deal")
    se.advance_transition(data, oid, note="goal met", at="2026-07-18",
                          actor="human:rep@example.com")
    opp = se.find_opportunity(data, oid)
    settled = [g for g in opp.get("gates", []) if g.get("status") == "done"]
    assert settled, "advance must settle a gate"
    rows = settled[-1].get("history", [])
    actors = [r.get("actor") for r in rows]
    assert "human:rep@example.com" in actors, \
        f"the human actor must be on the gate audit, got {actors}"
    assert "claude" not in actors


def test_awaiting_judgement_uses_derived_ball():
    data = se.build_sales_project("Acme", "close")
    oid = se.opportunity_add(data, "Deal")
    opp = se.find_opportunity(data, oid)
    opp["who_has_the_ball"] = "self"
    se.communication_add(data, oid, "提案書を送付",
                         direction="outbound", occurred_at="2026-07-10")
    se.current_gate(data, oid)["transition_date"] = "2020-01-01"
    rows = se.opportunities_awaiting_judgement(data, "2026-07-18")
    row = next(r for r in rows if r["id"] == oid)
    assert row["who_has_the_ball"] == se.derive_ball(opp)
    assert row["who_has_the_ball"] != "self"


def test_migrate_opp_gates_preserves_legacy_evidence():
    data = se.build_sales_project("Acme", "close")
    opp = {"id": "opp-legacy", "phase": "商談準備",
           "phase_history": [{"phase": "商談準備", "at": "2026-07-01",
                              "note": "初回接触の理由"}],
           "transition_date": "2026-07-10",
           "transition_date_history": [{"date": "2026-07-10", "note": "打診"}]}
    data.setdefault("opportunities", []).append(opp)
    se._migrate_opp_gates(data, opp)
    assert "gates" in opp
    leg = opp.get("meta", {}).get("legacy_pre_gate_fold", {})
    assert leg.get("phase_history", [{}])[0].get("note") == "初回接触の理由"
    assert leg.get("transition_date") == "2026-07-10"
    assert "transition_date_history" in leg
    assert "phase_history" not in opp and "transition_date" not in opp


def test_phase_set_non_terminal_routes_through_set_target_state():
    data = _fresh()
    acc = se.account_add(data, "Globex", created_at="T0")
    oid = se.opportunity_add(data, "Deal", account_id=acc, created_at="T0")
    nxt = se.next_opportunity_phase(data, se.find_opportunity(data, oid)["phase"])
    assert nxt is not None
    se.phase_set(data, oid, nxt, at="T1")
    opp = se.find_opportunity(data, oid)
    assert opp["phase"] == nxt
    assert opp["status"] == "open"
    acc_rec = se.find_account(data, acc)
    hist = acc_rec.get("phase_history", [])
    assert hist and hist[-1].get("at") == "T1"


def test_phase_set_terminal_stays_on_direct_writer_and_mirrors_outcome():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal", created_at="T0")
    terminal = next(p["name"] for p in se.opportunity_phases(data)
                    if p.get("terminal") and p.get("outcome") == "won")
    se.phase_set(data, oid, terminal, at="T1")
    opp = se.find_opportunity(data, oid)
    assert opp["phase"] == terminal
    assert opp["status"] == "won"


def test_activity_add_author_stamps_meta_else_byte_for_byte():
    data = _fresh()
    oid = se.opportunity_add(data, "Deal")

    def _act(aid):
        return next(a for a in se.find_opportunity(data, oid)["activities"]
                    if a["id"] == aid)

    aid1 = se.activity_add(data, oid, "hand-added")
    assert "meta" not in _act(aid1)
    assert "meta" not in _act(se.activity_add(data, oid, "empty", author={}))
    assert "meta" not in _act(
        se.activity_add(data, oid, "rawclaim", author={"sub": "x"}))

    aid2 = se.activity_add(
        data, oid, "server write",
        author={"user_id": "u1", "email": "e@x", "display_name": "E"})
    act2 = _act(aid2)
    assert act2["meta"]["author"] == {"user_id": "u1", "email": "e@x",
                                      "display_name": "E"}
    assert act2["meta"]["created_by"]
