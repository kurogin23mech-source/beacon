from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import invert_harness as ih

USAGE = "共有 Trek による確認省略を「消したこと」のガードが、戻したときに本当に赤くなるか を 1 件ずつ測る反転ハーネス。"

ROOT = pathlib.Path(__file__).resolve().parent.parent
GATE = ROOT / "server" / "dm_gate.py"
APP = ROOT / "server" / "app.py"
CONSENT = ROOT / "lib" / "dm_consent.py"
ENVELOPE = ROOT / "server" / "envelope.py"

GATE_TEST = "tests/test_dm_gate.py"
AUDIT_TEST = "tests/test_audit_log_no_trek_bypass_e7068.py"
CONSENT_TEST = "tests/test_dm_consent.py"
BACKSTOP_TEST = "tests/test_sender_consent_backstop.py"
ALIGN_TEST = "tests/test_dm_consent_skill_alignment_e6349.py"
CMD_BUS_TEST = "tests/test_bus_budget.py"
ENVELOPE_TEST = "tests/test_envelope.py"
SCHEDULER_KEY_TEST = ("tests/test_system_tick_entrypoint_e7065.py"
                      "::test_new_entrypoint_requires_the_internal_key")
BASELINE = [GATE_TEST, AUDIT_TEST, CONSENT_TEST, BACKSTOP_TEST, ALIGN_TEST,
            CMD_BUS_TEST, ENVELOPE_TEST,
            "tests/test_system_tick_entrypoint_e7065.py"]


def gate_restores_the_rule(src: str) -> str:
    anchor = '''GATE_REASON_SAME_USER = "same_user"'''
    assert anchor in src, "anchor not found (gate_restores_the_rule: const)"
    src = src.replace(
        anchor,
        anchor + '\nGATE_REASON_SHARED_TREK = "shared_trek_member"  # MUTANT', 1)
    anchor2 = "    actions_authorized: Iterable[str] | None,\n"
    assert anchor2 in src, "anchor not found (gate_restores_the_rule: param)"
    src = src.replace(
        anchor2,
        anchor2 + "    shared_trek_lookup=None,  # MUTANT\n", 1)
    anchor3 = "    # Cross-user + actions implied → gate triggers."
    assert anchor3 in src, "anchor not found (gate_restores_the_rule: rule)"
    return src.replace(
        anchor3,
        "    if shared_trek_lookup is not None and shared_trek_lookup(  # MUTANT\n"
        "            sender_user_id, receiver_user_id):\n"
        "        return (False, GATE_REASON_SHARED_TREK)\n"
        + anchor3, 1)


def gate_bypasses_cross_user_unconditionally(src: str) -> str:
    anchor = "    # Cross-user + actions implied → gate triggers."
    assert anchor in src, "anchor not found (gate_bypasses_cross_user_unconditionally)"
    return src.replace(
        anchor,
        '    return (False, "shared_trek_member")  # MUTANT\n' + anchor, 1)


def gate_restores_only_the_constant(src: str) -> str:
    anchor = '''GATE_REASON_SAME_USER = "same_user"'''
    assert anchor in src, "anchor not found (gate_restores_only_the_constant)"
    return src.replace(
        anchor,
        anchor + '\nGATE_REASON_SHARED_TREK = "shared_trek_member"  # MUTANT', 1)


def gate_keeps_a_vestigial_param(src: str) -> str:
    anchor = "    actions_authorized: Iterable[str] | None,\n"
    assert anchor in src, "anchor not found (gate_keeps_a_vestigial_param)"
    return src.replace(
        anchor, anchor + "    shared_trek_lookup=None,  # MUTANT\n", 1)


def gate_keeps_the_session_grain_params(src: str) -> str:
    anchor = "    actions_authorized: Iterable[str] | None,\n"
    assert anchor in src, "anchor not found (gate_keeps_the_session_grain_params)"
    return src.replace(
        anchor,
        anchor + "    sender_session_id: str = \"\",  # MUTANT\n"
                 "    receiver_session_id: str = \"\",  # MUTANT\n", 1)


def app_restamps_the_audit_fields(src: str) -> str:
    anchor = '''        "sender_user_id": authoritative_sender_uid,
        "receiver_user_id": receiver_uid,
    }'''
    assert anchor in src, "anchor not found (app_restamps_the_audit_fields)"
    return src.replace(
        anchor,
        '''        "sender_user_id": authoritative_sender_uid,
        "receiver_user_id": receiver_uid,
        "bypass": False,  # MUTANT
        "trek_id": "",  # MUTANT
    }''', 1)


