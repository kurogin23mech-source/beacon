from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
LIB = REPO / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

import tool_ledger as tl
import tool_turn as tt
import tool_usage_debt as tdebt

HOOK = REPO / "bin" / "beacon-tool-record-hook.py"
SHIM = REPO / "bin" / "beacon-save-hook.sh"
BEACON = REPO / "bin" / "beacon"


@pytest.fixture
def project(tmp_path):
    (tmp_path / ".beacon").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps({
        "name": "t", "profession": "dev", "summary": "",
        "milestones": [{"id": "ms-1", "title": "T", "status": "in_progress",
                        "progress": 0, "total_tasks": 0, "done_tasks": 0,
                        "entries": []}],
        "documents": [],
    }, ensure_ascii=False), encoding="utf-8")
    return tmp_path


def _declare(root: Path, *rows: dict) -> None:
    led = tl.empty_ledger()
    for row in rows:
        tl.upsert(led, row)
    tl.save_ledger(tl.ledger_path(root), led)


def _fire(root: Path, tool_name: str, tool_input=None, *,
          event="PostToolUse", session="sess-A") -> None:
    payload = {"hook_event_name": event, "session_id": session,
               "cwd": str(root), "tool_name": tool_name,
               "tool_input": tool_input or {}}
    proc = subprocess.run([sys.executable, str(HOOK)],
                          input=json.dumps(payload), capture_output=True,
                          text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr


def _entries(root: Path) -> list:
    data = json.loads((root / ".beacon" / "project.json").read_text(encoding="utf-8"))
    return data["milestones"][0]["entries"]


def _descriptions(root: Path) -> list:
    return [e.get("description", "") for e in _entries(root)]


def test_specified_sink_produces_a_record(project):
    _declare(project, tl.build_record(
        "mcp__gmail__send_email", purpose="メールを送る",
        effect=tl.EFFECT_OUTWARD, recorder=tl.RECORDER_EVIDENCE))
    _fire(project, "mcp__gmail__send_email", {"subject": "ご提案"})
    assert len(_entries(project)) == 1
    assert "ご提案" in _descriptions(project)[0]


def test_declined_sink_produces_no_record(project):
    _declare(project, tl.build_record(
        "Grep", purpose="下調べ", effect=tl.EFFECT_READ_ONLY,
        decline_reason="下調べは証跡ではない"))
    _fire(project, "Grep", {"pattern": "foo"})
    assert _entries(project) == []


def test_undecided_sink_produces_no_record_but_is_listed_as_debt(project):
    _declare(project, tl.build_record(
        "mcp__slack__channels_list", purpose="一覧を見る",
        effect=tl.EFFECT_READ_ONLY))
    _fire(project, "mcp__slack__channels_list", {})
    assert _entries(project) == []
    led = tl.load_ledger(tl.ledger_path(project))
    assert [r["name"] for r in tl.undecided_tools(led)] == \
        ["mcp__slack__channels_list"]


def test_unregistered_tool_produces_no_record_but_notes_the_use(project):
    _declare(project, tl.build_record("Read", purpose="読む",
                                      effect=tl.EFFECT_READ_ONLY))
    _fire(project, "mcp__nobody__declared_me", {})
    assert _entries(project) == []
    rows = tdebt.load_debt(tdebt.debt_path(str(project / ".beacon")))
    assert [r["name"] for r in rows] == ["mcp__nobody__declared_me"]
    assert rows[0]["count"] == 1


def test_repeated_unregistered_use_aggregates_rather_than_appending(project):
    _declare(project)
    for _ in range(3):
        _fire(project, "mcp__nobody__declared_me", {})
    rows = tdebt.load_debt(tdebt.debt_path(str(project / ".beacon")))
    assert len(rows) == 1 and rows[0]["count"] == 3


def test_an_undecided_tool_is_not_counted_as_unregistered(project):
    _declare(project, tl.build_record("mcp__a__thing", purpose="p",
                                      effect=tl.EFFECT_READ_ONLY))
    _fire(project, "mcp__a__thing", {})
    rows = tdebt.load_debt(tdebt.debt_path(str(project / ".beacon")))
    assert [r["reason"] for r in rows] == [tdebt.REASON_UNDECIDED]
    assert tdebt.debt_by_reason(rows, tdebt.REASON_UNREGISTERED) == []


def test_each_grain_records_every_call(project):
    _declare(project, tl.build_record(
        "mcp__gmail__send_email", purpose="送る", effect=tl.EFFECT_OUTWARD,
        recorder=tl.RECORDER_EVIDENCE, grain=tl.GRAIN_EACH))
    _fire(project, "", event="UserPromptSubmit")
    for subject in ("A", "B", "C"):
        _fire(project, "mcp__gmail__send_email", {"subject": subject})
    assert len(_entries(project)) == 3


def test_turn_grain_folds_a_turn_into_one_record(project):
    _declare(project, tl.build_record(
        "mcp__gmail__search_emails", purpose="確認する",
        effect=tl.EFFECT_READ_ONLY, recorder=tl.RECORDER_EVIDENCE,
        grain=tl.GRAIN_TURN))
    _fire(project, "", event="UserPromptSubmit")
    for query in ("A社", "B社", "C社"):
        _fire(project, "mcp__gmail__search_emails", {"query": query})
    assert len(_entries(project)) == 1
    _fire(project, "", event="UserPromptSubmit")
    for query in ("D社", "E社"):
        _fire(project, "mcp__gmail__search_emails", {"query": query})
    assert len(_entries(project)) == 2


def test_both_grains_hold_simultaneously_for_different_tools(project):
    _declare(
        project,
        tl.build_record("mcp__gmail__send_email", purpose="送る",
                        effect=tl.EFFECT_OUTWARD,
                        recorder=tl.RECORDER_EVIDENCE, grain=tl.GRAIN_EACH),
        tl.build_record("mcp__gmail__search_emails", purpose="確認する",
                        effect=tl.EFFECT_READ_ONLY,
                        recorder=tl.RECORDER_EVIDENCE, grain=tl.GRAIN_TURN))
    _fire(project, "", event="UserPromptSubmit")
    for _ in range(3):
        _fire(project, "mcp__gmail__search_emails", {"query": "x"})
        _fire(project, "mcp__gmail__send_email", {"subject": "y"})
    descriptions = _descriptions(project)
    folded = [d for d in descriptions if "search_emails" in d]
    each = [d for d in descriptions if "send_email" in d]
    assert len(folded) == 1, descriptions
    assert len(each) == 3, descriptions


def test_turn_grain_folds_per_session_not_globally(project):
    _declare(project, tl.build_record(
        "mcp__gmail__search_emails", purpose="確認する",
        effect=tl.EFFECT_READ_ONLY, recorder=tl.RECORDER_EVIDENCE,
        grain=tl.GRAIN_TURN))
    for session in ("sess-A", "sess-B"):
        _fire(project, "", event="UserPromptSubmit", session=session)
        _fire(project, "mcp__gmail__search_emails", {"query": "x"},
              session=session)
        _fire(project, "mcp__gmail__search_emails", {"query": "y"},
              session=session)
    assert len(_entries(project)) == 2


def test_turn_grain_degrades_to_each_when_no_turn_boundary_was_ever_seen(project):
    _declare(project, tl.build_record(
        "mcp__gmail__search_emails", purpose="確認する",
        effect=tl.EFFECT_READ_ONLY, recorder=tl.RECORDER_EVIDENCE,
        grain=tl.GRAIN_TURN))
    assert tt.current_epoch(tt.turn_path(str(project / ".beacon")),
                            "sess-A") is None
    for query in ("A", "B", "C"):
        _fire(project, "mcp__gmail__search_emails", {"query": query})
    assert len(_entries(project)) == 3


def _executable_code(path: Path) -> str:
    source = path.read_text(encoding="utf-8")
    if path.suffix == ".py":
        import ast
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.FunctionDef,
                                 ast.AsyncFunctionDef, ast.ClassDef)):
                body = getattr(node, "body", [])
                if (body and isinstance(body[0], ast.Expr)
                        and isinstance(body[0].value, ast.Constant)
                        and isinstance(body[0].value.value, str)):
                    node.body = body[1:] or [ast.Pass()]
        return ast.unparse(ast.fix_missing_locations(tree))
    return "\n".join(line for line in source.splitlines()
                      if not line.lstrip().startswith("#"))


