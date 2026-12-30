from __future__ import annotations

import sys
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import occupation
import target_state as tstate
import target_descriptor as td


def test_milestone_declares_feature_map_deliverable():
    dl = tstate.BUILTIN_TARGET_CLASSES["milestone"]["deliverable"]
    assert dl == {"kind": "feature-map", "label": "機能",
                  "projector": "changelog"}


def test_deliverable_is_stripped_from_the_state_model():
    assert "deliverable" in tstate.REGISTRY_ONLY_KEYS
    assert "deliverable" not in tstate.BUILTIN_STATE_MODELS["milestone"]


def test_accessor_reads_milestone_code_class():
    proj = occupation.resolve_deliverable({"profession": "dev"}, "milestone")
    assert proj == {"kind": "feature-map", "label": "機能",
                    "projector": "changelog", "ref": ""}


def test_accessor_reads_descriptor_class():
    deal = td.build_descriptor(
        kind="deal", label="商談", dtype="single-shot",
        id_prefix="deal-", collection="deals",
        deliverable={"kind": "pipeline", "projector": "rollup"})
    data = {"name": "t", "profession": "sales"}
    assert td.append_descriptor(data, deal) == []
    proj = occupation.resolve_deliverable(data, "deal")
    assert proj == {"kind": "pipeline", "label": "",
                    "projector": "rollup", "ref": ""}


def test_accessor_none_for_class_without_deliverable():
    assert occupation.resolve_deliverable({"profession": "sales"},
                                                 "opportunity") is None
    assert occupation.resolve_deliverable({"profession": "dev"},
                                                 "release") is None


def test_accessor_none_for_unknown_kind_or_empty():
    assert occupation.resolve_deliverable({}, "ghost") is None
    assert occupation.resolve_deliverable({}, "") is None
    assert occupation.resolve_deliverable(None, "milestone") is not None


def test_map_gate_is_class_adoption_not_a_profession_branch():
    for prof in ("dev", "sales", "backoffice", ""):
        proj = occupation.resolve_deliverable({"profession": prof},
                                                     "milestone")
        assert proj["projector"] == "changelog"


def test_every_builtin_deliverable_passes_shared_validation():
    for kind, cls in tstate.BUILTIN_TARGET_CLASSES.items():
        assert td.validate_deliverable(cls.get("deliverable"), kind) == []


def test_shared_validation_rejects_bad_projector():
    problems = td.validate_deliverable({"kind": "x", "projector": "bogus"}, "milestone")
    assert any("projector" in p for p in problems)
    assert td.validate_deliverable(None, "any") == []


def test_union_surfaces_milestone_map_for_dev():
    dev = {"name": "D", "profession": "dev", "milestones": []}
    assert occupation.project_deliverables(dev) == [
        {"target_class": "milestone", "kind": "feature-map", "label": "機能",
         "projector": "changelog", "ref": ""},
    ]


def test_union_empty_for_sales_until_a_class_declares_one():
    sales = {"name": "S", "profession": "sales", "opportunities": []}
    assert occupation.project_deliverables(sales) == []


def test_union_includes_adopted_descriptor_class():
    deal = td.build_descriptor(
        kind="deal", label="商談案件", dtype="single-shot",
        id_prefix="deal-", collection="deals",
        deliverable={"kind": "pipeline", "label": "パイプライン",
                     "projector": "rollup"})
    data = {"name": "D", "profession": "dev", "milestones": []}
    assert td.append_descriptor(data, deal) == []
    union = occupation.project_deliverables(data)
    classes = {d["target_class"] for d in union}
    assert classes == {"milestone", "deal"}
    deal_row = next(d for d in union if d["target_class"] == "deal")
    assert deal_row["projector"] == "rollup" and deal_row["label"] == "パイプライン"


def test_union_skips_adopted_classes_without_a_deliverable():
    dev = {"name": "D", "profession": "dev", "milestones": [], "operations": []}
    classes = {d["target_class"] for d in occupation.project_deliverables(dev)}
    assert "operation" not in classes
    assert "milestone" in classes


def test_bearing_classes_is_milestone_for_dev():
    dev = {"name": "D", "profession": "dev", "milestones": []}
    assert occupation.deliverable_bearing_classes(dev) == ["milestone"]


def test_bearing_classes_empty_for_sales_today():
    sales = {"name": "S", "profession": "sales", "opportunities": []}
    assert occupation.deliverable_bearing_classes(sales) == []


def test_bearing_classes_includes_descriptor_class():
    deal = td.build_descriptor(
        kind="deal", label="商談", dtype="single-shot",
        id_prefix="deal-", collection="deals",
        deliverable={"kind": "pipeline", "projector": "rollup"})
    data = {"name": "D", "profession": "dev", "milestones": []}
    assert td.append_descriptor(data, deal) == []
    assert occupation.deliverable_bearing_classes(data) == ["milestone", "deal"]


def test_opportunity_deliverable_is_isomorphic():
    opp = tstate.BUILTIN_TARGET_CLASSES["opportunity"]
    assert "deliverable" not in opp
    sales = {"name": "S", "profession": "sales", "opportunities": []}
    assert occupation.project_deliverables(sales) == []

    patched = {**opp, "deliverable": {"kind": "pipeline", "label": "パイプライン",
                                      "projector": "rollup"}}
    with mock.patch.dict(tstate.BUILTIN_TARGET_CLASSES,
                         {"opportunity": patched}):
        assert occupation.resolve_deliverable(sales, "opportunity") == {
            "kind": "pipeline", "label": "パイプライン",
            "projector": "rollup", "ref": ""}
        assert occupation.project_deliverables(sales) == [
            {"target_class": "opportunity", "kind": "pipeline",
             "label": "パイプライン", "projector": "rollup", "ref": ""}]
        assert td.validate_deliverable(patched["deliverable"], "opportunity") == []
    assert "deliverable" not in tstate.BUILTIN_TARGET_CLASSES["opportunity"]


def test_doc_projector_requires_ref():
    bad = {"kind": "feature-map", "projector": "doc"}
    assert any("ref" in p for p in td.validate_deliverable(bad, "x"))
    assert td.normalize_deliverable(bad) is None
    bad_empty = {"kind": "feature-map", "projector": "doc", "ref": "  "}
    assert td.normalize_deliverable(bad_empty) is None
    ok = {"kind": "feature-map", "projector": "doc", "ref": "application-map"}
    assert td.validate_deliverable(ok, "x") == []
    assert td.normalize_deliverable(ok)["ref"] == "application-map"
    assert td.validate_deliverable({"kind": "p", "projector": "rollup"}, "x") == []


def test_project_deliverables_tolerates_none_like_sibling():
    assert occupation.project_deliverables(None) == []
    assert occupation.deliverable_bearing_classes(None) == []
