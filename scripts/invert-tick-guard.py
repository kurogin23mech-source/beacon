#!/usr/bin/env python3
from __future__ import annotations

import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import invert_harness as ih

USAGE = "定期発火のガード 2 本 (構文木 + HTTP 配線) の各主張が「守る対象を壊したとき実際に赤くなるか」 を 1 件ずつ測る反転ハーネス。"

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP = ROOT / "server" / "app.py"
WATCHDOG = ROOT / "lib" / "tick_health.py"
MONITOR = ROOT / "scripts" / "tick-health-monitor.py"
AST_TEST = "tests/test_tick_now_iso_binding.py"
WIRE_TEST = "tests/test_system_tick_entrypoint_e7065.py"
SOURCE_TEST = "tests/test_scheduled_source_registry_e7066.py"
BASELINE = [AST_TEST, WIRE_TEST, SOURCE_TEST]


def mutate_now_iso_into_branch(src: str) -> str:
    anchor = '    now_iso = now.strftime("%Y-%m-%dT%H:%M:%S.%fZ")\n'
    assert anchor in src, "anchor not found (mutate_now_iso_into_branch)"
    return src.replace(
        anchor,
        "    if now is not None:\n"
        '        now_iso = now.strftime("%Y-%m-%dT%H:%M:%S.%fZ")\n',
        1)


def mutate_drop_logger(src: str) -> str:
    idx = src.rindex("_fire_due_scheduled(now_iso)")
    window = src[idx: idx + 600]
    assert "_server_logger.error" in window, "anchor not found (mutate_drop_logger)"
    return src[:idx] + window.replace("_server_logger.error", "_noop_logger_X", 1) \
        + src[idx + 600:]


def mutate_drop_new_entrypoint(src: str) -> str:
    return src.replace('@app.post("/api/system/tick")',
                       '@app.post("/api/system/tick-MUTANT")', 1)


def mutate_drop_old_entrypoint(src: str) -> str:
    return src.replace('@app.post("/api/system/trek-scheduler/tick")',
                       '@app.post("/api/system/trek-scheduler/tick-MUTANT")', 1)


def mutate_rename_system_tick(src: str) -> str:
    return src.replace("def _run_system_tick(", "def _run_system_tick_RENAMED(", 1)


def mutate_old_entrypoint_stops_forwarding(src: str) -> str:
    anchor = "    return system_tick_endpoint(body, request)"
    assert anchor in src, "anchor not found (mutate_old_entrypoint_stops_forwarding)"
    return src.replace(anchor, "    return {}  # MUTANT: 転送をやめた", 1)


def mutate_new_entrypoint_skips_auth(src: str) -> str:
    anchor = "    _require_scheduler_key(request)\n    return _run_system_tick(body)"
    assert anchor in src, "anchor not found (mutate_new_entrypoint_skips_auth)"
    return src.replace(anchor, "    return _run_system_tick(body)  # MUTANT", 1)


def mutate_drop_tick_health_stamp(src: str) -> str:
    anchor = '    _last_tick_at = now.strftime("%Y-%m-%dT%H:%M:%S.%fZ")'
    assert anchor in src, "anchor not found (mutate_drop_tick_health_stamp)"
    return src.replace(anchor, "    _last_tick_at = None  # MUTANT", 1)


def mutate_drop_scheduled_fires_from_response(src: str) -> str:
    anchor = '        # ms-107 e-3434 chunk 3b — scheduled things fired on this tick.\n        "scheduled_fires": scheduled_fires,\n'
    assert anchor in src, "anchor not found (mutate_drop_scheduled_fires_from_response)"
    return src.replace(anchor, "", 1)


def mutate_drop_deadline_source(src: str) -> str:
    anchor = '    ("deadline", _fire_due_deadlines),\n'
    assert anchor in src, "anchor not found (mutate_drop_deadline_source)"
    return src.replace(anchor, "", 1)


_LITERAL = '["operation", "deadline"],  # MUTANT'


def _literalize(src: str, preceding: str, what: str) -> str:
    i = src.index(preceding) if preceding in src else -1
    assert i >= 0, f"anchor not found ({what}: preceding)"
    target = '"scheduled_sources": list(SCHEDULED_SOURCE_NAMES),'
    j = src.find(target, i)
    assert j >= 0, f"anchor not found ({what}: target)"
    return src[:j] + f'"scheduled_sources": {_LITERAL}' + src[j + len(target):]


