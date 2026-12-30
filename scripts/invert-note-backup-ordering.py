#!/usr/bin/env python3
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import invert_harness as ih

USAGE = "メモ (session note) まわりの安全装置が、壊したとき実際に赤くなるかを測る 反転ハーネス。"

ROOT = pathlib.Path(__file__).resolve().parent.parent
NOTE = ROOT / "lib" / "cmd_note.py"
BIN = ROOT / "bin" / "beacon"
GATE = ROOT / "lib" / "readonly_gate.py"
TARGET_FILES = (NOTE, BIN, GATE)

BACKUP_TEST = "tests/test_note_clear_backup_e6656.py"
REAP_TEST = "tests/test_note_reap_io_seam_e7150.py"
TRUTH_TEST = "tests/test_note_list_truth_source_e6655.py"
HELP_TEST = "tests/test_note_help_destructive_guard_e6654.py"
FLAG_TEST = "tests/test_note_flag_value_guard_e7150.py"
BASELINE = [BACKUP_TEST, REAP_TEST, TRUTH_TEST, HELP_TEST, FLAG_TEST]

LOCAL_LEG = "test_unwritable_local_backup_aborts_without_deleting_anything"
CLOUD_LEG = "test_unreadable_cloud_aborts_without_deleting_anything"


def swallow_the_backup_failure(src: str) -> str:
    anchor = ('    except OSError as exc:\n'
              '        print("Aborted: 退避を書けません (%s)。何も削除していません。" % exc,\n'
              '              file=sys.stderr)\n'
              '        sys.exit(1)\n')
    assert anchor in src, "anchor not found (swallow_the_backup_failure)"
    return src.replace(
        anchor,
        '    except OSError as exc:\n'
        '        backup_desc = "(退避なし: %s)" % exc  # MUTANT: 飲んで続ける\n',
        1)


def continue_after_an_unreadable_cloud(src: str) -> str:
    anchor = ('            print("  何も削除していません (退避の取れない削除は行いません)。",\n'
              '                  file=sys.stderr)\n'
              '            sys.exit(1)\n')
    assert anchor in src, "anchor not found (continue_after_an_unreadable_cloud)"
    return src.replace(
        anchor,
        '            print("  何も削除していません (退避の取れない削除は行いません)。",\n'
        '                  file=sys.stderr)\n'
        '            cloud_error = ""  # MUTANT: 読めなかったことを忘れて続ける\n',
        1)


def let_the_backup_failure_escape_raw(src: str) -> str:
    anchor = ('    try:\n'
              '        backup_desc = write_backups(local, cloud, project_id)\n'
              '    except OSError as exc:\n'
              '        print("Aborted: 退避を書けません (%s)。何も削除していません。" % exc,\n'
              '              file=sys.stderr)\n'
              '        sys.exit(1)\n')
    assert anchor in src, "anchor not found (let_the_backup_failure_escape_raw)"
    return src.replace(
        anchor,
        '    backup_desc = write_backups(local, cloud, project_id)  # MUTANT: 素で落ちる\n',
        1)


def skip_the_cloud_snapshot(src: str) -> str:
    anchor = ('    if project_id:\n'
              '        cb = _cloud_backup_path()\n')
    assert anchor in src, "anchor not found (skip_the_cloud_snapshot)"
    return src.replace(
        anchor,
        '    if False:  # MUTANT: cloud の退避を飛ばす\n'
        '        cb = _cloud_backup_path()\n',
        1)


def swallow_the_list_notes_exception(src: str) -> str:
    anchor = ('    except Exception as exc:  # network / server error\n'
              '        return [], f"{type(exc).__name__}: {exc}"\n')
    assert anchor in src, "anchor not found (swallow_the_list_notes_exception)"
    return src.replace(
        anchor,
        '    except Exception:  # MUTANT: 読めなかったことを空として返す\n'
        '        return [], ""\n',
        1)


def never_arm_the_help_gate(src: str) -> str:
    anchor = "    export BEACON_HELP_ONLY=1\n"
    assert anchor in src, "anchor not found (never_arm_the_help_gate)"
    return src.replace(
        anchor, "    : # MUTANT: ゲートを立てない\n", 1)


