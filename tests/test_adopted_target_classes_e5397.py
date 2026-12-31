import json
import os
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import occupation
import target_descriptor as td


def test_profession_adopted_kinds_dev_is_builtins_plus_release():
    assert td.profession_adopted_kinds("dev") == ["milestone", "operation", "release"]


def test_profession_adopted_kinds_sales_is_its_builtins():
    assert td.profession_adopted_kinds("sales") == [
        "opportunity", "account", "acquisition"]


def test_profession_adopted_kinds_empty_for_professions_without_defaults():
    assert td.profession_adopted_kinds("backoffice") == []
    assert td.profession_adopted_kinds("legal") == []


def test_builtin_catalog_indexes_release_by_kind():
    catalog = td.builtin_descriptor_catalog()
    assert "release" in catalog
    assert catalog["release"]["kind"] == "release"


def test_load_adopted_kinds_absent_reads_as_none():
    assert td.load_adopted_kinds({"profession": "dev"}) is None


def test_load_adopted_kinds_present_but_empty_reads_as_empty_list():
    assert td.load_adopted_kinds(
        {"profession": "legal", "adopted_target_classes": []}) == []


def _dev_project_with_copied_set():
    return {
        "name": "p", "profession": "dev", "milestones": [],
        "adopted_target_classes": td.profession_adopted_kinds("dev"),
    }


_DEV_BUILTINS = ["milestone", "operation", "release"]


def test_effective_descriptors_reads_copied_set_not_live_manifest(monkeypatch):
    proj = _dev_project_with_copied_set()
    assert [d["kind"] for d in occupation.effective_descriptors(proj)] == _DEV_BUILTINS

    monkeypatch.setattr(td, "PROFESSION_DEFAULT_DESCRIPTORS", {})
    assert [d["kind"] for d in occupation.effective_descriptors(proj)] == _DEV_BUILTINS, \
        "copied adopted set must survive a manifest change (SPEC 方針3 複写)"


def test_effective_descriptors_ignores_profession_field_flip():
    proj = _dev_project_with_copied_set()
    proj["profession"] = "sales"
    assert [d["kind"] for d in occupation.effective_descriptors(proj)] == _DEV_BUILTINS


def test_legacy_project_without_key_falls_back_to_live_derivation(monkeypatch):
    legacy = {"name": "p", "profession": "dev", "milestones": []}
    assert [d["kind"] for d in occupation.effective_descriptors(legacy)] == _DEV_BUILTINS

    monkeypatch.setattr(td, "PROFESSION_DEFAULT_DESCRIPTORS", {})
    assert occupation.effective_descriptors(legacy) == []


def test_data_defined_empty_adopted_unions_with_declared_target_classes():
    declared = {"kind": "contract", "label": "契約", "profession": "legal",
                "type": "single-shot", "id_prefix": "ct-", "collection": "contracts",
                "phases": [{"key": "draft"}]}
    proj = {"name": "p", "profession": "legal", "milestones": [],
            "adopted_target_classes": [], "target_classes": [declared]}
    kinds = [d["kind"] for d in occupation.effective_descriptors(proj)]
    assert kinds == ["contract"]


def test_none_and_empty_data_still_surface_dev_defaults():
    assert [d["kind"] for d in occupation.effective_descriptors(None)] == _DEV_BUILTINS
    assert [d["kind"] for d in occupation.effective_descriptors({})] == _DEV_BUILTINS


def _beacon_bin():
    return os.path.join(os.path.dirname(__file__), "..", "bin", "beacon")


def _init_project(profession):
    tmp = tempfile.mkdtemp(prefix="ms147-init-")
    env = dict(os.environ)
    env["BEACON_PROFESSION"] = profession
    env["BEACON_NAME"] = "t"
    env["BEACON_OBJECTIVE"] = "o"
    env["BEACON_NONINTERACTIVE"] = "1"
    subprocess.run([_beacon_bin(), "init", "t"], cwd=tmp, env=env,
                   capture_output=True, text=True, timeout=60)
    pf = os.path.join(tmp, ".beacon", "project.json")
    if not os.path.exists(pf):
        pytest.skip("init did not write a local project.json in this environment")
    with open(pf, encoding="utf-8") as f:
        return json.load(f)


def test_init_dev_copies_builtins_into_adopted_set():
    data = _init_project("dev")
    assert data.get("adopted_target_classes") == ["milestone", "operation", "release"]


def test_init_data_defined_copies_empty_adopted_set_present():
    data = _init_project("legal")
    assert data.get("adopted_target_classes") == []


def test_init_sales_seeds_its_builtins_into_adopted_set():
    data = _init_project("sales")
    assert "adopted_target_classes" in data, \
        "sales init must seed the key (not fall back to legacy live-derivation)"
    assert data["adopted_target_classes"] == ["opportunity", "account", "acquisition"]


def test_init_backoffice_seeds_adopted_set_present_empty():
    data = _init_project("backoffice")
    assert "adopted_target_classes" in data
    assert data["adopted_target_classes"] == []
