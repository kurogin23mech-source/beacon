from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import core


def _project():
    return {"name": "test", "milestones": []}


class TestMilestoneAuthor:
    def test_milestone_add_with_full_author_stamps_meta(self):
        data = _project()
        author = {
            "user_id": "u-alice",
            "email": "alice@example.com",
            "display_name": "Alice",
        }
        ms_id = core.milestone_add(data, "Plan v1", author=author, allow_untriaged=True)
        ms = data["milestones"][0]
        assert ms["id"] == ms_id
        assert ms["meta"]["author"] == author

    def test_milestone_add_without_author_omits_meta_author(self):
        data = _project()
        core.milestone_add(data, "Local-only MS", allow_untriaged=True)
        ms = data["milestones"][0]
        assert "author" not in ms.get("meta", {})

    def test_milestone_add_strips_empty_author_fields(self):
        data = _project()
        core.milestone_add(
            data, "Sparse author MS",
            author={"user_id": "u-bob", "email": "", "display_name": None},
            allow_untriaged=True,
        )
        ms = data["milestones"][0]
        assert ms["meta"]["author"] == {"user_id": "u-bob"}

    def test_milestone_add_ignores_non_dict_author(self):
        data = _project()
        core.milestone_add(data, "Robust", author="not-a-dict", allow_untriaged=True)
        ms = data["milestones"][0]
        assert "author" not in ms.get("meta", {})

    def test_milestone_add_drops_unknown_author_keys(self):
        data = _project()
        core.milestone_add(
            data, "Strict shape",
            author={
                "user_id": "u-c", "email": "c@x", "display_name": "C",
                "role": "owner", "secret": "no",
            },
            allow_untriaged=True,
        )
        ms = data["milestones"][0]
        assert set(ms["meta"]["author"].keys()) == {"user_id", "email", "display_name"}


class TestOperationAuthor:
    def test_operation_open_with_full_author_stamps_meta(self):
        data = _project()
        author = {
            "user_id": "u-alice",
            "email": "alice@example.com",
            "display_name": "Alice",
        }
        data, op = core.operation_open(
            data, "Weekly Health Check",
            schedule="weekly", log_source="health",
            author=author,
        )
        assert op["meta"]["author"] == author
        assert data["operations"][0]["meta"]["author"] == author

    def test_operation_open_without_author_omits_meta_author(self):
        data = _project()
        data, op = core.operation_open(data, "CLI-only Op")
        assert "author" not in op.get("meta", {})

    def test_operation_open_strips_empty_author_fields(self):
        data = _project()
        data, op = core.operation_open(
            data, "Sparse Op",
            author={"user_id": "", "email": "z@x", "display_name": ""},
        )
        assert op["meta"]["author"] == {"email": "z@x"}

    def test_operation_open_todo_status_still_stamps_author(self):
        data = _project()
        data, op = core.operation_open(
            data, "Outline Op", status="todo",
            author={"user_id": "u-x", "display_name": "X"},
        )
        assert op["meta"]["author"] == {"user_id": "u-x", "display_name": "X"}


class TestCleanAuthor:
    def test_clean_author_allowlists_three_keys(self):
        cleaned = core._clean_author({
            "user_id": "u-1",
            "email": "u@x",
            "display_name": "U",
            "role": "admin",
            "session_id": "sid-1",
        })
        assert cleaned == {"user_id": "u-1", "email": "u@x", "display_name": "U"}

    def test_clean_author_handles_none(self):
        assert core._clean_author(None) == {}

    def test_clean_author_trims_whitespace(self):
        cleaned = core._clean_author({"display_name": "  spaced  "})
        assert cleaned == {"display_name": "spaced"}