def test_the_shell_hook_is_a_shim_with_no_tool_name_and_no_case_statement():
    code = _executable_code(SHIM)
    assert "case" not in code
    assert "mcp__" not in code
    assert "beacon-tool-record-hook.py" in code


def test_the_python_hook_names_no_tool_and_no_server():
    code = _executable_code(HOOK)
    assert "mcp__" not in code
    assert "google" not in code.lower()
    assert "drive" not in code.lower()


def test_the_code_extractor_actually_strips_prose_and_keeps_logic(tmp_path):
    sample = tmp_path / "s.py"
    sample.write_text('"""doc mentions mcp__gmail__send_email."""\n'
                      'x = 1  # comment mentions mcp__drive__thing\n',
                      encoding="utf-8")
    code = _executable_code(sample)
    assert "mcp__" not in code
    assert "x = 1" in code
    sample.write_text('"""doc."""\ny = "mcp__real__call"\n', encoding="utf-8")
    assert "mcp__real__call" in _executable_code(sample)


def test_adding_a_tool_to_the_record_set_needs_no_code_change(project):
    _declare(project)
    _fire(project, "mcp__brand__new_sender", {"title": "x"})
    assert _entries(project) == []
    _declare(project, tl.build_record(
        "mcp__brand__new_sender", purpose="送る", effect=tl.EFFECT_OUTWARD,
        recorder=tl.RECORDER_EVIDENCE))
    _fire(project, "mcp__brand__new_sender", {"title": "x"})
    assert len(_entries(project)) == 1


