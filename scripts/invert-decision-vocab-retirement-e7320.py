#!/usr/bin/env python3
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import invert_harness as ih

USAGE = "引退した判断種別のガードが「守る対象を壊したとき実際に赤くなるか」を測る 反転ハーネス。"

ROOT = pathlib.Path(__file__).resolve().parent.parent
VOCAB = ROOT / "lib" / "decision_vocab.py"
CLI = ROOT / "lib" / "cmd_decision.py"

PIN_TEST = "tests/test_trek_record_read_surface_e7081.py"
SCHEMA_TEST = "tests/test_decision_event_schema.py"
COVERAGE_TEST = "tests/test_decision_capture_coverage_ms166.py"
RECOGNITION_TEST = "tests/test_decision_kind_recognition_e6633.py"

RETIRED_PIN = (PIN_TEST + "::test_the_decision_vocabulary_keeps_the_trek_kinds")
NO_TYPO_PIN = (PIN_TEST + "::test_retired_kinds_do_not_trigger_the_typo_warning")


def drop_a_retired_kind_from_the_dict(src: str) -> str:
    anchor = '''    "trek-review":
        "【引退した種別】共同作業空間 (Trek) の leader が配下の作業を検分した判断。"
        "ms-185 で Trek 本体を落としたため、この判断を書く継ぎ目は無くなりました。",
'''
    assert anchor in src, "anchor not found (drop_a_retired_kind_from_the_dict)"
    out = src.replace(anchor, "", 1)
    return out


def empty_the_explanation(src: str) -> str:
    anchor = '''    "halt":
        "【引退した種別】自律で進んでいる作業の綱を引いて止めた判断。ms-185 で Trek "
        "本体を落としたため、この判断を書く継ぎ目は無くなりました。",
'''
    assert anchor in src, "anchor not found (empty_the_explanation)"
    return src.replace(anchor, '    "halt": "",\n', 1)


def promote_a_retired_kind_back_into_known(src: str) -> str:
    anchor = '        "dm-send", "scope-approval",'
    assert anchor in src, "anchor not found (promote_a_retired_kind_back_into_known)"
    return src.replace(anchor, '        "dm-send", "scope-approval", "trek-review",', 1)


def drop_retired_from_the_recognized_set(src: str) -> str:
    anchor = "                     | set(_RETIRED_KINDS))"
    assert anchor in src, "anchor not found (drop_retired_from_the_recognized_set)"
    return src.replace(anchor, "                     )", 1)


def drop_the_json_disclosure(src: str) -> str:
    anchor = ('            out["kind_retired"] = bool(_retired)\n'
              '            out["kind_retired_explanation"] = _retired\n')
    assert anchor in src, "anchor not found (drop_the_json_disclosure)"
    return src.replace(anchor, "", 1)


def drop_the_retired_kinds_field(src: str) -> str:
    anchor = '            out["retired_kinds"] = sorted(set(_RETIRED_KINDS) & set(_known))\n'
    assert anchor in src, "anchor not found (drop_the_retired_kinds_field)"
    return src.replace(anchor, "", 1)


def drop_the_text_disclosure_when_empty(src: str) -> str:
    anchor = ('        if _retired:\n'
              '            print(f"  \u2139 {_retired}")\n')
    assert anchor in src, "anchor not found (drop_the_text_disclosure_when_empty)"
    return src.replace(anchor, "", 1)


def drop_the_text_disclosure_when_rows(src: str) -> str:
    anchor = ('\n    if _retired:\n'
              '        print(f"  \u2139 {_retired}")\n')
    assert anchor in src, "anchor not found (drop_the_text_disclosure_when_rows)"
    return src.replace(anchor, "\n", 1)


def drop_the_retired_mark_in_the_list(src: str) -> str:
    anchor = '        out.append(f"{k} (\u5f15\u9000)" if k in _RETIRED_KINDS else k)'
    assert anchor in src, "anchor not found (drop_the_retired_mark_in_the_list)"
    return src.replace(anchor, "        out.append(k)", 1)


def drop_the_write_side_disclosure(src: str) -> str:
    anchor = '        if _explain_retired(kind):'
    assert anchor in src, "anchor not found (drop_the_write_side_disclosure)"
    return src.replace(anchor, "        if False:", 1)


