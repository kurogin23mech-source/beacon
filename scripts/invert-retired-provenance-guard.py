#!/usr/bin/env python3
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import invert_harness as ih

USAGE = "引退した provenance channel のガードが「守る対象を壊したとき実際に赤くなるか」を測る 反転ハーネス。"

ROOT = pathlib.Path(__file__).resolve().parent.parent
BD = ROOT / "lib" / "bus_delivery.py"
CODEX = ROOT / "scripts" / "codex-inbox-hook.py"
CLAUDE = ROOT / "bin" / "beacon-bus-inbox-hook.py"
GUARD_TEST = "tests/test_retired_provenance_channels_e7077.py"
PINNED_TEST = "tests/test_bus_delivery.py"
CONSUMER_TEST = "tests/test_codex_retired_channel_notice_e7077.py"
COVERAGE_TEST = "tests/test_downgrade_reason_coverage_ms181.py"

def _invalidate_bytecode_cache(path: pathlib.Path) -> None:
    ih.invalidate_bytecode_cache(path, ROOT)


def _restore(originals: dict) -> None:
    ih.restore(originals, ROOT)


def drop_from_both_sets(src: str) -> str:
    anchor = '    "trek-trigger",\n    "trek-progress-check",'
    assert anchor in src, "anchor not found (drop_from_both_sets)"
    return src.replace(anchor, '    "trek-progress-check",', 1)
def retire_without_removing(src: str) -> str:
    anchor = ('RETIRED_PROVENANCE_CHANNELS: frozenset = frozenset({\n'
              '    "trek-trigger",')
    assert anchor in src, "anchor not found (retire_without_removing)"
    return src.replace(
        anchor,
        'RETIRED_PROVENANCE_CHANNELS: frozenset = frozenset({\n'
        '    "operation-trigger",\n'
        '    "trek-trigger",', 1)


def remove_the_retired_check(src: str) -> str:
    anchor = ("    if channel in retired_channels:\n"
              "        return (PROPOSE_TO_AI, AUTO_EXECUTE, "
              "DOWNGRADE_RETIRED_CHANNEL)\n")
    assert anchor in src, "anchor not found (remove_the_retired_check)"
    return src.replace(anchor, "", 1)


def move_retired_check_after_provenance(src: str) -> str:
    retired = ("    if channel in retired_channels:\n"
               "        return (PROPOSE_TO_AI, AUTO_EXECUTE, "
               "DOWNGRADE_RETIRED_CHANNEL)\n")
    prov = ("    if channel in provenance_channels and not "
            "has_required_provenance(event):\n"
            "        return (PROPOSE_TO_AI, AUTO_EXECUTE, "
            "DOWNGRADE_NON_SYSTEM_ENVELOPE)\n")
    assert retired + prov in src, "anchor not found (move_retired_check_after_provenance)"
    return src.replace(retired + prov, prov + retired, 1)


def collide_the_reason_tag(src: str) -> str:
    anchor = 'DOWNGRADE_RETIRED_CHANNEL = "retired-provenance-channel"'
    assert anchor in src, "anchor not found (collide_the_reason_tag)"
    return src.replace(anchor,
                       'DOWNGRADE_RETIRED_CHANNEL = "non-system-envelope"', 1)


def break_custom_channel_optin(src: str) -> str:
    anchor = ("    if channel in provenance_channels and not "
              "has_required_provenance(event):")
    assert anchor in src, "anchor not found (break_custom_channel_optin)"
    return src.replace(anchor, "    if not has_required_provenance(event):", 1)


def codex_folds_retired_into_allowlist_miss(src: str) -> str:
    anchor = ('        elif retired_tag is not None and reason == retired_tag:\n'
              '            counts["retired_still_allowlisted"] += 1\n')
    assert anchor in src, "anchor not found (codex_folds_retired_into_allowlist_miss)"
    return src.replace(anchor, "", 1)


