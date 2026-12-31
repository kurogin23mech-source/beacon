from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

BEACON = Path(__file__).resolve().parent.parent / "bin" / "beacon"


@pytest.fixture
def local_project(tmp_path):
    beacon = tmp_path / ".beacon"
    beacon.mkdir()
    (beacon / "project.json").write_text(json.dumps({
        "name": "ClaimViewLocalMode",
        "summary": "",
        "milestones": [{
            "id": "ms-1", "title": "p", "status": "in_progress",
            "target_date": "", "commits": [], "entries": [],
            "assignee": "alice",
        }],
    }))
    return tmp_path


def _run(cwd, *args):
    env = dict(os.environ)
    env.pop("BEACON_API_URL", None)
    return subprocess.run(
        ["bash", str(BEACON), *args],
        capture_output=True, text=True, cwd=str(cwd), env=env, timeout=30,
    )


def test_claim_view_all_targets_degrades_in_local_mode(local_project):
    r = _run(local_project, "claim", "view", "--json")
    combined = r.stdout + r.stderr
    assert r.returncode == 0, combined
    assert "No cloud.json" not in r.stdout, combined
    data = json.loads(r.stdout)
    assert isinstance(data, (dict, list)), combined


def test_claim_view_single_target_degrades_in_local_mode(local_project):
    r = _run(local_project, "claim", "view", "--target", "ms:ms-1", "--json")
    combined = r.stdout + r.stderr
    assert r.returncode == 0, combined
    data = json.loads(r.stdout)
    assert "alice" in json.dumps(data, ensure_ascii=False), combined
