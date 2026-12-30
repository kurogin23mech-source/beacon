from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import core


def _ms_with_pr(pr_status: str, *, has_extra_task: bool = False) -> dict:
    entries = [
        {
            "id": "e-100",
            "type": "pr",
            "description": "PR #1",
            "status": pr_status,
            "meta": {"url": "https://github.com/x/y/pull/1",
                     "pr_number": 1,
                     "pr_status": pr_status},
        },
    ]
    if has_extra_task:
        entries.append({
            "id": "e-101",
            "type": "task",
            "description": "baseline task",
            "status": "done",
        })
    return {
        "name": "t",
        "summary": "",
        "milestones": [
            {"id": "ms-1", "title": "x",
             "status": "in_progress", "entries": entries},
        ],
    }


def test_count_treats_pr_approved_as_done():
    data = _ms_with_pr("approved")
    entries = data["milestones"][0]["entries"]
    total, done = core.count_task_status(entries)
    assert total == 1
    assert done == 1


def test_count_treats_pr_merged_as_done():
    data = _ms_with_pr("done")
    data["milestones"][0]["entries"][0]["meta"]["pr_status"] = "merged"
    entries = data["milestones"][0]["entries"]
    total, done = core.count_task_status(entries)
    assert total == 1
    assert done == 1


def test_count_treats_pr_closed_as_done():
    data_cancelled = _ms_with_pr("cancelled")
    total, done = core.count_task_status(
        data_cancelled["milestones"][0]["entries"]
    )
    assert total == 1
    assert done == 1

    data_closed = _ms_with_pr("closed")
    total, done = core.count_task_status(
        data_closed["milestones"][0]["entries"]
    )
    assert total == 1
    assert done == 1


@pytest.mark.parametrize("pr_status", ["in_review", "open"])
def test_count_treats_inflight_pr_as_undone(pr_status: str):
    data = _ms_with_pr(pr_status)
    entries = data["milestones"][0]["entries"]
    total, done = core.count_task_status(entries)
    assert total == 1
    assert done == 0


def test_plan_pr_sync_marks_merged_pr_for_merge():
    data = _ms_with_pr("approved")
    gh_prs = [{"number": 1, "state": "MERGED",
               "url": "https://github.com/x/y/pull/1"}]
    actions = core.plan_pr_sync(data, gh_prs)
    assert len(actions) == 1
    assert actions[0]["action"] == "merge"
    assert actions[0]["pr_number"] == 1
    assert actions[0]["entry_id"] == "e-100"


def test_plan_pr_sync_marks_closed_pr_for_close():
    data = _ms_with_pr("in_review")
    gh_prs = [{"number": 1, "state": "CLOSED",
               "url": "https://github.com/x/y/pull/1"}]
    actions = core.plan_pr_sync(data, gh_prs)
    assert len(actions) == 1
    assert actions[0]["action"] == "close"


def test_plan_pr_sync_skips_aligned_entries():
    data = _ms_with_pr("done")
    data["milestones"][0]["entries"][0]["meta"]["pr_status"] = "merged"
    gh_prs = [{"number": 1, "state": "MERGED",
               "url": "https://github.com/x/y/pull/1"}]
    actions = core.plan_pr_sync(data, gh_prs)
    assert len(actions) == 1
    assert actions[0]["action"] == "skip"


def test_plan_pr_sync_extracts_pr_number_from_url():
    data = _ms_with_pr("approved")
    data["milestones"][0]["entries"][0]["meta"]["pr_number"] = None
    gh_prs = [{"number": 1, "state": "MERGED",
               "url": "https://github.com/x/y/pull/1"}]
    actions = core.plan_pr_sync(data, gh_prs)
    assert len(actions) == 1
    assert actions[0]["action"] == "merge"


def test_apply_pr_sync_merges_marked_entries():
    data = _ms_with_pr("approved")
    gh_prs = [{"number": 1, "state": "MERGED",
               "url": "https://github.com/x/y/pull/1"}]
    actions = core.plan_pr_sync(data, gh_prs)
    summary = core.apply_pr_sync(data, actions)
    assert summary["merged"] == 1
    assert summary["closed"] == 0
    pr = data["milestones"][0]["entries"][0]
    assert pr["status"] == "done"
    assert pr["meta"]["pr_status"] == "merged"


def test_apply_pr_sync_closes_marked_entries():
    data = _ms_with_pr("in_review")
    gh_prs = [{"number": 1, "state": "CLOSED",
               "url": "https://github.com/x/y/pull/1"}]
    actions = core.plan_pr_sync(data, gh_prs)
    summary = core.apply_pr_sync(data, actions)
    assert summary["closed"] == 1
    pr = data["milestones"][0]["entries"][0]
    assert pr["status"] == "cancelled"
    assert pr["meta"]["pr_status"] == "closed"


def test_pr_sync_then_count_reflects_progress():
    data = _ms_with_pr("approved", has_extra_task=True)
    total, done = core.count_task_status(
        data["milestones"][0]["entries"]
    )
    assert (total, done) == (2, 2)

    gh_prs = [{"number": 1, "state": "MERGED",
               "url": "https://github.com/x/y/pull/1"}]
    actions = core.plan_pr_sync(data, gh_prs)
    core.apply_pr_sync(data, actions)
    total2, done2 = core.count_task_status(
        data["milestones"][0]["entries"]
    )
    assert (total2, done2) == (2, 2)
    pr = data["milestones"][0]["entries"][0]
    assert pr["status"] == "done"
