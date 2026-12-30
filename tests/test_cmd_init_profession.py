from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "lib"))

import commands
import core
import occupation


@pytest.fixture
def project_cwd(tmp_path, monkeypatch):
    cwd = tmp_path / "proj"
    cwd.mkdir()
    (cwd / ".beacon").mkdir()
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(cwd / ".beacon" / "project.json"))
    monkeypatch.setenv("BEACON_NAME", "test-proj")
    monkeypatch.setenv("BEACON_OBJECTIVE", "test obj")
    monkeypatch.setenv("BEACON_RETRO_DAY", "monday")
    monkeypatch.setattr(commands, "_maybe_prompt_initial_profile", lambda: None)
    monkeypatch.delenv("BEACON_SENSITIVITY", raising=False)
    monkeypatch.delenv("BEACON_PROFESSION", raising=False)
    return cwd


def _read(cwd: Path) -> dict:
    return json.loads((cwd / ".beacon" / "project.json").read_text())


def test_default_profession_is_dev(project_cwd):
    commands.cmd_init()
    data = _read(project_cwd)
    assert data["profession"] == "dev"
    assert data["milestones"] == []
    assert "opportunities" not in data
    core.validate_project(data)


def test_sales_profession_emits_sales_schema(project_cwd, monkeypatch, capsys):
    monkeypatch.setenv("BEACON_PROFESSION", "sales")
    commands.cmd_init()
    data = _read(project_cwd)
    assert data["profession"] == "sales"
    assert data["opportunities"] == []
    assert data["accounts"] == []
    assert data["milestones"] == []
    core.validate_project(data)
    out = capsys.readouterr().out
    assert "profession = sales" in out
    assert "beacon account add" in out


def test_sales_profession_case_insensitive(project_cwd, monkeypatch):
    monkeypatch.setenv("BEACON_PROFESSION", "SALES")
    commands.cmd_init()
    assert _read(project_cwd)["profession"] == "sales"


def test_data_defined_profession_creates_descriptor_skeleton(project_cwd,
                                                             monkeypatch,
                                                             capsys):
    monkeypatch.setenv("BEACON_PROFESSION", "legal")
    commands.cmd_init()
    data = _read(project_cwd)
    assert data["profession"] == "legal"
    assert data["milestones"] == []
    assert data["target_classes"] == []
    core.validate_project(data)
    out = capsys.readouterr().out
    assert "profession = legal" in out
    assert "beacon target-class add" in out


def test_dev_stamps_adopted_builtins(project_cwd):
    commands.cmd_init()
    data = _read(project_cwd)
    assert data["adopted_target_classes"] == ["milestone", "operation", "release"]


def test_sales_stamps_its_builtins(project_cwd, monkeypatch):
    monkeypatch.setenv("BEACON_PROFESSION", "sales")
    commands.cmd_init()
    data = _read(project_cwd)
    assert data["adopted_target_classes"] == ["opportunity", "account", "acquisition"]


def test_data_defined_stamps_empty_adopted_set(project_cwd, monkeypatch):
    monkeypatch.setenv("BEACON_PROFESSION", "legal")
    commands.cmd_init()
    data = _read(project_cwd)
    assert data["adopted_target_classes"] == []


def test_backoffice_seeds_descriptors_and_empty_adopted_set(project_cwd,
                                                            monkeypatch,
                                                            capsys):
    monkeypatch.setenv("BEACON_PROFESSION", "backoffice")
    commands.cmd_init()
    data = _read(project_cwd)
    assert data["profession"] == "backoffice"
    assert data["milestones"] == []
    assert len(data["target_classes"]) > 0
    assert data["adopted_target_classes"] == []
    core.validate_project(data)
    out = capsys.readouterr().out
    assert "profession = backoffice" in out


def test_backoffice_hyphenated_alias(project_cwd, monkeypatch):
    monkeypatch.setenv("BEACON_PROFESSION", "back-office")
    commands.cmd_init()
    data = _read(project_cwd)
    assert data["profession"] == "backoffice"
    assert len(data["target_classes"]) > 0
    assert data["adopted_target_classes"] == []
    core.validate_project(data)


