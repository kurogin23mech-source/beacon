from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "bin" / "beacon"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="bash not available")


@pytest.fixture
def proj(tmp_path):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(
        json.dumps(
            {
                "name": "t",
                "milestones": [
                    {"id": "ms-1", "title": "alpha", "status": "in_progress",
                     "progress": 10},
                    {"id": "ms-2", "title": "beta", "status": "todo"},
                ],
            }
        ),
        encoding="utf-8",
    )
    return tmp_path


def _status_ids(proj, selector_flag):
    r = subprocess.run(
        [BASH, str(BIN), "status", selector_flag, "ms-1", "--json"],
        cwd=proj, capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stderr
    return [m["id"] for m in json.loads(r.stdout).get("milestones", [])]


def test_status_dash_m_matches_dash_dash_ms(proj):
    assert _status_ids(proj, "--ms") == ["ms-1"]
    assert _status_ids(proj, "-m") == ["ms-1"]


def test_source_has_no_ms_selector_without_dash_m_alias():
    offenders = []
    for i, line in enumerate(BIN.read_text(encoding="utf-8").split("\n"), start=1):
        s = line.strip()
        if s.startswith("--ms)"):
            offenders.append((i, s[:60]))
    assert offenders == [], (
        "Bare `--ms)` arms missing the `-m` alias (ms-120 e-3895):\n"
        + "\n".join(f"  L{ln}: {t}" for ln, t in offenders)
    )
