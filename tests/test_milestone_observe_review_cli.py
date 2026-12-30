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
        "name": "ObserveReviewCLI",
        "summary": "",
        "milestones": [{
            "id": "ms-1", "title": "p", "status": "in_progress",
            "target_date": "", "commits": [], "entries": [],
        }],
    }))
    return tmp_path


def _run(cwd, *args, env_extra=None):
    env = dict(os.environ)
    env.pop("BEACON_REVIEW", None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        ["bash", str(BEACON), *args],
        capture_output=True, text=True, cwd=str(cwd), env=env, timeout=30,
    )


def _status(project_dir):
    d = json.loads((project_dir / ".beacon" / "project.json").read_text())
    return d["milestones"][0]["status"]


def test_observe_review_flag_parsed_and_routes_at_cli(local_project):
    r = _run(local_project, "milestone", "observe", "ms-1",
             "--reason", "運用移行", "--review",
             env_extra={"BEACON_SESSION_KIND": "claude"})
    combined = r.stdout + r.stderr
    assert "is not a valid flag" not in combined, combined
    assert "e-4008" not in combined, combined
    assert "承認待ち" in r.stdout, combined
    assert _status(local_project) == "in_progress"


def test_observe_bare_ai_session_refused_at_cli(local_project):
    r = _run(local_project, "milestone", "observe", "ms-1", "--reason", "x",
             env_extra={"BEACON_SESSION_KIND": "claude"})
    combined = r.stdout + r.stderr
    assert "e-4008" in combined, combined
    assert _status(local_project) == "in_progress"


def test_observe_human_direct_applies_at_cli(local_project):
    r = _run(local_project, "milestone", "observe", "ms-1",
             "--reason", "運用移行",
             env_extra={"BEACON_SESSION_KIND": "human"})
    assert _status(local_project) == "observing", r.stdout + r.stderr
