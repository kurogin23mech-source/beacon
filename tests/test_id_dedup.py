import sys
import os
import copy
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import core
import occupation


def _project(milestones):
    return {"name": "test", "milestones": milestones}


def _ms(ms_id, status="todo", title=None, entries=None):
    return {
        "id": ms_id,
        "title": title or f"Milestone {ms_id}",
        "status": status,
        "target_date": "",
        "commits": [],
        "entries": entries or [],
    }


class TestOriginalBugRepro:
    def test_len_based_allocator_collides_after_physical_removal(self):
        existing = [_ms("ms-1"), _ms("ms-3")]
        old_allocator_id = f"ms-{len(existing) + 1}"
        assert old_allocator_id == "ms-3"
        assert old_allocator_id in {m["id"] for m in existing}, (
            "Old allocator would silently re-issue an existing ID — "
            "this is the bug we are fixing."
        )

    def test_max_id_allocator_never_collides_after_physical_removal(self):
        existing = [_ms("ms-1"), _ms("ms-3")]
        data = _project(existing)
        next_id = occupation.next_target_id(data, "milestone")
        assert next_id == "ms-4"
        assert next_id not in {m["id"] for m in existing}

    def test_max_id_allocator_counts_cancelled_and_done(self):
        existing = [
            _ms("ms-1", status="cancelled"),
            _ms("ms-2", status="done"),
            _ms("ms-3", status="in_progress"),
        ]
        assert occupation.next_target_id(_project(existing), "milestone") == "ms-4"


class TestMilestoneAddCollisionGuard:
    def test_add_assigns_max_plus_one(self):
        data = _project([_ms("ms-1"), _ms("ms-5")])
        new_id = core.milestone_add(data, "New", allow_untriaged=True)
        assert new_id == "ms-6"
        ids = [m["id"] for m in data["milestones"]]
        assert ids[-1] == "ms-6"
        assert "ms-6" in ids

    def test_add_into_empty_project(self):
        data = _project([])
        assert core.milestone_add(data, "First", allow_untriaged=True) == "ms-1"

    def test_add_does_not_collide_with_cancelled(self):
        data = _project([_ms("ms-1"), _ms("ms-2", status="cancelled")])
        new_id = core.milestone_add(data, "Third", allow_untriaged=True)
        assert new_id == "ms-3"
        assert sum(1 for m in data["milestones"] if m["id"] == "ms-3") == 1


class TestFindTargetMilestoneDuplicate:
    def _data_with_duplicate(self):
        return _project([
            _ms("ms-13", status="in_progress", title="A"),
            _ms("ms-13", status="in_progress", title="B"),
        ])

    def test_duplicate_raises_without_index(self):
        with pytest.raises(ValueError, match="Ambiguous milestone 'ms-13'"):
            core.find_target_milestone(self._data_with_duplicate(), "ms-13")

    def test_duplicate_resolved_by_index(self):
        data = self._data_with_duplicate()
        first = core.find_target_milestone(data, "ms-13", index=1)
        second = core.find_target_milestone(data, "ms-13", index=2)
        assert first["title"] == "A"
        assert second["title"] == "B"

    def test_index_out_of_range_raises(self):
        with pytest.raises(ValueError, match="out of range"):
            core.find_target_milestone(self._data_with_duplicate(), "ms-13", index=5)

    def test_single_record_index_one_ok(self):
        data = _project([_ms("ms-1", status="in_progress")])
        ms = core.find_target_milestone(data, "ms-1", index=1)
        assert ms["id"] == "ms-1"

    def test_single_record_index_two_raises(self):
        data = _project([_ms("ms-1", status="in_progress")])
        with pytest.raises(ValueError, match="only 1 record"):
            core.find_target_milestone(data, "ms-1", index=2)

    def test_find_milestones_returns_all_matches(self):
        data = self._data_with_duplicate()
        matches = core.find_milestones(data, "ms-13")
        assert len(matches) == 2
        assert [m["title"] for m in matches] == ["A", "B"]


class TestValidateProjectDuplicates:
    def test_duplicate_ms_id_raises(self):
        data = _project([_ms("ms-1"), _ms("ms-1")])
        with pytest.raises(ValueError, match="Duplicate IDs"):
            core.validate_project(data)

    def test_duplicate_entry_id_across_milestones_raises(self):
        data = _project([
            _ms("ms-1", entries=[{
                "id": "e-1", "type": "task",
                "description": "x", "status": "todo",
            }]),
            _ms("ms-2", entries=[{
                "id": "e-1", "type": "task",
                "description": "y", "status": "todo",
            }]),
        ])
        with pytest.raises(ValueError, match="entry 'e-1'"):
            core.validate_project(data)

    def test_duplicate_op_id_raises(self):
        data = _project([])
        data["operations"] = [
            {"id": "op-1", "status": "open", "entries": []},
            {"id": "op-1", "status": "open", "entries": []},
        ]
        with pytest.raises(ValueError, match="operation 'op-1'"):
            core.validate_project(data)

    def test_no_duplicates_is_silent(self):
        data = _project([_ms("ms-1"), _ms("ms-2")])
        core.validate_project(data)

    def test_error_message_lists_all_duplicates(self):
        data = _project([_ms("ms-1"), _ms("ms-1"), _ms("ms-2"), _ms("ms-2")])
        with pytest.raises(ValueError) as ei:
            core.validate_project(data)
        msg = str(ei.value)
        assert "ms-1" in msg
        assert "ms-2" in msg


