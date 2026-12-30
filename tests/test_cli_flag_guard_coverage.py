from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "bin" / "beacon"
BASH = shutil.which("bash")


def _flag_loop_catchall_lines() -> list[tuple[int, str]]:
    lines = BIN.read_text(encoding="utf-8").split("\n")
    offenders: list[tuple[int, str]] = []
    for i, line in enumerate(lines):
        s = line.strip()
        if not re.match(r"^\*\)", s):
            continue
        assigns_positional = re.search(r'=("?\$1|"?\$\{1)', s)
        pure_drop = re.match(r"^\*\)\s*shift\s*;;", s)
        if not (assigns_positional or pure_drop):
            continue
        window = lines[max(0, i - 70):i]
        in_flag_loop = any(re.search(r'case\s+"\$1"\s+in', w) for w in window)
        if not in_flag_loop:
            continue
        guarded = any(
            re.search(r"-\?\*\)|_guard_flag|_guard_positional", w) for w in window
        )
        if not guarded:
            offenders.append((i + 1, s[:80]))
    return offenders


def test_every_positional_catchall_has_a_flag_guard():
    offenders = _flag_loop_catchall_lines()
    assert offenders == [], (
        "These bin/beacon positional catch-alls swallow unknown flags silently "
        "(ms-120 e-3896). Add `-?*) _guard_flag \"$1\" ;;` above each `*)`:\n"
        + "\n".join(f"  L{ln}: {txt}" for ln, txt in offenders)
    )


pytestmark_bash = pytest.mark.skipif(BASH is None, reason="bash not available")


@pytest.fixture
def proj(tmp_path):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(
        '{"name": "t", "milestones": [{"id": "ms-1", "title": "x", '
        '"status": "todo"}]}',
        encoding="utf-8",
    )
    return tmp_path


def _run(proj, *args):
    return subprocess.run(
        [BASH, str(BIN), *args], cwd=proj, capture_output=True, text=True
    )


@pytestmark_bash
def test_milestone_start_flag_reports_real_cause_not_not_found(proj):
    r = _run(proj, "milestone", "start", "--reason", "foo")
    assert r.returncode == 1
    assert "not a valid flag for 'beacon milestone start'" in r.stderr
    assert "not found" not in (r.stdout + r.stderr).lower()


@pytestmark_bash
def test_unknown_flag_rejected_on_id_command(proj):
    r = _run(proj, "task", "done", "e-1", "--bogus")
    assert r.returncode == 1
    assert "not a valid flag" in r.stderr


@pytestmark_bash
def test_valid_id_is_not_mistaken_for_a_flag(proj):
    r = _run(proj, "milestone", "start", "ms-1", "--no-branch", "--no-assignee")
    assert "not a valid flag" not in r.stderr
    assert r.returncode == 0


@pytestmark_bash
def test_unresolved_ms_reference_is_clean_error_not_traceback(proj):
    for args in (("task", "list", "-m", "ms-999"),
                 ("task", "add", "x", "-m", "ms-999")):
        r = _run(proj, *args)
        assert r.returncode == 1, args
        assert "Target not found" in r.stderr, args
        assert "Traceback" not in (r.stdout + r.stderr), args