def app_restores_the_last_resort_rescue(src: str) -> str:
    anchor = "            # ms-185 e-7068: ここに「拒否する前の最後の救済"
    assert anchor in src, "anchor not found (app_restores_the_last_resort_rescue)"
    return src.replace(
        anchor, "            consent_allow = True  # MUTANT\n" + anchor, 1)

def consent_restores_the_carve_out(src: str) -> str:
    anchor = '''    operation_envelope: bool = False,
) -> tuple[bool, str]:'''
    assert anchor in src, "anchor not found (consent_restores_the_carve_out: param)"
    src = src.replace(
        anchor,
        '''    operation_envelope: bool = False,
    shared_trek: bool = False,  # MUTANT
) -> tuple[bool, str]:''', 1)
    anchor2 = "    # Rule 6 (e-3492 P1 fix): only a PROVEN cross-user pair may require"
    assert anchor2 in src, "anchor not found (consent_restores_the_carve_out: rule)"
    return src.replace(
        anchor2,
        '    if shared_trek:  # MUTANT\n'
        '        return (False, "shared_trek_member")\n\n'
        + anchor2, 1)


def consent_mixes_retired_into_the_live_map(src: str) -> str:
    anchor = '''    CONSENT_REQUIRED_CROSS_USER:'''
    assert anchor in src, "anchor not found (consent_mixes_retired_into_the_live_map)"
    return src.replace(
        anchor,
        '    "shared_trek_member": "MUTANT",\n' + anchor, 1)


def gate_restores_rule_zero_entirely(src: str) -> str:
    anchor = "    # Rule 1: same user → always skip."
    assert anchor in src, "anchor not found (gate_restores_rule_zero_entirely)"
    restored = (
        '    GATE_REASON_T1_SYSTEM = "t1_system_envelope"  # MUTANT\n'
        '    if envelope.get("tier") == "T1-system":  # MUTANT\n'
        '        return (False, GATE_REASON_T1_SYSTEM)\n\n'
    )
    return src.replace(anchor, restored + anchor, 1)


def gate_restores_only_the_t1_system_reason_code(src: str) -> str:
    anchor = 'GATE_REASON_CROSS_USER_ACTION = "cross_user_action_pending_approval"'
    assert anchor in src, "anchor not found (gate_restores_only_the_t1_system_reason_code)"
    return src.replace(
        anchor,
        anchor + '\nGATE_REASON_T1_SYSTEM = "t1_system_envelope"  # MUTANT', 1)


def gate_keeps_the_envelope_tier_param(src: str) -> str:
    anchor = "    actions_authorized: Iterable[str] | None,\n) -> tuple[bool, str]:"
    assert anchor in src, "anchor not found (gate_keeps_the_envelope_tier_param)"
    return src.replace(
        anchor,
        '    actions_authorized: Iterable[str] | None,\n'
        '    envelope_tier: str = "",  # MUTANT\n'
        '    envelope_issuer: str = "",  # MUTANT\n'
        ") -> tuple[bool, str]:", 1)


def envelope_restores_the_retired_tier(src: str) -> str:
    anchor = 'VALID_TIERS = {TIER_T1, TIER_T2, TIER_T3, TIER_T5}'
    assert anchor in src, "anchor not found (envelope_restores_the_retired_tier)"
    return src.replace(
        anchor,
        'TIER_T1_SYSTEM = "T1-system"  # MUTANT\n'
        'T1_SYSTEM_ISSUER = "beacon-system"  # MUTANT\n'
        'VALID_TIERS = {TIER_T1, TIER_T1_SYSTEM, TIER_T2, TIER_T3, TIER_T5}', 1)


def app_restores_the_retired_tier_carve_out(src: str) -> str:
    anchor = "        consent_operation_env = env_tier == envelope_mod.TIER_T2"
    assert anchor in src, "anchor not found (app_restores_the_retired_tier_carve_out)"
    return src.replace(
        anchor,
        '        consent_operation_env = env_tier in (  # MUTANT\n'
        '            "T1-system", envelope_mod.TIER_T2,\n'
        '        )', 1)


def envelope_drops_the_scheduler_key(src: str) -> str:
    anchor = "def scheduler_internal_key() -> str:"
    assert anchor in src, "anchor not found (envelope_drops_the_scheduler_key)"
    return src.replace(
        anchor,
        "def _removed_scheduler_internal_key() -> str:  # MUTANT", 1)


def gate_drops_the_same_user_rule(src: str) -> str:
    anchor = '''    if sender_user_id and sender_user_id == receiver_user_id:
        return (False, GATE_REASON_SAME_USER)'''
    assert anchor in src, "anchor not found (gate_drops_the_same_user_rule)"
    return src.replace(anchor, "    pass  # MUTANT", 1)