def mutate_literal_in_last_tick_report(src: str) -> str:
    return _literalize(src, '"scheduled_fires": len(scheduled_fires)',
                       "mutate_literal_in_last_tick_report")


def mutate_literal_in_tick_response(src: str) -> str:
    return _literalize(src, "# ms-185 e-7066 — どの source を回したか",
                       "mutate_literal_in_tick_response")


def mutate_literal_in_tick_health(src: str) -> str:
    return _literalize(src, '"last_tick_report": _last_tick_report,',
                       "mutate_literal_in_tick_health")


def mutate_drop_source_stamp(src: str) -> str:
    anchor = '                _entry.setdefault("source", _source_name)'
    assert anchor in src, "anchor not found (mutate_drop_source_stamp)"
    return src.replace(anchor, "                pass  # MUTANT", 1)


def mutate_tick_health_hides_sources(src: str) -> str:
    anchor = '        "scheduled_sources": list(SCHEDULED_SOURCE_NAMES),\n    }'
    assert anchor in src, "anchor not found (mutate_tick_health_hides_sources)"
    return src.replace(anchor, "    }", 1)


def mutate_call_deadline_outside_registry(src: str) -> str:
    anchor = ("        for _source_name, _fire_source in SCHEDULED_SOURCES:\n")
    assert anchor in src, "anchor not found (mutate_call_deadline_outside_registry)"
    return src.replace(
        anchor,
        "        _fire_due_deadlines(pid, now_iso, report)  # MUTANT\n" + anchor, 1)


def mutate_verdict_ignores_the_breakdown(src: str) -> str:
    anchor = "    failing = failing_scheduled_sources(fire_summary, required)\n"
    assert anchor in src, "anchor not found (mutate_verdict_ignores_the_breakdown)"
    return src.replace(anchor, "    failing = []  # MUTANT\n", 1)


def mutate_alert_ignores_failing(src: str) -> str:
    anchor = 'return bool(sources) and sources.get("status") in ("missing", "failing")'
    assert anchor in src, "anchor not found (mutate_alert_ignores_failing)"
    return src.replace(
        anchor, 'return bool(sources) and sources.get("status") == "missing"  # MUTANT', 1)


def mutate_failing_predicate_ignores_fired(src: str) -> str:
    anchor = "        if errors > 0 and fired == 0:"
    assert anchor in src, "anchor not found (mutate_failing_predicate_ignores_fired)"
    return src.replace(anchor, "        if errors > 0:  # MUTANT", 1)


def mutate_monitor_drops_the_breakdown(src: str) -> str:
    anchor = ("        fire_summary=(_report or {}).get(\"scheduled_by_source\")\n"
              "        if isinstance(_report, dict) else None,\n")
    assert anchor in src, "anchor not found (mutate_monitor_drops_the_breakdown)"
    return src.replace(anchor, "", 1)


