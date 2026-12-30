from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

_LIB = os.path.join(os.path.dirname(__file__), "..", "lib")
sys.path.insert(0, _LIB)


@pytest.fixture
def in_tmp_cwd():
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    original_cwd = os.getcwd()
    os.chdir(root)
    try:
        yield root
    finally:
        os.chdir(original_cwd)
        tmp.cleanup()


def test_warns_when_marker_absent(in_tmp_cwd):
    from commands import _doctor_check_claude_md_principle_marker

    (in_tmp_cwd / "CLAUDE.md").write_text(
        "# Project\n\n## Beacon Project Management\n\nsome rules here without the marker\n",
        encoding="utf-8",
    )
    warnings = _doctor_check_claude_md_principle_marker()
    assert len(warnings) == 1
    w = warnings[0]
    assert "WARN [entry-writing-principle]" in w
    assert "<!-- BEACON_ENTRY_WRITING_PRINCIPLE -->" in w
    assert "beacon common-setup" in w


def test_silent_when_marker_present(in_tmp_cwd):
    from commands import _doctor_check_claude_md_principle_marker

    (in_tmp_cwd / "CLAUDE.md").write_text(
        "# Project\n\n"
        "<!-- BEACON_ENTRY_WRITING_PRINCIPLE -->\n"
        "principle section body\n"
        "<!-- /BEACON_ENTRY_WRITING_PRINCIPLE -->\n",
        encoding="utf-8",
    )
    warnings = _doctor_check_claude_md_principle_marker()
    assert warnings == []


def test_silent_when_claude_md_absent(in_tmp_cwd):
    from commands import _doctor_check_claude_md_principle_marker

    assert not (in_tmp_cwd / "CLAUDE.md").exists()
    warnings = _doctor_check_claude_md_principle_marker()
    assert warnings == []
