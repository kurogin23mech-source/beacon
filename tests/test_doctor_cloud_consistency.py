from __future__ import annotations

import json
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
    (root / ".beacon").mkdir()
    original_cwd = os.getcwd()
    os.chdir(root)
    try:
        yield root
    finally:
        os.chdir(original_cwd)
        tmp.cleanup()


def _write_cloud_json(root: Path, payload: dict | None = None) -> None:
    payload = payload or {"project_id": "test-proj", "api_url": "https://example.test"}
    (root / ".beacon" / "cloud.json").write_text(json.dumps(payload), encoding="utf-8")


def _write_config_json(root: Path, payload: dict) -> None:
    (root / ".beacon" / "config.json").write_text(json.dumps(payload), encoding="utf-8")


def test_warns_when_cloud_exists_but_config_mode_is_local(in_tmp_cwd):
    from commands import _doctor_check_cloud_state_consistency

    _write_cloud_json(in_tmp_cwd)
    _write_config_json(in_tmp_cwd, {"mode": "local"})

    warnings = _doctor_check_cloud_state_consistency()
    assert len(warnings) == 1
    w = warnings[0]
    assert "WARN [cloud-state-divergence]" in w
    assert "cloud.json exists" in w
    assert "'local'" in w
    assert "Repair" in w
    assert "config.json" in w
    assert "last modified" in w


def test_warns_when_cloud_exists_but_config_mode_is_arbitrary_non_cloud(in_tmp_cwd):
    from commands import _doctor_check_cloud_state_consistency

    _write_cloud_json(in_tmp_cwd)
    _write_config_json(in_tmp_cwd, {"mode": "offline"})

    warnings = _doctor_check_cloud_state_consistency()
    assert len(warnings) == 1
    assert "'offline'" in warnings[0]


def test_warns_when_config_mode_is_cloud_but_cloud_json_missing(in_tmp_cwd):
    from commands import _doctor_check_cloud_state_consistency

    _write_config_json(in_tmp_cwd, {"mode": "cloud"})
    assert not (in_tmp_cwd / ".beacon" / "cloud.json").exists()

    warnings = _doctor_check_cloud_state_consistency()
    assert len(warnings) == 1
    w = warnings[0]
    assert "WARN [cloud-state-divergence]" in w
    assert "cloud.json is missing" in w
    assert "LocalStore" in w
    assert "Repair" in w
    assert "beacon cloud upload-initial" in w
    assert "last modified" in w


def test_silent_when_both_files_absent(in_tmp_cwd):
    from commands import _doctor_check_cloud_state_consistency

    warnings = _doctor_check_cloud_state_consistency()
    assert warnings == []


def test_silent_when_only_cloud_json_present(in_tmp_cwd):
    from commands import _doctor_check_cloud_state_consistency

    _write_cloud_json(in_tmp_cwd)
    warnings = _doctor_check_cloud_state_consistency()
    assert warnings == []


def test_silent_when_config_has_no_mode_field(in_tmp_cwd):
    from commands import _doctor_check_cloud_state_consistency

    _write_cloud_json(in_tmp_cwd)
    _write_config_json(in_tmp_cwd, {"some_other_setting": "value"})
    warnings = _doctor_check_cloud_state_consistency()
    assert warnings == []


def test_silent_when_both_agree_cloud(in_tmp_cwd):
    from commands import _doctor_check_cloud_state_consistency

    _write_cloud_json(in_tmp_cwd)
    _write_config_json(in_tmp_cwd, {"mode": "cloud"})
    warnings = _doctor_check_cloud_state_consistency()
    assert warnings == []


def test_silent_when_both_agree_local(in_tmp_cwd):
    from commands import _doctor_check_cloud_state_consistency

    _write_config_json(in_tmp_cwd, {"mode": "local"})
    warnings = _doctor_check_cloud_state_consistency()
    assert warnings == []


def test_silent_when_config_json_unreadable(in_tmp_cwd):
    from commands import _doctor_check_cloud_state_consistency

    _write_cloud_json(in_tmp_cwd)
    (in_tmp_cwd / ".beacon" / "config.json").write_text("not json {{{", encoding="utf-8")
    warnings = _doctor_check_cloud_state_consistency()
    assert warnings == []


def test_silent_when_config_json_is_list(in_tmp_cwd):
    from commands import _doctor_check_cloud_state_consistency

    _write_cloud_json(in_tmp_cwd)
    (in_tmp_cwd / ".beacon" / "config.json").write_text("[1,2,3]", encoding="utf-8")
    warnings = _doctor_check_cloud_state_consistency()
    assert warnings == []
