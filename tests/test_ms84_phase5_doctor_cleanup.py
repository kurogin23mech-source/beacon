from __future__ import annotations

import io
import json
import os
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands


def test_doctor_check_project_staleness_is_now_noop():
    result = commands._doctor_check_project_staleness()
    assert result == []


def test_doctor_check_project_staleness_ignores_drift_condition(monkeypatch, tmp_path):
    bdir = tmp_path / ".beacon"
    bdir.mkdir()
    pf = bdir / "project.json"
    pf.write_text(
        json.dumps({"milestones": [{"id": "ms-1"}], "operations": []}),
        encoding="utf-8",
    )
    (bdir / "cloud.json").write_text(
        '{"project_id": "p1", "api_url": "https://example"}', encoding="utf-8"
    )
    import time
    old = time.time() - 3600
    os.utime(pf, (old, old))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BEACON_PROJECT_FILE", ".beacon/project.json")

    assert commands._doctor_check_project_staleness() == []


def test_cmd_doctor_does_not_emit_project_stale(monkeypatch, tmp_path):
    bdir = tmp_path / ".beacon"
    bdir.mkdir()
    pf = bdir / "project.json"
    pf.write_text(
        json.dumps({"name": "phase5", "milestones": [], "operations": []}),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BEACON_PROJECT_FILE", ".beacon/project.json")
    monkeypatch.setenv("BEACON_DOCTOR_SKIP_CLOUD_SYNC", "1")
    monkeypatch.setenv("BEACON_DOCTOR_SKIP_SKILL_DRIFT", "1")

    buf = io.StringIO()
    with redirect_stdout(buf):
        try:
            commands.cmd_doctor()
        except SystemExit:
            pass

    output = buf.getvalue()
    assert "project-stale" not in output.lower(), (
        "doctor still emits the retired project-stale tag.\n"
        f"output: {output!r}"
    )