def open_the_gate_when_the_ledger_is_unavailable(src: str) -> str:
    anchor = ('    except Exception:\n'
              '        return False\n'
              '    return bool(entry) and entry.get("cls") == "Q"\n')
    assert anchor in src, "anchor not found (open_the_gate_when_the_ledger_is_unavailable)"
    return src.replace(
        anchor,
        '    except Exception:\n'
        '        return True  # MUTANT: 台帳が無いとき全 verb を通す\n'
        '    return bool(entry) and entry.get("cls") == "Q"\n',
        1)


def open_the_gate_for_an_unclassified_verb(src: str) -> str:
    anchor = '    return bool(entry) and entry.get("cls") == "Q"\n'
    assert anchor in src, "anchor not found (open_the_gate_for_an_unclassified_verb)"
    return src.replace(
        anchor,
        '    # MUTANT: 未分類 (= 分類忘れ) を安全側として通す\n'
        '    return (not entry) or entry.get("cls") == "Q"\n',
        1)


def swallow_a_stray_positional_as_json(src: str) -> str:
    anchor = '                        *)      _guard_no_positional "note list" "$1" ;;\n'
    assert anchor in src, "anchor not found (swallow_a_stray_positional_as_json)"
    return src.replace(
        anchor,
        '                        *)      note_json="1"; shift ;;  # MUTANT: 飲む\n',
        1)


CASES = [
    ("local の退避が書けなくても削除を続ける (judge の M3b)",
     NOTE, swallow_the_backup_failure, f"{BACKUP_TEST}::{LOCAL_LEG}"),
    ("cloud が読めなくても削除を続ける (local 脚の鏡像)",
     NOTE, continue_after_an_unreadable_cloud, f"{BACKUP_TEST}::{CLOUD_LEG}"),
    ("local の退避が書けなくても刈り取りを続ける",
     NOTE, swallow_the_backup_failure,
     f"{REAP_TEST}::test_unwritable_backup_aborts_the_reap_end_to_end"),
    ("退避の失敗を素の例外で落とす (中止の告知が無い)",
     NOTE, let_the_backup_failure_escape_raw, f"{BACKUP_TEST}::{LOCAL_LEG}"),
    ("cloud の退避を飛ばして local だけ書く",
     NOTE, skip_the_cloud_snapshot, BACKUP_TEST),
    ("M2b: cloud の読み取り例外を空の error として返す",
     NOTE, swallow_the_list_notes_exception,
     f"{TRUTH_TEST}::test_a_raising_client_becomes_a_non_empty_error"),
    ("M1: help の素通りでゲートを立てない",
     BIN, never_arm_the_help_gate,
     f"{HELP_TEST}::test_bin_beacon_sets_help_only_on_the_fall_through"),
    ("M8: 台帳が import できないときゲートを通す",
     GATE, open_the_gate_when_the_ledger_is_unavailable,
     f"{HELP_TEST}::test_the_gate_refuses_when_the_ledger_cannot_be_imported"),
    ("M8: 未分類の verb をゲートが通す",
     GATE, open_the_gate_for_an_unclassified_verb,
     f"{HELP_TEST}::test_the_gate_refuses_an_unclassified_verb"),
    ("M14: 余分な位置引数を --json として飲む",
     BIN, swallow_a_stray_positional_as_json, FLAG_TEST),
]

def run_one(target: str):
    return ih.run_and_classify(target, ROOT)


def main() -> int:
    originals = {p: p.read_text(encoding="utf-8") for p in TARGET_FILES}
    if not ih.check_baseline(BASELINE, ROOT):
        return 1

    bad = 0
    for label, path, mutate, target in CASES:
        try:
            mutated = mutate(originals[path])
            assert len(mutated) != len(originals[path]), \
                "変異がファイルサイズを変えていない (stale .pyc で偽の結果になる)"
            path.write_text(mutated, encoding="utf-8")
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
        print(f"NG: {bad} 件が「壊したのに赤くならない」か SKIP。偽の安全なので直すこと。")
        return 1
    if not ih.check_not_polluted(BASELINE, ROOT):
        return 1
    print()
    print(f"OK: {len(CASES)} 件すべて、守る対象を壊すと赤くなった。")
    return 0


if __name__ == "__main__":
    sys.exit(ih.guarded_main(main, sys.argv, USAGE, ROOT))
