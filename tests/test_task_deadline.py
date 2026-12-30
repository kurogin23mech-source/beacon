import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import core
import deadline


def _project_with_ms():
    return {
        "name": "test",
        "milestones": [{
            "id": "ms-1", "title": "MS", "status": "in_progress",
            "progress": 0, "target_date": "", "entries": [], "commits": [],
        }],
    }


def test_task_add_stores_deadline():
    data = _project_with_ms()
    eid = core.task_add(data, "ms-1", "会食フォロー", deadline="2026-08-07",
                        allow_untriaged=True)
    entry = core.find_entry(data, eid)[2]
    assert entry["deadline"] == "2026-08-07"


def test_task_add_without_deadline_omits_field():
    data = _project_with_ms()
    eid = core.task_add(data, "ms-1", "締切なし", allow_untriaged=True)
    entry = core.find_entry(data, eid)[2]
    assert "deadline" not in entry


def test_task_update_sets_and_changes_deadline():
    data = _project_with_ms()
    eid = core.task_add(data, "ms-1", "打診", allow_untriaged=True)
    core.task_update(data, eid, deadline="2026-08-20")
    assert core.find_entry(data, eid)[2]["deadline"] == "2026-08-20"
    core.task_update(data, eid, deadline="2026-08-05")
    assert core.find_entry(data, eid)[2]["deadline"] == "2026-08-05"


def test_task_update_empty_deadline_is_no_change():
    data = _project_with_ms()
    eid = core.task_add(data, "ms-1", "打診", deadline="2026-08-20",
                        allow_untriaged=True)
    core.task_update(data, eid, description="打診(改)")
    entry = core.find_entry(data, eid)[2]
    assert entry["deadline"] == "2026-08-20"
    assert entry["description"] == "打診(改)"


def test_entries_to_json_exposes_deadline():
    data = _project_with_ms()
    core.task_add(data, "ms-1", "会食", deadline="2026-08-07", allow_untriaged=True)
    ms = data["milestones"][0]
    js = core.entries_to_json(ms["entries"])
    assert js[0]["deadline"] == "2026-08-07"


def test_l2_engine_flags_overdue_task():
    data = _project_with_ms()
    core.task_add(data, "ms-1", "超過", deadline="2026-08-07", allow_untriaged=True)
    core.task_add(data, "ms-1", "未来", deadline="2026-08-20", allow_untriaged=True)
    tasks = core.entries_to_json(data["milestones"][0]["entries"])
    overdue = deadline.overdue_work_items(tasks, "2026-08-09")
    assert [it["description"] for it, _ in overdue] == ["超過"]