CASES = [
    ("now_iso を条件分岐の中へ (ms-66 の穴)", mutate_now_iso_into_branch,
     "test_now_iso_bound_unconditionally_before_fire_due_scheduled"),
    ("except のログ出力を外す (無音で飲む)", mutate_drop_logger,
     "test_scheduled_fire_error_is_not_silently_swallowed"),
    ("Trek 非依存の新入口を消す", mutate_drop_new_entrypoint,
     "test_scheduled_firing_entrypoint_is_trek_neutral"),
    ("旧入口 (転送) を消す", mutate_drop_old_entrypoint,
     "test_scheduled_firing_entrypoint_is_trek_neutral"),
    ("本体の名前を変える (ガードの置き去り)", mutate_rename_system_tick,
     "test_now_iso_bound_unconditionally_before_fire_due_scheduled"),
    ("旧入口が転送をやめる", mutate_old_entrypoint_stops_forwarding,
     WIRE_TEST + "::test_both_entrypoints_return_the_same_shape"),
    ("新入口が内部鍵の検査を飛ばす", mutate_new_entrypoint_skips_auth,
     WIRE_TEST + "::test_new_entrypoint_requires_the_internal_key"),
    ("tick 完了の記録をやめる", mutate_drop_tick_health_stamp,
     WIRE_TEST + "::test_tick_health_sees_a_tick_from_the_new_entrypoint"),
    ("応答から scheduled_fires を落とす", mutate_drop_scheduled_fires_from_response,
     WIRE_TEST + "::test_new_trek_neutral_entrypoint_runs_a_tick"),
    ("締切リマインドを登録簿から外す", mutate_drop_deadline_source,
     SOURCE_TEST + "::test_one_tick_fires_both_sources_and_reports_them_separately"),
    ("締切リマインドを外す (watchdog の期待値との突合)", mutate_drop_deadline_source,
     SOURCE_TEST + "::test_watchdog_required_sources_are_all_actually_driven"),
    ("source 一覧を literal 化 (tick の応答)", mutate_literal_in_tick_response,
     SOURCE_TEST + "::test_dropping_one_source_is_visible_in_the_report"),
    ("source 一覧を literal 化 (直近 tick の記録)", mutate_literal_in_last_tick_report,
     SOURCE_TEST + "::test_dropping_one_source_is_visible_in_the_report"),
    ("source 一覧を literal 化 (tick-health endpoint)", mutate_literal_in_tick_health,
     SOURCE_TEST + "::test_dropping_one_source_is_visible_in_the_report"),
    ("report entry の出所の刻印をやめる", mutate_drop_source_stamp,
     SOURCE_TEST + "::test_one_tick_fires_both_sources_and_reports_them_separately"),
    ("tick-health から source 一覧を隠す", mutate_tick_health_hides_sources,
     SOURCE_TEST + "::test_tick_health_exposes_the_driven_sources"),
    ("登録簿の外から締切リマインドを直呼びする", mutate_call_deadline_outside_registry,
     SOURCE_TEST + "::test_scheduled_sources_are_driven_only_through_the_registry"),
    ("判定器が内訳を見るのをやめる", mutate_verdict_ignores_the_breakdown,
     SOURCE_TEST + "::test_a_source_that_errors_every_attempt_is_not_reported_ok",
     WATCHDOG),
    ("鳴る条件から全失敗を外す", mutate_alert_ignores_failing,
     SOURCE_TEST + "::test_a_source_that_errors_every_attempt_is_not_reported_ok",
     WATCHDOG),
    ("全失敗の判定から「1 件も成功なし」を落とす (鳴きすぎ)",
     mutate_failing_predicate_ignores_fired,
     SOURCE_TEST + "::test_partial_failure_does_not_cry_wolf", WATCHDOG),
    ("monitor が内訳を渡すのをやめる", mutate_monitor_drops_the_breakdown,
     SOURCE_TEST + "::test_monitor_passes_the_breakdown_through_to_the_verdict",
     MONITOR),
]


def run_one(test_name: str) -> tuple:
    target = test_name if "::" in test_name and test_name.startswith("tests/") \
        else f"{AST_TEST}::{test_name}"
    return ih.run_and_classify(target, ROOT)


def main() -> int:
    originals = {path: path.read_text(encoding="utf-8")
                 for path in (APP, WATCHDOG, MONITOR)}
    if not ih.check_baseline(BASELINE, ROOT):
        return 1

    bad = 0
    for case in CASES:
        label, mutate, test_name = case[0], case[1], case[2]
        target_file = case[3] if len(case) > 3 else APP
        try:
            target_file.write_text(mutate(originals[target_file]), encoding="utf-8")
            ih.invalidate_bytecode_cache(target_file, ROOT)
            went_red, tail = run_one(test_name)
        except AssertionError as exc:
            ih.restore(originals, ROOT)
            print(f"  SKIP  {label}: 当てる場所が見つからない ({exc}) "
                  f"— SKIP は緑と同じ害なので、壊し方を実装に合わせて直すこと")
            bad += 1
            continue
        finally:
            ih.restore(originals, ROOT)
        mark = "  OK  " if went_red else " MISS "
        if not went_red:
            bad += 1
        print(f"{mark}{label}\n          → {test_name}: {tail}")

    print()
    if bad:
        print(f"NG: {bad} 件が「壊したのに赤くならない」か SKIP。"
              f"偽の安全なので直すこと。")
        return 1
    if not ih.check_not_polluted(BASELINE, ROOT):
        return 1
    print()
    print(f"OK: {len(CASES)} 件すべて、守る対象を壊すと赤くなった。")
    return 0


if __name__ == "__main__":
    sys.exit(ih.guarded_main(main, sys.argv, USAGE, ROOT))