def codex_swaps_the_counter_wiring(src: str) -> str:
    old = ('        if reason == bd.DOWNGRADE_NON_SYSTEM_ENVELOPE:\n'
           '            counts["provenance"] += 1\n'
           '        elif retired_tag is not None and reason == retired_tag:\n'
           '            counts["retired_still_allowlisted"] += 1\n')
    new = ('        if reason == bd.DOWNGRADE_NON_SYSTEM_ENVELOPE:\n'
           '            counts["retired_still_allowlisted"] += 1\n'
           '        elif retired_tag is not None and reason == retired_tag:\n'
           '            counts["provenance"] += 1\n')
    assert old in src, "anchor not found (codex_swaps_the_counter_wiring)"
    return src.replace(old, new, 1)


def codex_swaps_retired_and_live_awaiting_approval(src: str) -> str:
    old = '            if str(channel or "") in retired_channels:\n'
    new = '            if str(channel or "") not in retired_channels:\n'
    assert old in src, ("anchor not found "
                        "(codex_swaps_retired_and_live_awaiting_approval)")
    return src.replace(old, new, 1)


def codex_folds_unknown_into_allowlist_miss(src: str) -> str:
    old = ('        elif not reason:\n'
           '            if str(channel or "") in retired_channels:\n'
           '                counts["retired_not_allowlisted"] += 1\n'
           '                retired_not_allowlisted_channels.add(str(channel or ""))\n'
           '            else:\n'
           '                counts["allowlist"] += 1\n'
           '        else:\n'
           '            counts["other"] += 1\n')
    new = ('        else:\n'
           '            if str(channel or "") in retired_channels:\n'
           '                counts["retired_not_allowlisted"] += 1\n'
           '                retired_not_allowlisted_channels.add(str(channel or ""))\n'
           '            else:\n'
           '                counts["allowlist"] += 1\n'
           '        if False:\n'
           '            counts["other"] += 1\n')
    assert old in src, "anchor not found (codex_folds_unknown_into_allowlist_miss)"
    return src.replace(old, new, 1)


def claude_reverts_to_the_fixed_message(src: str) -> str:
    old = ('            f" — {_downgrade_advice(ev.get(\'_downgrade_reason\', \'\'), '
           'str(ev.get(\'channel\') or \'\'))}]"')
    new = ('            " — channel not in bus_auto_execute_channels]"')
    assert old in src, "anchor not found (claude_reverts_to_the_fixed_message)"
    return src.replace(old, new, 1)


def swap_the_retired_and_provenance_advice(src: str) -> str:
    prov = '        requirement = PROVENANCE_REQUIREMENTS.get(str(channel or ""))'
    ret = ('        return ("channel は allowlist 済だが、サーバが発行する channel では "\n'
           '                "なくなっています (= 古い opt-in が残った状態)。"\n'
           '                "`beacon bus auto-execute remove --channel <名前>` で外してください")')
    assert prov in src and ret in src, \
        "anchor not found (swap_the_retired_and_provenance_advice)"
    return src.replace(
        ret,
        '        return downgrade_advice(DOWNGRADE_NON_SYSTEM_ENVELOPE, channel)', 1)


def advice_ignores_the_channel(src: str) -> str:
    anchor = ('        requirement = PROVENANCE_REQUIREMENTS.get(str(channel or ""))')
    assert anchor in src, "anchor not found (advice_ignores_the_channel)"
    return src.replace(anchor, '        return _TREK_ADVICE\n' + anchor, 1)


def drop_the_advice_from_the_requirement(src: str) -> str:
    anchor = '_OPERATION_ADVICE = ('
    assert anchor in src, "anchor not found (drop_the_advice_from_the_requirement)"
    return src.replace(anchor, '_OPERATION_ADVICE = ""\n_UNUSED_ADVICE = (', 1)


def claude_keeps_its_own_copy_of_the_advice(src: str) -> str:
    anchor = '    return bd.downgrade_advice(reason, channel)'
    assert anchor in src, "anchor not found (claude_keeps_its_own_copy_of_the_advice)"
    return src.replace(
        anchor,
        '    if reason == bd.DOWNGRADE_NON_SYSTEM_ENVELOPE:\n'
        '        return ("channel は allowlist 済だが envelope が T1-system でない "\n'
        '                "(= 偽装の恐れ)。opt-in し直しても直りません")\n'
        '    return bd.downgrade_advice(reason, channel)', 1)