@pytest.mark.parametrize("body", [
    "", "   ", "not json", "[]", "null",
    '{"hook_event_name": "PostToolUse", "cwd": "%(cwd)s"}',
    '{"hook_event_name": "PostToolUse", "tool_name": "", "cwd": "%(cwd)s"}',
    '{"hook_event_name": "SomethingElse", "tool_name": "Bash", "cwd": "%(cwd)s"}',
    '{"hook_event_name": "PostToolUse", "tool_name": "x", '
    '"tool_input": "a string, not an object", "cwd": "%(cwd)s"}',
    '{"hook_event_name": "PostToolUse", "tool_name": "x", "cwd": "/nonexistent"}',
])
def test_hook_exits_cleanly_on_any_malformed_input(tmp_path, body):
    payload = body % {"cwd": str(tmp_path)} if "%(cwd)s" in body else body
    proc = subprocess.run([sys.executable, str(HOOK)], input=payload,
                          capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == ""


def test_corrupt_ledger_records_nothing_and_does_not_fail(project):
    Path(tl.ledger_path(project)).write_text("{not json", encoding="utf-8")
    _fire(project, "mcp__gmail__send_email", {"subject": "x"})
    assert _entries(project) == []


def test_hook_outside_a_beacon_project_is_a_clean_noop(tmp_path):
    proc = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"hook_event_name": "PostToolUse",
                          "session_id": "s", "cwd": str(tmp_path),
                          "tool_name": "mcp__x__y", "tool_input": {}}),
        capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0 and proc.stdout == ""


def test_using_an_undecided_tool_is_recorded_as_a_debt(project):
    _declare(project, tl.build_record("mcp__slack__channels_list",
                                      purpose="一覧を見る",
                                      effect=tl.EFFECT_READ_ONLY))
    _fire(project, "mcp__slack__channels_list", {})
    rows = tdebt.load_debt(tdebt.debt_path(str(project / ".beacon")))
    assert [(r["name"], r["reason"]) for r in rows] == \
        [("mcp__slack__channels_list", tdebt.REASON_UNDECIDED)]


def test_the_two_debt_reasons_stay_distinguishable(project):
    _declare(project, tl.build_record("mcp__a__declared_unjudged", purpose="p",
                                      effect=tl.EFFECT_READ_ONLY))
    _fire(project, "mcp__a__declared_unjudged", {})
    _fire(project, "mcp__b__never_declared", {})
    rows = tdebt.load_debt(tdebt.debt_path(str(project / ".beacon")))
    assert [r["name"] for r in tdebt.debt_by_reason(
        rows, tdebt.REASON_UNDECIDED)] == ["mcp__a__declared_unjudged"]
    assert [r["name"] for r in tdebt.debt_by_reason(
        rows, tdebt.REASON_UNREGISTERED)] == ["mcp__b__never_declared"]


def test_using_a_declined_tool_is_NOT_recorded_as_a_debt(project):
    _declare(project, tl.build_record("Grep", purpose="下調べ",
                                      effect=tl.EFFECT_READ_ONLY,
                                      decline_reason="下調べは証跡ではない"))
    for _ in range(3):
        _fire(project, "Grep", {"pattern": "x"})
    assert tdebt.load_debt(tdebt.debt_path(str(project / ".beacon"))) == []


def test_using_a_recorded_tool_is_NOT_a_debt(project):
    _declare(project, tl.build_record("mcp__gmail__send_email", purpose="送る",
                                      effect=tl.EFFECT_OUTWARD,
                                      recorder=tl.RECORDER_EVIDENCE))
    _fire(project, "mcp__gmail__send_email", {"subject": "x"})
    assert tdebt.load_debt(tdebt.debt_path(str(project / ".beacon"))) == []
    assert len(_entries(project)) == 1


