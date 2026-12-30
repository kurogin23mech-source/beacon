import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import occupation
import target_descriptor as td


def _adopting_release(profession):
    return {"name": "p", "profession": profession, "milestones": [],
            "adopted_target_classes": ["release"]}


def test_non_dev_profession_adopting_release_owns_it():
    proj = _adopting_release("legal")
    kinds = [d["kind"] for d in occupation._descriptors_owned_by(proj)]
    assert "release" in kinds, \
        "adoption decided membership; the dev stamp must not undo it"


def test_owned_target_classes_includes_adopted_release_for_non_dev():
    assert "release" in occupation.owned_target_classes(
        _adopting_release("legal"))


def test_adopted_release_surfaces_as_a_projected_target_row():
    proj = _adopting_release("legal")
    proj["release_targets"] = [{"id": "rel-1", "label": "v1", "phase": "draft"}]
    rows = occupation.project_targets(proj)
    assert any(r.get("id") == "rel-1" for r in rows), \
        "an adopted class's instances must appear in the project's Target frame"


def test_dev_complete_adopted_set_owns_all_builtins_and_release():
    proj = {"name": "p", "profession": "dev", "milestones": [],
            "adopted_target_classes": td.profession_adopted_kinds("dev")}
    owned = occupation.owned_target_classes(proj)
    for kind in ("milestone", "operation", "release"):
        assert kind in owned


def test_partial_adopted_set_is_authoritative_ms150():
    proj = {"name": "p", "profession": "dev", "milestones": [],
            "adopted_target_classes": ["release"]}
    assert set(occupation.owned_target_classes(proj)) == {"release"}


def test_legacy_project_enumerates_a_declared_class_regardless_of_stamp():
    proj = {"name": "p", "profession": "sales", "milestones": [],
            "target_classes": [dict(td.RELEASE_DESCRIPTOR)]}
    kinds = [d["kind"] for d in occupation._descriptors_owned_by(proj)]
    assert "release" in kinds


def test_legacy_sales_gets_its_own_builtins_not_dev_ones():
    proj = {"name": "p", "profession": "sales", "milestones": []}
    kinds = [d["kind"] for d in occupation._descriptors_owned_by(proj)]
    assert kinds == ["opportunity", "account", "acquisition"]
    for dev_builtin in ("milestone", "operation", "release"):
        assert dev_builtin not in kinds


def test_legacy_dev_surfaces_its_builtin_defaults():
    proj = {"name": "p", "profession": "dev", "milestones": []}
    kinds = [d["kind"] for d in occupation._descriptors_owned_by(proj)]
    assert kinds == ["milestone", "operation", "release"]