def make_a_gated_channel_unsatisfiable(src: str) -> str:
    tail = ('    OPERATION_TRIGGER_CHANNEL: ProvenanceRequirement(\n'
            '        has_approved_operation_envelope, _OPERATION_ADVICE),')
    head = ('GATED_PROVENANCE_CHANNELS = frozenset({\n    "operation-trigger",')
    assert tail in src and head in src, \
        "anchor not found (make_a_gated_channel_unsatisfiable)"
    return src.replace(
        tail,
        tail + '\n'
        '    "nobody-can-satisfy-me": ProvenanceRequirement(lambda ev: False, "x"),',
        1).replace(
        head,
        'GATED_PROVENANCE_CHANNELS = frozenset({\n'
        '    "nobody-can-satisfy-me",\n    "operation-trigger",', 1)


def point_a_channel_at_the_wrong_predicate(src: str) -> str:
    anchor = ('    OPERATION_TRIGGER_CHANNEL: ProvenanceRequirement(\n'
              '        has_approved_operation_envelope, _OPERATION_ADVICE),')
    assert anchor in src, "anchor not found (point_a_channel_at_the_wrong_predicate)"
    return src.replace(
        anchor,
        '    OPERATION_TRIGGER_CHANNEL: ProvenanceRequirement(\n        (lambda ev: isinstance(ev.get("envelope"), dict)  # MUTANT\n         and ev["envelope"].get("tier") == "T1-system"\n         and ev["envelope"].get("issuer") == "beacon-system"),\n        _OPERATION_ADVICE),', 1)


def codex_freezes_a_byte_identical_copy(src: str) -> str:
    anchor = '        f"\\n    - channel={ch or \'?\'}: {bd.downgrade_advice(reason, ch)}"'
    assert anchor in src, "anchor not found (codex_freezes_a_byte_identical_copy)"
    frozen = anchor.replace("{bd.downgrade_advice(reason, ch)}",
                            "{_FROZEN_ADVICE.get(ch) or bd.downgrade_advice(reason, ch)}")
    assert frozen != anchor, "frozen 差し替えが効いていない (当て先の形が変わった)"
    return src.replace(anchor, frozen, 1).replace(
        'def _render_channel_advice_lines(',
        '_FROZEN_ADVICE = {"operation-trigger": "frozen copy"}\n\n\n'
        'def _render_channel_advice_lines(', 1)


def codex_folds_all_channels_into_one_line(src: str) -> str:
    anchor = '    if bd is None or not channels:'
    assert anchor in src, "anchor not found (codex_folds_all_channels_into_one_line)"
    return src.replace(anchor, '    if True:', 1)


def accept_the_retired_proof_again(src: str) -> str:
    anchor = ("    OPERATION_TRIGGER_CHANNEL: ProvenanceRequirement(\n"
              "        has_approved_operation_envelope, _OPERATION_ADVICE),")
    assert anchor in src, "anchor not found (accept_the_retired_proof_again)"
    return src.replace(
        anchor,
        '    OPERATION_TRIGGER_CHANNEL: ProvenanceRequirement(\n        (lambda ev: isinstance(ev.get("envelope"), dict)  # MUTANT\n         and ev["envelope"].get("tier") == "T1-system"\n         and ev["envelope"].get("issuer") == "beacon-system"),\n        _OPERATION_ADVICE),', 1)


def drop_the_scope_match(src: str) -> str:
    anchor = ("    return bool(scope) and bool(op_id) and scope == op_id")
    assert anchor in src, "anchor not found (drop_the_scope_match)"
    return src.replace(anchor, "    return True", 1)


def treat_absence_as_a_match(src: str) -> str:
    anchor = ("    return bool(scope) and bool(op_id) and scope == op_id")
    assert anchor in src, "anchor not found (treat_absence_as_a_match)"
    return src.replace(anchor, "    return scope == op_id", 1)


def fail_open_on_undeclared_channel(src: str) -> str:
    anchor = "    if requirement is None:\n        return False"
    assert anchor in src, "anchor not found (fail_open_on_undeclared_channel)"
    return src.replace(
        anchor, "    if requirement is None:\n        return True", 1)