class TestFindDuplicateIds:
    def test_empty_when_clean(self):
        data = _project([_ms("ms-1"), _ms("ms-2")])
        rep = core.find_duplicate_ids(data)
        assert rep == {"milestones": {}, "entries": {}, "operations": {}}

    def test_reports_milestone_duplicates_with_counts(self):
        data = _project([_ms("ms-1"), _ms("ms-1"), _ms("ms-1"), _ms("ms-2")])
        rep = core.find_duplicate_ids(data)
        assert rep["milestones"] == {"ms-1": 3}

    def test_reports_entry_and_op_duplicates(self):
        data = _project([
            _ms("ms-1", entries=[
                {"id": "e-1", "type": "task", "description": "x", "status": "todo"},
                {"id": "e-1", "type": "task", "description": "y", "status": "todo"},
            ]),
        ])
        data["operations"] = [
            {"id": "op-1", "status": "open", "entries": []},
            {"id": "op-1", "status": "open", "entries": []},
        ]
        rep = core.find_duplicate_ids(data)
        assert rep["entries"] == {"e-1": 2}
        assert rep["operations"] == {"op-1": 2}


class TestMilestonePurge:
    def test_purge_single_record(self):
        data = _project([_ms("ms-1"), _ms("ms-2")])
        purged = core.milestone_purge(data, "ms-2", reason="scope out")
        assert purged["id"] == "ms-2"
        assert [m["id"] for m in data["milestones"]] == ["ms-1"]

    def test_purge_without_reason_raises(self):
        data = _project([_ms("ms-1")])
        with pytest.raises(ValueError, match="requires a reason"):
            core.milestone_purge(data, "ms-1", reason="")

    def test_purge_not_found_raises(self):
        data = _project([_ms("ms-1")])
        with pytest.raises(ValueError, match="not found"):
            core.milestone_purge(data, "ms-99", reason="r")

    def test_purge_duplicate_requires_index(self):
        data = _project([
            _ms("ms-13", title="A"),
            _ms("ms-13", title="B"),
        ])
        with pytest.raises(ValueError, match="--index"):
            core.milestone_purge(data, "ms-13", reason="dup")

    def test_purge_duplicate_with_index_removes_correct_record(self):
        data = _project([
            _ms("ms-13", title="A"),
            _ms("ms-13", title="B"),
        ])
        purged = core.milestone_purge(data, "ms-13", reason="dup", index=2)
        assert purged["title"] == "B"
        remaining = [m for m in data["milestones"] if m["id"] == "ms-13"]
        assert len(remaining) == 1
        assert remaining[0]["title"] == "A"

    def test_purge_writes_audit_meta(self):
        data = _project([_ms("ms-1")])
        purged = core.milestone_purge(data, "ms-1", reason="bad data")
        meta = purged.get("meta", {})
        assert meta.get("purge_reason") == "bad data"
        assert "purged_at" in meta
        assert "purged_by" in meta

    def test_purge_index_out_of_range(self):
        data = _project([
            _ms("ms-13", title="A"),
            _ms("ms-13", title="B"),
        ])
        with pytest.raises(ValueError, match="out of range"):
            core.milestone_purge(data, "ms-13", reason="dup", index=5)

    def test_purge_then_allocate_may_return_purged_id(self):
        data = _project([_ms("ms-1"), _ms("ms-2"), _ms("ms-3")])
        core.milestone_purge(data, "ms-3", reason="dup recovery")
        next_id = occupation.next_target_id(data, "milestone")
        assert next_id == "ms-3"


class TestRecoveryFlow:
    def test_corrupted_load_blocks_then_purge_unblocks(self):
        data = _project([
            _ms("ms-13", status="in_progress", title="Aポ獲得"),
            _ms("ms-13", status="in_progress", title="PE警告レビューUI"),
        ])
        with pytest.raises(ValueError, match="Duplicate IDs"):
            core.validate_project(copy.deepcopy(data))
        rep = core.find_duplicate_ids(data)
        assert rep["milestones"]["ms-13"] == 2
        core.milestone_purge(data, "ms-13", reason="dup recovery", index=2)
        core.validate_project(data)
