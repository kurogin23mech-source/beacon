import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core
import commands
import cmd_trigger
from beacon_cli import dispatch


def make_project(**kwargs):
    base = {"name": "test", "milestones": []}
    base.update(kwargs)
    return base


def make_active_ms(ms_id="ms-1"):
    return {
        "id": ms_id, "title": "MS", "status": "in_progress",
        "progress": 0, "target_date": "", "entries": [], "commits": [],
    }


class TestMilestoneAddPriorityForcing:
    def test_empty_priority_human_path_rejected(self):
        data = make_project()
        with pytest.raises(ValueError, match="Priority is required"):
            core.milestone_add(data, "M")
        assert data["milestones"] == []

    def test_empty_priority_machine_path_stores_untriaged(self):
        data = make_project()
        core.milestone_add(data, "M", allow_untriaged=True)
        assert data["milestones"][0]["priority"] == core.UNTRIAGED_PRIORITY

    def test_valid_priority_stored_normalized(self):
        data = make_project()
        core.milestone_add(data, "M", priority="high")
        assert data["milestones"][0]["priority"] == "high"

    def test_deprecated_alias_normalizes(self):
        data = make_project()
        core.milestone_add(data, "M", priority="middle")
        assert data["milestones"][0]["priority"] == "medium"

    def test_invalid_priority_still_rejected(self):
        data = make_project()
        with pytest.raises(ValueError, match="Invalid priority"):
            core.milestone_add(data, "M", priority="bogus")

    def test_human_cannot_type_untriaged_literal(self):
        data = make_project()
        with pytest.raises(ValueError, match="sentinel, not a severity"):
            core.milestone_add(data, "M", priority="untriaged")

    def test_machine_may_pass_untriaged_literal(self):
        data = make_project()
        core.milestone_add(data, "M", priority="untriaged", allow_untriaged=True)
        assert data["milestones"][0]["priority"] == core.UNTRIAGED_PRIORITY

    def test_untriaged_and_explicit_priority_are_mutually_exclusive(self):
        data = make_project()
        with pytest.raises(ValueError, match="mutually exclusive"):
            core.milestone_add(data, "M", priority="high", allow_untriaged=True)
        assert data["milestones"] == []

    def test_required_message_lists_severities_in_scale_order(self):
        try:
            core.milestone_add(make_project(), "M")
        except ValueError as e:
            msg = str(e)
        assert "highest, high, medium, low, lowest" in msg


class TestTaskAddPriorityForcing:
    def test_empty_priority_human_task_rejected(self):
        data = make_project(milestones=[make_active_ms()])
        with pytest.raises(ValueError, match="Priority is required"):
            core.task_add(data, "ms-1", "T")
        assert data["milestones"][0]["entries"] == []

    def test_empty_priority_machine_task_stores_untriaged(self):
        data = make_project(milestones=[make_active_ms()])
        core.task_add(data, "ms-1", "T", allow_untriaged=True)
        meta = data["milestones"][0]["entries"][0]["meta"]
        assert meta["priority"] == core.UNTRIAGED_PRIORITY

    def test_valid_priority_task(self):
        data = make_project(milestones=[make_active_ms()])
        core.task_add(data, "ms-1", "T", priority="low")
        assert data["milestones"][0]["entries"][0]["meta"]["priority"] == "low"

    def test_non_task_entry_does_not_require_priority(self):
        data = make_project(milestones=[make_active_ms()])
        core.task_add(data, "ms-1", "c", entry_type="commit")
        meta = data["milestones"][0]["entries"][0]["meta"]
        assert "priority" not in meta

    def test_non_task_entry_invalid_priority_still_validated(self):
        data = make_project(milestones=[make_active_ms()])
        with pytest.raises(ValueError, match="Invalid priority"):
            core.task_add(data, "ms-1", "n", entry_type="note", priority="bogus")


class TestUntriagedSentinelSemantics:
    def test_untriaged_not_in_valid_priorities(self):
        assert core.UNTRIAGED_PRIORITY not in core.VALID_PRIORITIES
        assert core.UNTRIAGED_PRIORITY not in core._ACCEPTED_PRIORITIES

    def test_normalize_leaves_untriaged_unchanged(self):
        assert core.normalize_priority(core.UNTRIAGED_PRIORITY) == "untriaged"

    def test_required_message_lists_five_severities(self):
        msg = core._PRIORITY_REQUIRED_MSG
        for sev in ("highest", "high", "medium", "low", "lowest"):
            assert sev in msg
        assert "untriaged" not in msg


class TestIssueImportUntriaged:
    def test_imported_issue_is_untriaged(self):
        data = make_project(milestones=[make_active_ms()])
        eid = core.issue_import(
            data, ms_id="ms-1", number=42, url="http://x",
            title="Fix thing", body="body",
        )
        entry = data["milestones"][0]["entries"][0]
        assert entry["id"] == eid
        assert entry["meta"]["priority"] == core.UNTRIAGED_PRIORITY

    def test_import_stamp_matches_machine_path_resolver(self):
        data = make_project(milestones=[make_active_ms()])
        core.issue_import(
            data, ms_id="ms-1", number=7, url="http://y", title="T", body="",
        )
        stamped = data["milestones"][0]["entries"][0]["meta"]["priority"]
        assert stamped == core._resolve_priority_for_write(
            "", allow_untriaged=True)


