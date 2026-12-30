import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands


CASES = [
    "---\nformat: table\n---\n# T\n\nbody\n",
    "---\nscope: memo\n---\nbody-no-blank",
    "---\na: 1\n---\n\n\n# T\n",
    "no frontmatter at all\n",
    "",
    "---\nunterminated frontmatter\n# still body",
]


def test_roundtrip_is_lossless():
    for content in CASES:
        raw, body = commands._split_frontmatter_raw(content)
        assert raw + body == content, f"lossy split for {content!r}"


def test_no_frontmatter_returns_empty_raw():
    raw, body = commands._split_frontmatter_raw("plain body")
    assert raw == "" and body == "plain body"


def test_frontmatter_kept_on_raw_side():
    raw, body = commands._split_frontmatter_raw("---\nformat: table\n---\n# T\n\nx\n")
    assert raw.startswith("---") and raw.rstrip().endswith("---")
    assert body == "# T\n\nx\n"


def test_blank_lines_after_fence_stay_with_frontmatter():
    raw, body = commands._split_frontmatter_raw("---\na: 1\n---\n\n\n# T\n")
    assert raw.endswith("\n\n\n")
    assert body == "# T\n"


def test_unterminated_frontmatter_is_all_body():
    raw, body = commands._split_frontmatter_raw("---\nno close\nbody")
    assert raw == "" and body == "---\nno close\nbody"
