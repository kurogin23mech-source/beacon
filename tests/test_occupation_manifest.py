from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import occupation as occ
import target_engine as te
import target_state as ts


CLASS_KEYS = {"kind", "collection", "id_field", "id_prefix", "narrowing",
              "arms", "work_item_arm", "evidence_arms", "changelog", "phase_ball",
              "state_model"}


def _dev():
    return {"name": "d", "profession": "dev",
            "milestones": [{"id": "ms-1", "title": "M", "status": "in_progress",
                            "entries": []}]}


def _sales():
    return {"name": "s", "profession": "sales", "milestones": [],
            "opportunities": [{"id": "opp-1", "label": "O", "status": "open",
                               "phase": "lead", "who_has_the_ball": "self",
                               "activities": [], "communications": []}]}


def _class(manifest, collection):
    for tc in manifest["target_classes"]:
        if tc["collection"] == collection:
            return tc
    raise AssertionError(f"{collection} not in manifest")


def test_manifest_top_level_shape():
    m = occ.profession_manifest(_dev())
    assert m["profession"] == "dev"
    assert isinstance(m["target_classes"], list) and m["target_classes"]
    for tc in m["target_classes"]:
        assert set(tc) == CLASS_KEYS


def test_dev_and_sales_same_shape():
    dev = occ.profession_manifest(_dev())
    sales = occ.profession_manifest(_sales())
    assert sales["profession"] == "sales"
    dev_keysets = [set(tc) for tc in dev["target_classes"]]
    sales_keysets = [set(tc) for tc in sales["target_classes"]]
    assert dev_keysets and sales_keysets
    assert all(ks == CLASS_KEYS for ks in dev_keysets + sales_keysets)


def test_dev_milestone_arm_roles():
    ms = _class(occ.profession_manifest(_dev()), "milestones")
    assert ms["kind"] == "milestone"
    assert ms["id_prefix"] == "ms-"
    assert ms["narrowing"] is True
    assert ms["work_item_arm"] == {"arm": "entries", "item_type": "task",
                                   "kind": "task", "id_prefix": "e-"}
    assert ms["evidence_arms"] == [{"arm": "entries", "item_type": "commit"}]
    assert ms["changelog"] == {"arm": "entries", "recorder": "milestone"}
    assert ms["phase_ball"] is None
    assert ms["state_model"]["shape"] == "status_enum"
    assert ms["state_model"]["state_field"] == "status"
    assert ms["state_model"]["ball_field"] is None
    assert {"done", "observing"} <= set(ms["state_model"]["gated_states"])
    assert ms["state_model"]["completion_gate"] == "spine"
    assert ms["state_model"]["generic_advance"] is True


def test_sales_opportunity_arm_roles():
    opp = _class(occ.profession_manifest(_sales()), "opportunities")
    assert opp["kind"] == "opportunity"
    assert opp["id_prefix"] == "opp-"
    assert opp["work_item_arm"] == {"arm": "activities", "item_type": None,
                                    "kind": "activity", "id_prefix": "act-"}
    assert opp["evidence_arms"] == [{"arm": "communications", "item_type": None}]
    assert opp["changelog"] is None
    assert opp["phase_ball"] == {"phase_field": "phase",
                                 "ball_field": "who_has_the_ball"}
    assert opp["state_model"]["shape"] == "funnel"
    assert opp["state_model"]["state_field"] == "phase"
    assert opp["state_model"]["ball_field"] == "who_has_the_ball"
    assert opp["state_model"]["completion_gate"] == "sales-judge"
    assert opp["state_model"]["generic_advance"] is True


def test_sales_account_state_model_has_no_generic_advance():
    acc = _class(occ.profession_manifest(_sales()), "accounts")
    assert acc["kind"] == "account"
    assert acc["state_model"]["shape"] == "funnel"
    assert acc["state_model"]["generic_advance"] is False
    assert "funnel_seam" not in acc["state_model"]
    opp = _class(occ.profession_manifest(_sales()), "opportunities")
    assert opp["state_model"]["generic_advance"] is True


def test_manifest_scoped_to_target_collections():
    cols = {tc["collection"]
            for tc in occ.profession_manifest(_sales())["target_classes"]}
    assert cols == {"milestones", "opportunities", "operations", "accounts"}


def test_registries_derive_from_single_source_e5265():
    master = ts.BUILTIN_TARGET_CLASSES
    agg = [c for c in master.values() if c["aggregatable"]]
    assert occ.TARGET_COLLECTIONS == tuple(c["collection"] for c in agg)
    assert occ.TARGET_COLLECTIONS == ("milestones", "opportunities", "operations",
                                      "accounts")
    assert occ._COLLECTION_KIND == {c["collection"]: c["kind"] for c in agg}
    assert occ._ARM_ROLES == {c["collection"]: c["arm_roles"] for c in agg
                              if c["arm_roles"] is not None}
    assert master["acquisition"]["aggregatable"] is False
    assert "acquisitions" not in occ.TARGET_COLLECTIONS
    assert "acquisition" not in occ._COLLECTION_KIND.values()
    assert "acquisition" in ts.BUILTIN_STATE_MODELS
    for kind in master:
        for rk in ts.REGISTRY_ONLY_KEYS:
            assert rk not in ts.BUILTIN_STATE_MODELS[kind]


