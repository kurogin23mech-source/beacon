import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import cmd_target
import occupation
import target_descriptor as td


@pytest.fixture
def project(monkeypatch):
    holder = {"data": None}

    def _load():
        return holder["data"]

    def _save(data, op=None):
        holder["data"] = data

    monkeypatch.setattr(cmd_target, "load_project", _load)
    monkeypatch.setattr(cmd_target, "save_project", _save)
    return holder


def _run_adopt(monkeypatch, *, kind="", defaults=False, json_mode=False):
    monkeypatch.setenv("BEACON_TC_KIND", kind)
    monkeypatch.setenv("BEACON_TC_PROFESSION_DEFAULTS", "1" if defaults else "0")
    monkeypatch.setenv("BEACON_JSON", "1" if json_mode else "0")
    cmd_target.cmd_target_class_adopt()


def test_legacy_sales_adopting_milestone_keeps_its_own_builtins(project, monkeypatch):
    data = occupation.build_new_project("Cairn", "o", "sales")
    data.pop("adopted_target_classes", None)
    project["data"] = data

    _run_adopt(monkeypatch, kind="milestone")

    assert project["data"][td.ADOPTED_TARGET_CLASSES_KEY] == [
        "opportunity", "account", "acquisition", "milestone"]
    assert "milestone" in occupation.owned_target_classes(project["data"])
    occupation.assert_target_class_owned(project["data"], "milestone")


def test_adopt_is_idempotent(project, monkeypatch):
    data = occupation.build_new_project("D", "o", "dev")
    project["data"] = data
    before = list(project["data"][td.ADOPTED_TARGET_CLASSES_KEY])
    _run_adopt(monkeypatch, kind="milestone")
    assert project["data"][td.ADOPTED_TARGET_CLASSES_KEY] == before


def test_adopt_rejects_unknown_kind(project, monkeypatch):
    project["data"] = occupation.build_new_project("D", "o", "dev")
    with pytest.raises(SystemExit):
        _run_adopt(monkeypatch, kind="bogus")


def test_adopt_requires_a_kind_without_defaults(project, monkeypatch):
    project["data"] = occupation.build_new_project("D", "o", "dev")
    with pytest.raises(SystemExit):
        _run_adopt(monkeypatch, kind="")


def test_profession_defaults_backfills_a_stale_seed(project, monkeypatch):
    data = occupation.build_new_project("D", "o", "dev")
    data["adopted_target_classes"] = ["release"]
    project["data"] = data
    assert set(occupation.owned_target_classes(data)) == {"release"}

    _run_adopt(monkeypatch, defaults=True)

    assert project["data"][td.ADOPTED_TARGET_CLASSES_KEY] == [
        "release", "milestone", "operation"]
    assert set(occupation.owned_target_classes(project["data"])) == {
        "release", "milestone", "operation"}


def test_dev_can_adopt_a_sales_class_symmetry(project, monkeypatch):
    project["data"] = occupation.build_new_project("D", "o", "dev")
    _run_adopt(monkeypatch, kind="opportunity")
    assert "opportunity" in occupation.owned_target_classes(project["data"])
    occupation.assert_target_class_owned(project["data"], "opportunity")


def test_kind_and_profession_defaults_are_mutually_exclusive(project, monkeypatch):
    project["data"] = occupation.build_new_project("D", "o", "sales")
    with pytest.raises(SystemExit):
        _run_adopt(monkeypatch, kind="milestone", defaults=True)


def test_json_shape_is_consistent_across_modes(project, monkeypatch, capsys):
    import json as _json
    project["data"] = occupation.build_new_project("D", "o", "dev")
    _run_adopt(monkeypatch, kind="milestone", json_mode=True)
    out = _json.loads(capsys.readouterr().out.strip())
    assert set(out.keys()) == {"added", "adopted"} and out["added"] == []
    _run_adopt(monkeypatch, kind="opportunity", json_mode=True)
    out2 = _json.loads(capsys.readouterr().out.strip())
    assert set(out2.keys()) == {"added", "adopted"} and out2["added"] == ["opportunity"]


def test_adopting_a_data_defined_class_is_a_noop_not_a_ghost(project, monkeypatch):
    declared = {"kind": "contract", "label": "契約", "profession": "legal",
                "type": "single-shot", "id_prefix": "ct-", "collection": "contracts",
                "phases": [{"key": "draft"}]}
    data = {"name": "p", "profession": "legal", "milestones": [],
            "adopted_target_classes": [], "target_classes": [declared]}
    project["data"] = data
    _run_adopt(monkeypatch, kind="contract")
    assert "contract" in occupation.owned_target_classes(project["data"])
    assert "contract" not in project["data"]["adopted_target_classes"]
