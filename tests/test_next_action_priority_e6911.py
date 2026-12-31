import json
import os
import subprocess

import core
import next_action


def _task(tid, *, priority=None, status="todo", created_at="2026-01-01", **extra):
    entry = {"id": tid, "type": "task", "description": tid, "status": status,
             "created_at": created_at, "done_at": None, "meta": {}}
    if priority is not None:
        entry["meta"]["priority"] = priority
    entry.update(extra)
    return entry


class TestEntriesToJsonCarriesStoredFields:
    def test_priority_is_readable_top_level(self):
        out = core.entries_to_json([_task("e-1", priority="high")])[0]
        assert out["priority"] == "high"

    def test_meta_priority_is_kept_as_well(self):
        out = core.entries_to_json([_task("e-1", priority="high")])[0]
        assert out["meta"]["priority"] == "high"

    def test_top_level_priority_wins_over_meta(self):
        entry = _task("e-1", priority="low")
        entry["priority"] = "highest"
        out = core.entries_to_json([entry])[0]
        assert out["priority"] == "highest"

    def test_a_field_nobody_listed_still_flows_through(self):
        out = core.entries_to_json([_task("e-1", field_invented_by_this_test="x")])[0]
        assert out["field_invented_by_this_test"] == "x"

    def test_incident_fields_are_not_dropped(self):
        incident = {"id": "e-9", "type": "incident", "description": "d",
                    "status": "open", "created_at": "2026-01-01", "done_at": None,
                    "title": "T", "opened_at": "2026-01-01T00:00:00Z",
                    "resolution": "R", "resolved_at": "2026-01-02T00:00:00Z",
                    "linked_ms_task": "e-5"}
        out = core.entries_to_json([incident])[0]
        for field in ("title", "opened_at", "resolution", "resolved_at",
                      "linked_ms_task"):
            assert out[field] == incident[field], field

    def test_empty_optional_fields_stay_absent(self):
        out = core.entries_to_json([_task("e-1", motivation="", behavior="b")])[0]
        assert "motivation" not in out
        assert out["behavior"] == "b"

    def test_child_entries_are_recursed_not_copied_raw(self):
        parent = _task("e-1", priority="high")
        parent["entries"] = [_task("e-2", priority="low")]
        out = core.entries_to_json([parent])[0]
        assert out["entries"][0]["priority"] == "low"
        assert out["entries"][0]["id"] == "e-2"

    def test_core_fields_are_present_even_when_unstored(self):
        out = core.entries_to_json([{"id": "e-1"}])[0]
        for field in core.ENTRY_JSON_ALWAYS:
            assert field in out, field
        assert out["status"] == "todo"


class TestPriorityOrdering:
    def test_highest_wins_over_list_order(self):
        tasks = [_task("e-first"), _task("e-highest", priority="highest")]
        assert next_action.select_next_task(tasks)["id"] == "e-highest"

    def test_full_scale_orders_not_just_highest(self):
        tasks = [_task("e-lowest", priority="lowest"),
                 _task("e-medium", priority="medium"),
                 _task("e-highest", priority="highest"),
                 _task("e-low", priority="low"),
                 _task("e-high", priority="high")]
        assert [t["id"] for t in next_action.rank_open_tasks(tasks)] == [
            "e-highest", "e-high", "e-medium", "e-low", "e-lowest"]

    def test_in_progress_breaks_ties_within_a_priority(self):
        tasks = [_task("e-todo", priority="high"),
                 _task("e-doing", priority="high", status="in_progress")]
        assert next_action.select_next_task(tasks)["id"] == "e-doing"

    def test_priority_outranks_in_progress(self):
        tasks = [_task("e-doing-low", priority="low", status="in_progress"),
                 _task("e-todo-highest", priority="highest")]
        assert next_action.select_next_task(tasks)["id"] == "e-todo-highest"

    def test_untriaged_sorts_after_every_severity(self):
        tasks = [_task("e-untriaged", priority=core.UNTRIAGED_PRIORITY),
                 _task("e-lowest", priority="lowest")]
        assert next_action.select_next_task(tasks)["id"] == "e-lowest"

    def test_missing_priority_ranks_with_untriaged(self):
        a = next_action.priority_rank(None)
        b = next_action.priority_rank(core.UNTRIAGED_PRIORITY)
        assert a == b == len(core._PRIORITY_SCALE_ORDER)

    def test_deprecated_alias_is_normalized(self):
        assert (next_action.priority_rank("middle")
                == next_action.priority_rank("medium"))

    def test_terminal_tasks_are_never_candidates(self):
        tasks = [_task("e-done", priority="highest", status="done"),
                 _task("e-cancelled", priority="highest", status="cancelled"),
                 _task("e-open", priority="lowest")]
        assert [t["id"] for t in next_action.rank_open_tasks(tasks)] == ["e-open"]

    def test_non_task_entries_are_ignored(self):
        entries = [{"id": "e-c", "type": "commit", "status": "done"},
                   {"id": "e-p", "type": "pr", "status": "in_review"},
                   _task("e-t", priority="low")]
        assert [t["id"] for t in next_action.rank_open_tasks(entries)] == ["e-t"]

    def test_nested_tasks_are_found(self):
        parent = _task("e-parent", priority="low")
        parent["entries"] = [_task("e-child", priority="highest")]
        assert next_action.select_next_task([parent])["id"] == "e-child"

    def test_no_open_tasks_returns_none_not_a_stale_pick(self):
        assert next_action.select_next_task([]) is None
        assert next_action.select_next_task(
            [_task("e-done", status="done")]) is None

    def test_equal_keys_keep_stored_order(self):
        tasks = [_task("e-a", priority="high"), _task("e-b", priority="high")]
        assert [t["id"] for t in next_action.rank_open_tasks(tasks)] == ["e-a", "e-b"]

    def test_reads_priority_from_either_shape(self):
        stored = [_task("e-low", priority="low"), _task("e-high", priority="high")]
        as_json = core.entries_to_json(stored)
        assert ([t["id"] for t in next_action.rank_open_tasks(stored)]
                == [t["id"] for t in next_action.rank_open_tasks(as_json)]
                == ["e-high", "e-low"])


