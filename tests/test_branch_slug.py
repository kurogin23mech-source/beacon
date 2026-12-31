from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import branch


def test_slugify_simple_english():
    assert branch.slugify_title("Add OAuth flow") == "add-oauth-flow"


def test_slugify_empty_falls_back_to_work():
    assert branch.slugify_title("") == "work"


def test_slugify_japanese_only_falls_back_to_work():
    assert branch.slugify_title("挙手と自動ブランチ") == "work"


def test_slugify_mixed_keeps_ascii_tokens():
    s = branch.slugify_title("MS への挙手 → 自動 branch + join")
    assert "branch" in s
    assert "join" in s
    assert "ms" in s
    for ch in s:
        assert ord(ch) < 128


def test_slugify_collapses_dashes_and_punct():
    assert branch.slugify_title("Hello---world!!!") == "hello-world"


def test_slugify_truncates_long_titles():
    title = "alpha " * 50
    out = branch.slugify_title(title)
    assert len(out) <= 40
    assert out.startswith("alpha")


def test_slugify_underscores_normalised_to_dash():
    assert branch.slugify_title("foo_bar baz") == "foo-bar-baz"


def test_branch_name_combines_id_and_slug():
    assert (
        branch.ms_branch_name("ms-51", "MS への挙手 → 自動 branch + join")
        == "ms-51-ms-branch-join"
    )


def test_branch_name_empty_title_uses_work():
    assert branch.ms_branch_name("ms-51", "") == "ms-51-work"


def test_branch_name_handles_missing_title_arg():
    assert branch.ms_branch_name("ms-7") == "ms-7-work"


def test_branch_name_defensive_against_garbled_id():
    assert branch.ms_branch_name("ms-ms-12", "foo bar") == "ms-12-foo-bar"


def test_branch_name_with_no_digits_in_id_falls_back_to_zero():
    assert branch.ms_branch_name("invalid", "feature x") == "ms-0-feature-x"
