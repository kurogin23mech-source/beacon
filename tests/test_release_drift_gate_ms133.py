from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GUARD = ROOT / "scripts" / "ci-strict-drift-guards.sh"
RELEASE = ROOT / ".github" / "workflows" / "release.yml"
LINT = ROOT / ".github" / "workflows" / "lint-docs.yml"


def test_shared_guard_script_exists_and_executable():
    assert GUARD.is_file()
    mode = GUARD.stat().st_mode
    assert mode & stat.S_IXUSR, "ci-strict-drift-guards.sh must be executable"


def test_shared_guard_runs_the_cli_drift_check():
    body = GUARD.read_text(encoding="utf-8")
    assert "check-cli-help-drift.py" in body
    assert "--strict" in body


def test_release_workflow_runs_the_guard():
    assert "ci-strict-drift-guards.sh" in RELEASE.read_text(encoding="utf-8")


def test_lint_docs_workflow_runs_the_same_guard():
    assert "ci-strict-drift-guards.sh" in LINT.read_text(encoding="utf-8")


@pytest.mark.skipif(sys.platform == "win32", reason="bash script")
def test_guard_script_passes_on_current_tree():
    r = subprocess.run(["bash", str(GUARD)], capture_output=True, text=True,
                       cwd=str(ROOT))
    assert r.returncode == 0, r.stdout + r.stderr
