from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands
import commands_shared


@pytest.fixture
def beacon_dir(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        bdir = Path(tmp) / ".beacon"
        bdir.mkdir()
        project_file = bdir / "project.json"
        monkeypatch.setenv("BEACON_PROJECT_FILE", str(project_file))
        monkeypatch.delenv("BEACON_CLOUD", raising=False)
        monkeypatch.chdir(tmp)
        yield bdir


def _stub_load_project(monkeypatch, data: dict) -> None:
    monkeypatch.setattr(commands_shared, "load_project", lambda: data)


def test_current_project_id_local_mode_reads_id_from_project_json(
    beacon_dir, monkeypatch
):
    _stub_load_project(
        monkeypatch,
        {"name": "test-local", "id": "proj-local-abc", "milestones": []},
    )
    assert not (beacon_dir / "cloud.json").exists()
    assert commands_shared._current_project_id() == "proj-local-abc"


def test_current_project_id_cloud_mode_reads_cloud_json_fallback(
    beacon_dir, monkeypatch
):
    _stub_load_project(
        monkeypatch,
        {"name": "test-cloud", "milestones": []},
    )
    (beacon_dir / "cloud.json").write_text(
        json.dumps({
            "project_id": "proj-cloud-xyz",
            "api_url": "https://example.invalid",
        }),
        encoding="utf-8",
    )
    assert commands_shared._current_project_id() == "proj-cloud-xyz"


def test_current_project_id_returns_empty_when_no_source_resolves(
    beacon_dir, monkeypatch
):
    _stub_load_project(
        monkeypatch,
        {"name": "test-empty", "milestones": []},
    )
    assert not (beacon_dir / "cloud.json").exists()
    assert commands_shared._current_project_id() == ""


def test_current_project_id_swallows_load_project_exception(
    beacon_dir, monkeypatch
):
    def _raise():
        raise RuntimeError("simulated load_project failure")
    monkeypatch.setattr(commands_shared, "load_project", _raise)
    (beacon_dir / "cloud.json").write_text(
        json.dumps({"project_id": "proj-fallback-after-raise"}),
        encoding="utf-8",
    )
    assert commands_shared._current_project_id() == "proj-fallback-after-raise"
