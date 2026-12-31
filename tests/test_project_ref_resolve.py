from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

from lib.project_ref import resolve_project_ref, try_resolve_project_ref


PROJECTS_TWO_DISTINCT = [
    {"project_id": "life-plan-simulator-68c5df", "name": "life-plan-simulator"},
    {"project_id": "beacon-b95643", "name": "beacon"},
]

PROJECTS_AMBIGUOUS = [
    {"project_id": "demo-aaaaaa", "name": "demo a"},
    {"project_id": "demo-bbbbbb", "name": "demo b"},
]


class TestResolveProjectRef:
    def test_short_name_resolves_to_full_id(self):
        out = resolve_project_ref(
            "life-plan-simulator", db_or_lister=PROJECTS_TWO_DISTINCT,
        )
        assert out == "life-plan-simulator-68c5df"

    def test_exact_full_id_passthrough(self):
        out = resolve_project_ref(
            "life-plan-simulator-68c5df", db_or_lister=PROJECTS_TWO_DISTINCT,
        )
        assert out == "life-plan-simulator-68c5df"

    def test_ambiguous_short_name_raises(self):
        with pytest.raises(ValueError, match="ambiguous"):
            resolve_project_ref("demo", db_or_lister=PROJECTS_AMBIGUOUS)

    def test_unknown_ref_passthrough(self):
        out = resolve_project_ref(
            "totally-unknown", db_or_lister=PROJECTS_TWO_DISTINCT,
        )
        assert out == "totally-unknown"

    def test_empty_ref_returns_empty(self):
        assert resolve_project_ref("", db_or_lister=PROJECTS_TWO_DISTINCT) == ""

    def test_lister_can_be_callable(self):
        calls = {"n": 0}

        def _list():
            calls["n"] += 1
            return PROJECTS_TWO_DISTINCT

        out = resolve_project_ref("life-plan-simulator", db_or_lister=_list)
        assert out == "life-plan-simulator-68c5df"
        assert calls["n"] == 1

    def test_lister_raising_degrades_to_passthrough(self):
        def _boom():
            raise RuntimeError("db down")

        out = resolve_project_ref("life-plan-simulator", db_or_lister=_boom)
        assert out == "life-plan-simulator"

    def test_none_lister_passthrough(self):
        out = resolve_project_ref("life-plan-simulator", db_or_lister=None)
        assert out == "life-plan-simulator"


class TestTryResolveProjectRef:
    def test_unique_match_returns_full_id(self):
        out = try_resolve_project_ref(
            "life-plan-simulator", db_or_lister=PROJECTS_TWO_DISTINCT,
        )
        assert out == "life-plan-simulator-68c5df"

    def test_ambiguous_returns_input_unchanged(self):
        out = try_resolve_project_ref("demo", db_or_lister=PROJECTS_AMBIGUOUS)
        assert out == "demo"