def test_state_model_key_shape_pinned_e5265():
    base = {"kind", "shape", "state_field", "advanceable_states", "routed_states",
            "ball_field", "monotonic", "phases_ref", "completion_gate", "never_terminal"}
    expected = {
        "milestone": base,
        "operation": base,
        "acquisition": base,
        "opportunity": base | {"funnel_seam"},
        "account": base | {"funnel_seam", "phase_verb"},
    }
    for kind, keys in expected.items():
        assert set(ts.BUILTIN_STATE_MODELS[kind]) == keys, kind


def test_master_validator_catches_violations_e5265(monkeypatch):
    import pytest
    good = ts.BUILTIN_TARGET_CLASSES

    def _run(mutated):
        monkeypatch.setattr(ts, "BUILTIN_TARGET_CLASSES", mutated)
        monkeypatch.setattr(ts, "BUILTIN_STATE_MODELS", {
            k: {kk: vv for kk, vv in c.items() if kk not in ts.REGISTRY_ONLY_KEYS}
            for k, c in mutated.items()})
        ts._validate_builtin_target_classes()

    m = dict(good); m["milestone"] = dict(good["milestone"], kind="not-milestone")
    with pytest.raises(AssertionError):
        _run(m)
    m = dict(good); m["milestone"] = dict(good["milestone"], arm_roles=None)
    with pytest.raises(AssertionError):
        _run(m)
    m = dict(good)
    acct = {k: v for k, v in good["account"].items() if k != "phase_verb"}
    m["account"] = acct
    with pytest.raises(AssertionError):
        _run(m)


def test_operation_is_a_manifest_target_class_without_work_item_arm():
    op = _class(occ.profession_manifest(_dev()), "operations")
    assert op["kind"] == "operation"
    assert op["id_prefix"] == "op-"
    assert op["work_item_arm"] is None
    assert op["evidence_arms"] == []
    assert op["changelog"] == {"arm": "entries", "recorder": "plain"}
    assert op["phase_ball"] is None
    assert op["state_model"]["shape"] == "transition_table"
    assert op["state_model"]["state_field"] == "status"
    assert op["state_model"]["ball_field"] is None
    assert op["state_model"]["gated_states"] == ["closed"]
    assert op["state_model"]["completion_gate"] == "spine"
    assert op["state_model"]["generic_advance"] is True
    assert set(op) == CLASS_KEYS


_LEGAL = {
    "kind": "matter", "label": "案件", "profession": "legal",
    "type": "single-shot", "id_prefix": "mat-", "collection": "matters",
    "decomposition": {"id_field": "id", "arms": ["work_items", "evidence"]},
    "fields": [{"key": "counterparty", "label": "相手方", "required": True}],
    "phases": [{"key": "open", "label": "受任"},
               {"key": "closed", "label": "完了", "terminal": True}],
}


def _legal():
    data = {"name": "L", "profession": "legal", "milestones": [],
            "target_classes": [_LEGAL]}
    te.create_target(data, _LEGAL, label="X社 訴訟",
                     fields={"counterparty": "X社"})
    return data


def test_descriptor_occupation_lights_up_arms():
    mat = _class(occ.profession_manifest(_legal()), "matters")
    assert mat["kind"] == "matter"
    assert mat["id_prefix"] == "mat-"
    assert mat["work_item_arm"] == {"arm": "work_items", "item_type": None, "kind": "work_item"}
    assert mat["evidence_arms"] == [{"arm": "evidence", "item_type": None}]
    assert set(mat) == CLASS_KEYS
    assert mat["state_model"]["shape"] == "phases"
    assert mat["state_model"]["state_field"] == "phase"
    assert mat["phase_ball"] == {"phase_field": "phase",
                                 "ball_field": "who_has_the_ball"}
    assert "closed" in mat["state_model"]["gated_states"]
    assert mat["state_model"]["completion_gate"] == "self-close-ban"


def test_descriptor_custom_arms_have_no_workitem_arm():
    contract = {
        "kind": "contract", "label": "契約", "profession": "legal",
        "type": "single-shot", "id_prefix": "ctr-", "collection": "contracts",
        "decomposition": {"id_field": "id", "arms": ["clauses"]},
        "fields": [], "phases": [{"key": "drafting", "label": "起草"}],
    }
    data = {"name": "L", "profession": "legal", "milestones": [],
            "target_classes": [contract]}
    te.create_target(data, contract, label="NDA")
    ctr = _class(occ.profession_manifest(data), "contracts")
    assert ctr["arms"] == ("clauses",)
    assert ctr["work_item_arm"] is None
    assert ctr["evidence_arms"] == []


def test_builtin_collections_always_present():
    cols = {tc["collection"] for tc in occ.profession_manifest(_dev())["target_classes"]}
    assert {"milestones", "opportunities"} <= cols