CASES = [
    ("判定を丸ごと戻す (引数経由)", GATE, gate_restores_the_rule,
     GATE_TEST + "::test_the_judge_has_no_trek_shaped_input_or_output"),
    ("確認省略を既定にする (引数なしで効く)", GATE,
     gate_bypasses_cross_user_unconditionally,
     GATE_TEST + "::test_shared_trek_no_longer_bypasses_the_gate"),
    ("確認省略を既定にする (在籍と確認省略の切り離し)", GATE,
     gate_bypasses_cross_user_unconditionally,
     GATE_TEST + "::test_shared_trek_no_longer_bypasses_the_gate"),
    ("拒否する前の最後の救済を戻す (HTTP 経路)", APP,
     app_restores_the_last_resort_rescue,
     BACKSTOP_TEST + "::test_shared_trek_cross_user_is_now_rejected_without_claim"),
    ("理由コードだけ戻す", GATE, gate_restores_only_the_constant,
     GATE_TEST + "::test_the_judge_has_no_trek_shaped_input_or_output"),
    ("使われない引数だけ残す", GATE, gate_keeps_a_vestigial_param,
     GATE_TEST + "::test_the_judge_has_no_trek_shaped_input_or_output"),
    ("session id の引数だけ残す", GATE, gate_keeps_the_session_grain_params,
     GATE_TEST + "::test_the_judge_has_no_trek_shaped_input_or_output"),
    ("監査に常に空の field を戻す", APP, app_restamps_the_audit_fields,
     AUDIT_TEST + "::test_the_server_no_longer_stamps_a_trek_id_into_the_audit_record"),
    ("送信側の確認免除を戻す", CONSENT, consent_restores_the_carve_out,
     CONSENT_TEST + "::test_shared_trek_is_no_longer_a_carve_out"),
    ("引退した理由を現役の辞書に戻す", CONSENT, consent_mixes_retired_into_the_live_map,
     ALIGN_TEST + "::test_retired_reasons_live_in_their_own_map_not_the_live_one"),
    ("規則 0 を丸ごと戻す", GATE, gate_restores_rule_zero_entirely,
     AUDIT_TEST + "::test_the_t1_system_bypass_is_retired_not_vacuous"),
    ("規則 0 の理由コードだけ戻す", GATE,
     gate_restores_only_the_t1_system_reason_code,
     GATE_TEST + "::test_the_judge_has_no_trek_shaped_input_or_output"),
    ("規則 0 の引数だけ残す", GATE, gate_keeps_the_envelope_tier_param,
     GATE_TEST + "::test_the_judge_has_no_trek_shaped_input_or_output"),
    ("消した tier を語彙に戻す", ENVELOPE, envelope_restores_the_retired_tier,
     ENVELOPE_TEST + "::test_the_retired_tier_cannot_be_issued"),
    ("送信側の carve-out に消した tier を戻す", APP,
     app_restores_the_retired_tier_carve_out,
     BACKSTOP_TEST + "::test_the_retired_server_signature_is_no_longer_a_carve_out"),
    ("スケジューラ鍵を一緒に消す", ENVELOPE, envelope_drops_the_scheduler_key,
     SCHEDULER_KEY_TEST),
    ("同一ユーザーの規則を一緒に消す", GATE, gate_drops_the_same_user_rule,
     GATE_TEST + "::test_gate_skip_when_sender_equals_receiver"),
]

def run_one(target: str):
    return ih.run_and_classify(target, ROOT)


def main() -> int:
    originals = {p: p.read_text(encoding="utf-8")
                 for p in (GATE, APP, CONSENT, ENVELOPE)}
    if not ih.check_baseline(BASELINE, ROOT):
        return 1

    bad = 0
    for label, path, mutate, target in CASES:
        try:
            path.write_text(mutate(originals[path]), encoding="utf-8")
            ih.invalidate_bytecode_cache(path, ROOT)
            went_red, tail = run_one(target)
        except AssertionError as exc:
            ih.restore(originals, ROOT)
            print(f"  SKIP  {label}: 当てる場所が無い ({exc}) — SKIP は緑と同じ害")
            bad += 1
            continue
        finally:
            ih.restore(originals, ROOT)
        print(("  OK  " if went_red else " MISS ") + label)
        print(f"          → {target}: {tail}")
        if not went_red:
            bad += 1

    print()
    if bad:
        print(f"NG: {bad} 件が「戻したのに赤くならない」か SKIP。偽の安全なので直すこと。")
        return 1
    if not ih.check_not_polluted(BASELINE, ROOT):
        return 1
    print()
    print(f"OK: {len(CASES)} 件すべて、守る対象を壊すと赤くなった。")
    return 0


if __name__ == "__main__":
    sys.exit(ih.guarded_main(main, sys.argv, USAGE, ROOT))
