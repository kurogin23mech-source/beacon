from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "check-frontend-drift.py"


def _drift_run(*args) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(REPO), capture_output=True, text=True,
    )


def _drift_output() -> str:
    proc = _drift_run()
    return proc.stdout + proc.stderr


def test_shared_region_has_no_api_or_invoke_purity_violation():
    out = _drift_output()
    assert "shared/purity" not in out, (
        f"SHARED region leaked a platform fetch primitive (api()/invoke()):\n{out}"
    )


def test_copy_setup_prompt_is_not_flagged_as_orphan():
    out = _drift_output()
    assert "copy-setup-prompt" not in out, (
        f"copy-setup-prompt should be allowlisted (WEB_ONLY + event-listener):\n{out}"
    )


def test_strict_gate_is_clean_on_current_tree():
    proc = _drift_run("--strict")
    assert proc.returncode == 0, (
        "frontend-drift --strict is not clean; CI would block all merges:\n"
        f"{proc.stdout}{proc.stderr}"
    )