class TestReasonTravelsWithThePick:
    def test_reason_names_the_priority(self):
        chosen = _task("e-1", priority="high")
        assert "high" in next_action.explain_choice(chosen)

    def test_reason_says_untriaged_rather_than_claiming_a_severity(self):
        chosen = _task("e-1", priority=core.UNTRIAGED_PRIORITY)
        reason = next_action.explain_choice(chosen)
        assert "triage" in reason

    def test_reason_mentions_in_progress(self):
        chosen = _task("e-1", priority="high", status="in_progress")
        assert "着手" in next_action.explain_choice(chosen)


def _code_string_literals(module):
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(module))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                docstrings.add(id(body[0].value))
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in docstrings]


class TestRulesHaveOneAddress:
    def test_does_not_define_its_own_severity_order(self):
        literals = _code_string_literals(next_action)
        for severity in core._PRIORITY_SCALE_ORDER:
            assert severity not in literals, (
                "next_action.py のコードが severity 名 {0} をリテラルで持っている。"
                "順序は core._PRIORITY_SCALE_ORDER から読むこと".format(severity))

    def test_does_not_define_its_own_terminal_statuses(self):
        import work_model
        literals = _code_string_literals(next_action)
        for status in (work_model.DONE_STATUS, work_model.CANCELLED_STATUS):
            assert status not in literals, (
                "next_action.py のコードが終端 status 名 {0} をリテラルで持っている。"
                "判定は work_model.is_open に委ねること".format(status))

    def test_open_filter_follows_work_model(self):
        import work_model
        for status in (work_model.DONE_STATUS, work_model.CANCELLED_STATUS):
            assert next_action.rank_open_tasks(
                [_task("e-x", priority="highest", status=status)]) == []
        assert len(next_action.rank_open_tasks(
            [_task("e-x", priority="lowest", status="waiting")])) == 1


class TestHelpSurfaceCarriesTheVerb:
    def _beacon(self, *args):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return subprocess.run(
            [os.path.join(root, "bin", "beacon")] + list(args),
            capture_output=True, text=True, cwd=root, timeout=120)

    def test_verb_help_exits_zero_like_its_siblings(self):
        mine = self._beacon("task", "next", "--help")
        sibling = self._beacon("task", "list", "--help")
        assert sibling.returncode == 0, "前提が崩れている: 兄弟の --help が落ちた"
        assert mine.returncode == 0, (
            "beacon task next --help が exit {0} で落ちた\nstdout={1}\nstderr={2}"
            .format(mine.returncode, mine.stdout, mine.stderr))

    def test_verb_help_renders_real_usage_not_a_pointer(self):
        out = self._beacon("task", "next", "--help").stdout
        assert "Usage: beacon task next" in out, (
            "usage 本体でなく案内が返っている (= _help_registry() に行が無い)\n"
            + out)
        assert "run 'beacon" not in out, (
            "「--help を見よ」の案内に落ちている\n" + out)

    def test_verb_is_listed_in_the_noun_help(self):
        out = self._beacon("task", "--help").stdout
        assert "beacon task next" in out, (
            "beacon task --help に next が出ない (= AI からは存在しないコマンド)")

    def test_verb_is_in_the_machine_readable_help(self):
        res = self._beacon("help", "--json")
        assert res.returncode == 0, res.stderr
        commands = [e.get("command", "")
                    for e in json.loads(res.stdout)["commands"]]
        assert any(c.startswith("beacon task next") for c in commands), (
            "help --json に beacon task next が無い")