def test_closing_the_open_question_stops_new_debt(project):
    _declare(project, tl.build_record("mcp__x__thing", purpose="p",
                                      effect=tl.EFFECT_READ_ONLY))
    _fire(project, "mcp__x__thing", {})
    debt_file = tdebt.debt_path(str(project / ".beacon"))
    assert tdebt.load_debt(debt_file)[0]["count"] == 1
    _declare(project, tl.build_record("mcp__x__thing", purpose="p",
                                      effect=tl.EFFECT_READ_ONLY,
                                      decline_reason="証跡ではない"))
    _fire(project, "mcp__x__thing", {})
    assert tdebt.load_debt(debt_file)[0]["count"] == 1
    assert _entries(project) == []


def test_a_rows_reason_follows_the_latest_state(project):
    _declare(project)
    _fire(project, "mcp__x__thing", {})
    debt_file = tdebt.debt_path(str(project / ".beacon"))
    assert tdebt.load_debt(debt_file)[0]["reason"] == tdebt.REASON_UNREGISTERED
    _declare(project, tl.build_record("mcp__x__thing", purpose="p",
                                      effect=tl.EFFECT_READ_ONLY))
    _fire(project, "mcp__x__thing", {})
    rows = tdebt.load_debt(debt_file)
    assert len(rows) == 1
    assert rows[0]["reason"] == tdebt.REASON_UNDECIDED
    assert rows[0]["count"] == 2


def test_an_older_debt_file_without_reasons_still_reads(tmp_path):
    path = str(tmp_path / "tool-unregistered.json")
    Path(path).write_text(json.dumps({"unregistered": [
        {"name": "mcp__old__row", "count": 2, "first_seen": "T1",
         "last_seen": "T2"}]}), encoding="utf-8")
    rows = tdebt.load_debt(path)
    assert [r["reason"] for r in rows] == [tdebt.REASON_UNREGISTERED]


def test_an_unknown_reason_is_refused_rather_than_stored(tmp_path):
    path = str(tmp_path / "d.json")
    assert tdebt.record_no_record_use(path, "t", reason="whatever") is None
    assert tdebt.load_debt(path) == []


def test_a_degraded_turn_grain_is_recorded_as_degraded(project):
    _declare(project, tl.build_record(
        "mcp__gmail__search_emails", purpose="確認する",
        effect=tl.EFFECT_READ_ONLY, recorder=tl.RECORDER_EVIDENCE,
        grain=tl.GRAIN_TURN))
    for _ in range(3):
        _fire(project, "mcp__gmail__search_emails", {"query": "x"})
    turn_file = tt.turn_path(str(project / ".beacon"))
    rows = tt.degraded_tools(turn_file)
    assert [r["name"] for r in rows] == ["mcp__gmail__search_emails"]
    assert rows[0]["count"] == 3
    assert len(_entries(project)) == 3


def test_a_working_turn_boundary_records_no_degradation(project):
    _declare(project, tl.build_record(
        "mcp__gmail__search_emails", purpose="確認する",
        effect=tl.EFFECT_READ_ONLY, recorder=tl.RECORDER_EVIDENCE,
        grain=tl.GRAIN_TURN))
    _fire(project, "", event="UserPromptSubmit")
    for _ in range(3):
        _fire(project, "mcp__gmail__search_emails", {"query": "x"})
    assert tt.degraded_tools(tt.turn_path(str(project / ".beacon"))) == []
    assert len(_entries(project)) == 1


def test_an_each_grain_tool_never_reports_degradation(project):
    _declare(project, tl.build_record(
        "mcp__gmail__send_email", purpose="送る", effect=tl.EFFECT_OUTWARD,
        recorder=tl.RECORDER_EVIDENCE, grain=tl.GRAIN_EACH))
    for _ in range(3):
        _fire(project, "mcp__gmail__send_email", {"subject": "x"})
    assert tt.degraded_tools(tt.turn_path(str(project / ".beacon"))) == []
    assert len(_entries(project)) == 3


def test_degradation_is_tracked_per_install_not_per_session(project):
    _declare(project, tl.build_record(
        "mcp__gmail__search_emails", purpose="確認する",
        effect=tl.EFFECT_READ_ONLY, recorder=tl.RECORDER_EVIDENCE,
        grain=tl.GRAIN_TURN))
    _fire(project, "mcp__gmail__search_emails", {"query": "x"},
          session="sess-A")
    _fire(project, "mcp__gmail__search_emails", {"query": "y"},
          session="sess-B")
    rows = tt.degraded_tools(tt.turn_path(str(project / ".beacon")))
    assert len(rows) == 1 and rows[0]["count"] == 2