EXPECT_RED = [
    ("引退辞書から項目を落とす",
     VOCAB, drop_a_retired_kind_from_the_dict, RETIRED_PIN),
    ("説明文を空にする (鍵だけ在って意味が解決できない)",
     VOCAB, empty_the_explanation, RETIRED_PIN),
    ("引退種別を KNOWN に戻す (= 被覆の検査が永久に赤くなる形)",
     VOCAB, promote_a_retired_kind_back_into_known, RETIRED_PIN),
    ("引退種別を KNOWN に戻す → 捕獲被覆の検査も赤くなる",
     VOCAB, promote_a_retired_kind_back_into_known,
     COVERAGE_TEST + "::test_decision_capture_covers_known_kinds"),
    ("引退種別を KNOWN に戻す → 「外れていること」の固定も赤くなる",
     VOCAB, promote_a_retired_kind_back_into_known,
     SCHEMA_TEST + "::test_known_kinds_documented_but_vocabulary_open"),
    ("読み側の結合から引退辞書を外す (偽の綴り違い警告が戻る)",
     CLI, drop_retired_from_the_recognized_set, NO_TYPO_PIN),
    ("読み側の結合から引退辞書を外す → コードが書く種別の被覆も赤くなる",
     CLI, drop_retired_from_the_recognized_set,
     RECOGNITION_TEST + "::test_recognized_set_consumes_the_ledger_not_only_the_vocabulary"),
    ("読み出しの --json から引退の開示 2 field を消す", CLI, drop_the_json_disclosure,
     RECOGNITION_TEST + "::test_json_and_text_never_disagree"),
    ("候補一覧の『どれが引退か』を --json から消す", CLI, drop_the_retired_kinds_field,
     RECOGNITION_TEST + "::test_the_candidate_list_marks_which_kinds_are_retired"),
    ("0 件のときの text 開示を消す", CLI, drop_the_text_disclosure_when_empty,
     RECOGNITION_TEST + "::test_json_and_text_never_disagree"),
    ("件数が在るときの text 開示だけを消す (片方の枝)", CLI,
     drop_the_text_disclosure_when_rows,
     RECOGNITION_TEST + "::test_json_and_text_never_disagree"),
    ("候補一覧の引退の印を外す", CLI, drop_the_retired_mark_in_the_list,
     RECOGNITION_TEST + "::test_the_candidate_list_marks_which_kinds_are_retired"),
    ("書き込み側の開示を消す", CLI, drop_the_write_side_disclosure,
     RECOGNITION_TEST + "::test_recording_a_retired_kind_is_disclosed_on_both_faces"),
]

EXPECT_GREEN = [
]

BASELINE = [PIN_TEST, SCHEMA_TEST, COVERAGE_TEST, RECOGNITION_TEST]


def main() -> int:
    originals = {p: p.read_text(encoding="utf-8") for p in (VOCAB, CLI)}
    if not ih.check_baseline(BASELINE, ROOT):
        return 1

    bad = 0
    for cases, want_red in ((EXPECT_RED, True), (EXPECT_GREEN, False)):
        for label, path, mutate, target in cases:
            try:
                path.write_text(mutate(originals[path]), encoding="utf-8")
                ih.invalidate_bytecode_cache(path, ROOT)
                went_red, tail = ih.run_and_classify(target.split(), ROOT)
            except AssertionError as exc:
                ih.restore(originals, ROOT)
                print("  SKIP  %s: 当てる場所が無い (%s) — SKIP は緑と同じ害なので、"
                      "壊し方を実装に合わせて直すこと" % (label, exc))
                bad += 1
                continue
            finally:
                ih.restore(originals, ROOT)
            ok = (went_red == want_red)
            print(("  OK  " if ok else " MISS ") + label)
            print("          → %s" % tail)
            if not ok:
                bad += 1
                print("          期待: %s / 実際: %s"
                      % ("赤" if want_red else "緑", "赤" if went_red else "緑"))

    print()
    if bad:
        print("NG: %d 件が期待と違うか SKIP。偽の安全なので直すこと。" % bad)
        return 1
    if not ih.check_not_polluted(BASELINE, ROOT):
        return 1
    print()
    print("OK: %d 件すべて期待どおり (赤 %d / 緑 %d)。"
          % (len(EXPECT_RED) + len(EXPECT_GREEN), len(EXPECT_RED), len(EXPECT_GREEN)))
    return 0


if __name__ == "__main__":
    sys.exit(ih.guarded_main(main, sys.argv, USAGE, ROOT))