def let_the_set_and_map_drift(src: str) -> str:
    anchor = 'GATED_PROVENANCE_CHANNELS = frozenset({\n    "operation-trigger",'
    assert anchor in src, "anchor not found (let_the_set_and_map_drift)"
    return src.replace(
        anchor,
        'GATED_PROVENANCE_CHANNELS = frozenset({\n    "nobody-declares-me",'
        '\n    "operation-trigger",', 1)


def declare_a_reason_without_advice(src: str) -> str:
    anchor = 'DOWNGRADE_RETIRED_CHANNEL = "retired-provenance-channel"'
    assert anchor in src, "anchor not found (declare_a_reason_without_advice)"
    return src.replace(
        anchor,
        anchor + '\nDOWNGRADE_FUTURE_REASON_FOR_INVERSION = "future-reason"',
        1)


CASES = [
    ("operation-trigger が引退した証拠を再び受け付ける (= 偽の緑に戻す)", BD,
     accept_the_retired_proof_again,
     PINNED_TEST + "::TestClassifyAutoExecute::"
     "test_retired_server_minted_shape_no_longer_passes"),
    ("承認が発火する op_id を名指しているかを見ない", BD, drop_the_scope_match,
     PINNED_TEST + "::TestClassifyAutoExecute::"
     "test_approval_for_a_different_operation_is_rejected"),
    ("不在を合致に畳む (scope も op_id も空で通す)", BD, treat_absence_as_a_match,
     PINNED_TEST + "::TestHasApprovedOperationEnvelope::"
     "test_empty_scope_and_empty_op_id_do_not_match"),
    ("要求未宣言の channel に何も求めない (= 開いた門を閉じて見せる)", BD,
     fail_open_on_undeclared_channel,
     PINNED_TEST + "::TestHasRequiredProvenance::"
     "test_undeclared_channel_fails_closed"),
    ("gated 集合と要求表をズラす", BD, let_the_set_and_map_drift,
     PINNED_TEST + "::TestHasRequiredProvenance::"
     "test_gated_channels_match_their_requirements"),
    ("どちらの集合からも落とす (= 本番の事故そのもの)", BD, drop_from_both_sets,
     GUARD_TEST + "::TestClassificationCoverage::"
     "test_every_known_gated_channel_is_classified"),
    ("現役と引退済みの両方に入れる", BD, retire_without_removing,
     GUARD_TEST + "::TestClassificationCoverage::test_the_two_sets_do_not_overlap"),
    ("引退の判定そのものを外す", BD, remove_the_retired_check,
     GUARD_TEST + "::TestRetiredChannelIsDowngraded::"
     "test_retired_channel_downgraded_even_when_allowlisted"),
    ("引退の判定を provenance の後ろに置く", BD, move_retired_check_after_provenance,
     GUARD_TEST + "::TestRetiredChannelIsDowngraded::"
     "test_retired_wins_over_provenance_when_a_caller_passes_both"),
    ("理由タグを既存のものと衝突させる", BD, collide_the_reason_tag,
     GUARD_TEST + "::TestReasonTagIsConsumable::"
     "test_reason_tag_is_exported_and_distinct"),
    ("独自 channel の opt-in を署名必須にする (silent scope 縮小)", BD,
     break_custom_channel_optin,
     PINNED_TEST + "::TestClassifyAutoExecute::"
     "test_non_provenance_channel_kept_without_envelope"),
    ("消費側が引退を allowlist-miss に畳む", CODEX,
     codex_folds_retired_into_allowlist_miss,
     CONSUMER_TEST + "::TestCodexTallyIsWiredToTheRightCounter"),
    ("配線だけを逆転させる (トークンは一切変えない)", CODEX,
     codex_swaps_the_counter_wiring,
     CONSUMER_TEST + "::TestCodexTallyIsWiredToTheRightCounter"),
    ("引退+未許可 と 現役+未許可 の判定を入れ替える", CODEX,
     codex_swaps_retired_and_live_awaiting_approval,
     CONSUMER_TEST + "::TestRetiredUnapprovedIsCountedApart"),
    ("未知の理由を allowlist-miss に畳む", CODEX,
     codex_folds_unknown_into_allowlist_miss,
     CONSUMER_TEST + "::TestCodexTallyIsWiredToTheRightCounter::"
     "test_unknown_reason_is_not_folded_into_allowlist_miss"),
    ("Claude 側を固定文言に戻す (AX の misleading)", CLAUDE,
     claude_reverts_to_the_fixed_message,
     CONSUMER_TEST + "::TestClaudeHookRendersPerReasonAdvice"),
    ("案内文だけを逆転させる (判定条件は触らない)", BD,
     swap_the_retired_and_provenance_advice,
     CONSUMER_TEST + "::TestClaudeHookRendersPerReasonAdvice"),
    ("理由を足して案内の分岐を忘れる (Claude 側)", BD,
     declare_a_reason_without_advice,
     COVERAGE_TEST + "::test_every_declared_reason_has_advice_of_its_own"),
    ("理由を足してカウンタを忘れる (Codex 側)", BD,
     declare_a_reason_without_advice,
     COVERAGE_TEST + "::test_every_declared_reason_lands_in_its_own_counter"),
    ("証拠欠落の案内が channel を見ない (= high の状態そのもの)", BD,
     advice_ignores_the_channel,
     CONSUMER_TEST + "::TestProvenanceAdviceIsChannelAware::"
     "test_operation_trigger_names_the_approval_recovery"),
    ("ゲートした channel が回復手段を宣言しない", BD,
     drop_the_advice_from_the_requirement,
     CONSUMER_TEST + "::TestProvenanceAdviceIsChannelAware::"
     "test_every_gated_channel_declares_a_recovery"),
    ("Claude 側が共有層を呼ばず自分の固定文を持つ", CLAUDE,
     claude_keeps_its_own_copy_of_the_advice,
     CONSUMER_TEST + "::TestBothHooksShareOneAdviceSource"),
    ("Codex 側が channel ごとの案内を 1 つに畳む", CODEX,
     codex_folds_all_channels_into_one_line,
     "tests/test_codex_inbox_autonomy_e5803.py::"
     "test_mixed_provenance_batch_names_each_channels_own_recovery"),
    ("満たせない門を足す (宣言だけ測っていた偽の緑)", BD,
     make_a_gated_channel_unsatisfiable,
     GUARD_TEST + "::TestGatedChannelsAreActuallySatisfiable"),
    ("channel の述語を別物に差し替える (本物の封筒が拒否される)", BD,
     point_a_channel_at_the_wrong_predicate,
     GUARD_TEST + "::TestGatedChannelsAreActuallySatisfiable::"
     "test_a_properly_proven_event_is_kept_with_default_args"),
    ("Codex に byte 一致の凍結コピーを埋める (等値比較では捕まらない)", CODEX,
     codex_freezes_a_byte_identical_copy,
     CONSUMER_TEST + "::TestBothHooksShareOneAdviceSource::"
     "test_codex_hook_follows_the_shared_source"),
]