def test_seam_composes_dev_directly():
    data = occupation.build_new_project("p", "obj", "dev")
    assert data["profession"] == "dev"
    assert data["milestones"] == []
    assert data["adopted_target_classes"] == ["milestone", "operation", "release"]
    assert "opportunities" not in data


def test_seam_composes_sales_directly():
    data = occupation.build_new_project("p", "obj", "sales")
    assert data["profession"] == "sales"
    assert data["opportunities"] == []
    assert data["accounts"] == []
    assert data["adopted_target_classes"] == ["opportunity", "account", "acquisition"]


def test_seam_normalises_raw_profession():
    data = occupation.build_new_project("p", "obj", "  SALES  ")
    assert data["profession"] == "sales"
    assert data["opportunities"] == []


def test_seam_empty_profession_is_dev():
    data = occupation.build_new_project("p", "obj", "")
    assert data["profession"] == "dev"
    assert data["adopted_target_classes"] == ["milestone", "operation", "release"]


def test_init_display_single_source_mapping():
    dev = occupation.init_display("dev")
    assert dev["schema_label"] == ""
    assert dev["next_hint"] == "Next: beacon milestone add"

    sales = occupation.init_display("sales")
    assert "profession = sales" in sales["schema_label"]
    assert sales["next_hint"] == "Next: beacon account add / beacon opportunity add"

    back = occupation.init_display("back-office")
    assert "profession = backoffice" in back["schema_label"]
    assert "beacon target create" in back["next_hint"]

    legal = occupation.init_display("legal")
    assert "profession = legal" in legal["schema_label"]
    assert "beacon target-class add" in legal["next_hint"]


def test_init_display_agrees_with_the_seam_on_raw_values():
    for raw in ("  SALES  ", "", "Back-Office", "dev", "legal"):
        canonical = occupation.build_new_project("p", "o", raw)["profession"]
        assert occupation.init_display(raw) == occupation.init_display(canonical)


def test_next_hint_single_source_init_and_onboarding_agree():
    for prof in ("dev", "sales", "backoffice", "back-office", "legal", "", None):
        disp = occupation.init_display(prof)["next_hint"]
        plan = occupation.onboarding_plan(prof)["next_hint"]
        assert disp.startswith("Next: ")
        assert disp == "Next: " + plan


def test_backoffice_and_data_defined_next_hints_carry_the_full_form():
    back = occupation.onboarding_plan("backoffice")["next_hint"]
    assert back == ("beacon target create --class contract --label <名前> "
                    "--field counterparty=<相手方>")
    legal = occupation.onboarding_plan("legal")["next_hint"]
    assert "--profession legal" in legal
    assert legal.startswith("beacon target-class add --kind")


def test_normalize_profession_is_the_one_home():
    assert occupation.normalize_profession("  SALES ") == "sales"
    assert occupation.normalize_profession("") == "dev"
    assert occupation.normalize_profession(None) == "dev"
    assert occupation.normalize_profession("back-office") == "backoffice"
    assert occupation.normalize_profession("Back-Office") == "backoffice"
    assert occupation.normalize_profession("legal") == "legal"


def test_front_door_table_is_single_source_for_all_three_accessors():
    for prof, entry in occupation._PROFESSION_FRONT_DOOR.items():
        assert occupation.init_display(prof)["schema_label"] == entry["schema_label"]
        assert occupation.profession_next_hint(prof) == entry["next_hint"]
        assert occupation.onboarding_plan(prof)["vision_role"] == entry["vision_role"]
        assert occupation.init_display(prof)["next_hint"] \
            == "Next: " + occupation.onboarding_plan(prof)["next_hint"]


def test_back_office_alias_reaches_backoffice_plan():
    assert occupation.onboarding_plan("back-office") == occupation.onboarding_plan("backoffice")
    assert occupation.init_display("back-office") == occupation.init_display("backoffice")
