import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import occupation as occ
import scenario_bisect as sb


TICKET = {
    "kind": "ticket", "label": "チケット", "profession": "backoffice",
    "type": "single-shot", "id_prefix": "tkt-", "collection": "tickets",
    "decomposition": {"id_field": "id", "arms": ["replies", "messages"]},
    "work_item_arm": {"arm": "replies", "item_type": None, "kind": "work_item"},
    "evidence_arms": [{"arm": "messages", "item_type": None}],
}


def _ticket_project():
    return {"profession": "backoffice", "target_classes": [TICKET],
            "tickets": []}


def test_claim_target_kinds_includes_operation():
    kinds = occ.claim_target_kinds({})
    assert "operation" in kinds
    assert "milestone" in kinds and "opportunity" in kinds and "account" in kinds


def test_claim_target_kinds_covers_non_aggregatable_acquisition():
    assert "acquisition" in occ.claim_target_kinds({})


def test_claim_target_kinds_includes_descriptor_kind():
    assert "ticket" in occ.claim_target_kinds(_ticket_project())


def test_canonical_claim_kind_builtin_shorthand_and_canonical():
    for tok, want in [("ms", "milestone"), ("milestone", "milestone"),
                      ("opp", "opportunity"), ("acc", "account"),
                      ("op", "operation")]:
        assert occ.canonical_claim_kind(tok, {}) == want


def test_canonical_claim_kind_descriptor_aware():
    data = _ticket_project()
    assert occ.canonical_claim_kind("ticket", data) == "ticket"
    assert occ.canonical_claim_kind("tkt", data) == "ticket"


def test_canonical_claim_kind_unknown_is_empty():
    assert occ.canonical_claim_kind("bogus", {}) == ""
    assert occ.canonical_claim_kind("", {}) == ""


def test_canonical_claim_kind_covers_acquisition():
    assert occ.canonical_claim_kind("acquisition", {}) == "acquisition"
    assert occ.canonical_claim_kind("acq", {}) == "acquisition"


def test_claim_target_kinds_subset_of_validatable():
    for data in ({}, _ticket_project()):
        for kind in occ.claim_target_kinds(data):
            assert occ.canonical_claim_kind(kind, data) == kind, kind


def test_collection_kind_coverage_flag():
    assert occ.collection_kind({}, "acquisitions", include_non_aggregatable=True) \
        == "acquisition"
    assert occ.collection_kind({}, "acquisitions") == ""


def test_collection_kind_descriptor_and_unknown():
    data = _ticket_project()
    assert occ.collection_kind(data, "tickets") == "ticket"
    assert occ.collection_kind(data, "tickets",
                               include_non_aggregatable=True) == "ticket"
    assert occ.collection_kind({}, "nonesuch") == ""


def test_claims_valid_target_kinds_public_accessor():
    import claims
    assert claims.valid_target_kinds() == frozenset(
        {"ms", "task", "operation", "free"})
    assert claims.readable_target_kinds() == frozenset(
        {"ms", "task", "operation", "free", "trek"})


def test_non_claimable_protocol_kinds_derivation():
    assert occ.non_claimable_protocol_kinds({}) == ("free", "task")


def test_all_evidence_covers_sales_both_grains():
    store = {
        "profession": "sales",
        "opportunities": [{"id": "opp-1",
                           "communications": [{"id": "c1"}],
                           "activities": [{"id": "act-1",
                                           "communications": [{"id": "c2"}]}]}],
        "accounts": [{"id": "acc-1",
                      "communications": [{"id": "c3"}],
                      "nurturings": [{"id": "nrt-1",
                                      "communications": [{"id": "c4"}]}]}],
    }
    ids = sorted(c.get("id") for c in sb._all_evidence(store))
    assert ids == ["c1", "c2", "c3", "c4"]


def test_injected_detection_generic_over_descriptor_class():
    store = _ticket_project()
    store["tickets"] = [{"id": "tkt-1",
                         "messages": [{"id": "m1", "source": {"injected": True}}]}]
    assert sb._has_injected_communication(store) is True


def test_injected_detection_false_on_dev_store_no_crash():
    dev = {"profession": "dev",
           "milestones": [{"id": "ms-1", "entries": [
               {"id": "e-1", "type": "task"},
               {"id": "e-2", "type": "commit", "meta": {"hash": "abc"}}]}]}
    assert sb._has_injected_communication(dev) is False
