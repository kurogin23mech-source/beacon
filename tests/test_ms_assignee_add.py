from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import core


def _project(ms_status: str = "in_progress", assignee=""):
    ms = {
        "id": "ms-51",
        "title": "Test MS",
        "status": ms_status,
        "entries": [],
        "progress": 0,
    }
    if assignee:
        ms["assignee"] = assignee
    return {"name": "t", "milestones": [ms], "summary": ""}


def test_add_first_assignee_keeps_string_form():
    data = _project()
    ms, added = core.milestone_assignee_add(data, "ms-51", "alice")
    assert added is True
    assert ms["assignee"] == "alice"


def test_add_second_assignee_joins_with_comma():
    data = _project(assignee="alice")
    ms, added = core.milestone_assignee_add(data, "ms-51", "bob")
    assert added is True
    assert ms["assignee"] == "alice,bob"


def test_add_third_assignee_appends():
    data = _project(assignee="alice,bob")
    ms, added = core.milestone_assignee_add(data, "ms-51", "charlie")
    assert added is True
    assert ms["assignee"] == "alice,bob,charlie"


def test_duplicate_assignee_is_noop():
    data = _project(assignee="alice")
    ms, added = core.milestone_assignee_add(data, "ms-51", "alice")
    assert added is False
    assert ms["assignee"] == "alice"


def test_duplicate_assignee_in_multi_list_is_noop():
    data = _project(assignee="alice,bob")
    ms, added = core.milestone_assignee_add(data, "ms-51", "bob")
    assert added is False
    assert ms["assignee"] == "alice,bob"


def test_done_milestone_refuses_assignee():
    data = _project(ms_status="done")
    with pytest.raises(ValueError, match="done"):
        core.milestone_assignee_add(data, "ms-51", "alice")


def test_cancelled_milestone_refuses_assignee():
    data = _project(ms_status="cancelled")
    with pytest.raises(ValueError, match="cancelled"):
        core.milestone_assignee_add(data, "ms-51", "alice")


def test_observing_milestone_accepts_assignee():
    data = _project(ms_status="observing")
    ms, added = core.milestone_assignee_add(data, "ms-51", "alice")
    assert added is True
    assert ms["assignee"] == "alice"


def test_empty_actor_raises():
    data = _project()
    with pytest.raises(ValueError, match="actor"):
        core.milestone_assignee_add(data, "ms-51", "")


def test_whitespace_only_actor_raises():
    data = _project()
    with pytest.raises(ValueError, match="actor"):
        core.milestone_assignee_add(data, "ms-51", "   ")


def test_missing_milestone_raises():
    data = _project()
    with pytest.raises(ValueError, match="Milestone not found"):
        core.milestone_assignee_add(data, "ms-999", "alice")


def test_list_form_assignee_is_normalised():
    data = _project()
    data["milestones"][0]["assignee"] = ["alice", "bob"]
    ms, added = core.milestone_assignee_add(data, "ms-51", "charlie")
    assert added is True
    assert ms["assignee"] == "alice,bob,charlie"