BASELINE = [GUARD_TEST, PINNED_TEST, CONSUMER_TEST]


def run(target: str) -> tuple:
    return ih.run_and_classify(target, ROOT)


def main() -> int:
    originals = {p: p.read_text(encoding="utf-8") for p in (BD, CODEX, CLAUDE)}
    if not ih.check_baseline(BASELINE, ROOT):
        return 1

    bad = 0
    for label, path, mutate, target in CASES:
        try:
            path.write_text(mutate(originals[path]), encoding="utf-8")
            _invalidate_bytecode_cache(path)
            went_red, tail = run(target)
        except AssertionError as exc:
            _restore(originals)
            print("  SKIP  %s: 当てる場所が無い (%s) — SKIP は緑と同じ害なので、"
                  "壊し方を実装に合わせて直すこと" % (label, exc))
            bad += 1
            continue
        finally:
            _restore(originals)
        print(("  OK  " if went_red else " MISS ") + label)
        print("          → %s" % tail)
        if not went_red:
            bad += 1

    print()
    if bad:
        print("NG: %d 件が「壊したのに赤くならない」か SKIP。偽の安全なので直すこと。" % bad)
        return 1
    if not ih.check_not_polluted(BASELINE, ROOT):
        return 1
    print()
    print("OK: %d 件すべて、守る対象を壊すと赤くなった。" % len(CASES))
    return 0


def _final_cleanup(originals: dict) -> None:
    _restore(originals)


if __name__ == "__main__":
    sys.exit(ih.guarded_main(main, sys.argv, USAGE, ROOT))