class TestUntriagedBacklogCount:
    def test_counts_only_active_sentinel_entries(self):
        data = make_project(milestones=[
            {"id": "ms-1", "status": "in_progress",
             "priority": core.UNTRIAGED_PRIORITY, "entries": [
                {"id": "e-1", "type": "task", "status": "todo",
                 "meta": {"priority": core.UNTRIAGED_PRIORITY}},
                {"id": "e-2", "type": "task", "status": "done",
                 "meta": {"priority": core.UNTRIAGED_PRIORITY}},
                {"id": "e-3", "type": "task", "status": "todo",
                 "meta": {"priority": "high"}},
                {"id": "e-4", "type": "commit", "status": "todo", "meta": {}},
                {"id": "e-5", "type": "task", "status": "todo", "meta": {}},
             ]},
            {"id": "ms-2", "status": "done",
             "priority": core.UNTRIAGED_PRIORITY, "entries": []},
            {"id": "ms-3", "status": "todo", "entries": []},
        ])
        ms_count, task_count = commands._count_untriaged_active(data)
        assert ms_count == 1
        assert task_count == 1

    def test_no_backfill_legacy_entries_never_counted(self):
        data = make_project(milestones=[
            {"id": "ms-1", "status": "todo", "entries": [
                {"id": "e-1", "type": "task", "status": "todo", "meta": {}},
                {"id": "e-2", "type": "task", "status": "in_progress",
                 "meta": {}},
            ]},
            {"id": "ms-2", "status": "in_progress", "entries": []},
        ])
        assert commands._count_untriaged_active(data) == (0, 0)


class TestUntriagedBacklogTriggerFile:
    def test_fires_and_clears(self, tmp_path, monkeypatch):
        triggers_dir = tmp_path / "triggers"
        triggers_dir.mkdir()
        monkeypatch.setattr(commands, "_get_triggers_dir",
                            lambda: str(triggers_dir))
        monkeypatch.setattr(cmd_trigger, "_get_triggers_dir",
                            commands._get_triggers_dir)

        class _Store:
            def __init__(self, data):
                self._data = data

            def load_project(self):
                return self._data

        data_with = make_project(milestones=[
            {"id": "ms-1", "status": "in_progress", "entries": [
                {"id": "e-1", "type": "task", "status": "todo",
                 "meta": {"priority": core.UNTRIAGED_PRIORITY}},
            ]},
        ])
        monkeypatch.setattr(commands, "get_store", lambda: _Store(data_with))
        monkeypatch.setattr(cmd_trigger, "get_store", commands.get_store)
        commands._auto_fire_untriaged_backlog_trigger()
        trigger_file = triggers_dir / "untriaged-backlog.json"
        assert trigger_file.exists()
        import json
        payload = json.loads(trigger_file.read_text(encoding="utf-8"))
        assert payload["kind"] == "untriaged-backlog"
        assert payload["total"] == 1
        assert payload["task_count"] == 1
        assert "未 triage" in payload["message"] or "未triage" in payload["message"]

        data_clear = make_project(milestones=[
            {"id": "ms-1", "status": "in_progress", "entries": [
                {"id": "e-1", "type": "task", "status": "todo",
                 "meta": {"priority": "high"}},
            ]},
        ])
        monkeypatch.setattr(commands, "get_store", lambda: _Store(data_clear))
        monkeypatch.setattr(cmd_trigger, "get_store", commands.get_store)
        commands._auto_fire_untriaged_backlog_trigger()
        assert not trigger_file.exists()


def test_dispatch_priority_choices_reject_invalid():
    p = dispatch.build_parser()
    for argv in (
        ["milestone", "add", "x", "--priority", "bogus"],
        ["task", "add", "x", "--priority", "urgent"],
        ["milestone", "update", "ms-1", "--priority", "P1"],
        ["task", "update", "e-1", "--priority", "hi"],
    ):
        with pytest.raises(SystemExit) as ei:
            p.parse_args(argv)
        assert ei.value.code == 2


def test_dispatch_priority_choices_accept_valid_and_omit():
    p = dispatch.build_parser()
    for lvl in ("highest", "high", "medium", "low", "lowest"):
        ns = p.parse_args(["milestone", "add", "x", "--priority", lvl])
        assert ns.priority == lvl
    assert not p.parse_args(["task", "add", "x"]).priority
    assert not p.parse_args(["milestone", "add", "x"]).priority
    ns = p.parse_args(["task", "add", "x", "--untriaged"])
    assert ns.allow_untriaged is True


def test_dispatch_priority_choices_single_source():
    assert dispatch._PRIORITY_CHOICES == (
        "highest", "high", "medium", "low", "lowest")
    assert set(dispatch._PRIORITY_CHOICES) == core.VALID_PRIORITIES
