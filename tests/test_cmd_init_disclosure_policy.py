from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "lib"))

import commands


@pytest.fixture
def project_cwd(tmp_path, monkeypatch):
    cwd = tmp_path / "proj"
    cwd.mkdir()
    (cwd / ".beacon").mkdir()
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(cwd / ".beacon" / "project.json"))
    monkeypatch.setenv("BEACON_NAME", "test-proj")
    monkeypatch.setenv("BEACON_OBJECTIVE", "test obj")
    monkeypatch.setenv("BEACON_RETRO_DAY", "friday")
    monkeypatch.setattr(commands, "_maybe_prompt_initial_profile",
                        lambda: None)
    monkeypatch.delenv("BEACON_SENSITIVITY", raising=False)
    return cwd


def _read_project_json(cwd: Path) -> dict:
    return json.loads((cwd / ".beacon" / "project.json").read_text())


def test_init_default_sensitivity_is_high(project_cwd, capsys):
    commands.cmd_init()
    data = _read_project_json(project_cwd)
    assert data["disclosure_policy"]["sensitivity"] == "high"
    assert data["disclosure_policy"]["t5_response_mode"] == "schema-only"
    assert data["disclosure_policy"]["t5_free_text"] is False


def test_init_default_prints_high_posture_banner(project_cwd, capsys):
    commands.cmd_init()
    out = capsys.readouterr().out
    assert "disclosure_policy.sensitivity = high" in out


def test_init_sensitivity_low_via_env(project_cwd, monkeypatch, capsys):
    monkeypatch.setenv("BEACON_SENSITIVITY", "low")
    commands.cmd_init()
    data = _read_project_json(project_cwd)
    policy = data["disclosure_policy"]
    assert policy["sensitivity"] == "low"
    assert policy["t5_response_mode"] == "free"
    assert policy["t5_free_text"] is True


def test_init_low_posture_prints_open_banner(project_cwd, monkeypatch, capsys):
    monkeypatch.setenv("BEACON_SENSITIVITY", "low")
    commands.cmd_init()
    out = capsys.readouterr().out
    assert "disclosure_policy.sensitivity = low" in out


def test_init_unknown_sensitivity_falls_back_to_high(project_cwd, monkeypatch):
    monkeypatch.setenv("BEACON_SENSITIVITY", "LOW-typo")
    commands.cmd_init()
    data = _read_project_json(project_cwd)
    assert data["disclosure_policy"]["sensitivity"] == "high"


def test_init_empty_sensitivity_treated_as_default(project_cwd, monkeypatch):
    monkeypatch.setenv("BEACON_SENSITIVITY", "")
    commands.cmd_init()
    data = _read_project_json(project_cwd)
    assert data["disclosure_policy"]["sensitivity"] == "high"


def test_init_sensitivity_low_uppercase_normalized(project_cwd, monkeypatch):
    monkeypatch.setenv("BEACON_SENSITIVITY", "LOW")
    commands.cmd_init()
    data = _read_project_json(project_cwd)
    assert data["disclosure_policy"]["sensitivity"] == "low"


def test_init_disclosure_policy_is_top_level_field(project_cwd):
    commands.cmd_init()
    data = _read_project_json(project_cwd)
    assert "disclosure_policy" in data
    assert "meta" not in data or "disclosure_policy" not in data.get("meta", {})


def test_init_preserves_other_fields(project_cwd):
    commands.cmd_init()
    data = _read_project_json(project_cwd)
    assert data["name"] == "test-proj"
    assert data["objective"] == "test obj"
    assert data["retro_day"] == "friday"
    assert data["milestones"] == []
