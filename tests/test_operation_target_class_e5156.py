from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import occupation as occ
import claim_view
import deadline
import work_model


def _dev_with_operation():
    return {
        "name": "d", "profession": "dev",
        "milestones": [{"id": "ms-1", "title": "M", "status": "in_progress",
                        "entries": []}],
        "operations": [{
            "id": "op-1", "title": "Health monitoring", "label": "Health monitoring",
            "status": "open", "schedule": {"frequency": "weekdays"},
            "entries": [
                {"id": "e-1", "type": "operation_task", "status": "todo",
                 "description": "wire alert"},
                {"id": "e-2", "type": "run_record", "status": "ok",
                 "description": "ran", "batch": "b1"},
            ],
        }],
    }


def test_iter_target_records_includes_operation():
    ids = [t["id"] for t in occ.iter_target_records(_dev_with_operation())]
    assert "op-1" in ids
    assert "ms-1" in ids


def test_operation_kind_resolves():
    assert work_model.target_kind("op-1") == "operation"


def test_find_target_entry_does_not_grab_operation_task():
    data = _dev_with_operation()
    assert occ.find_target_entry(data, "e-1") is None


def test_iter_work_items_excludes_operation_tasks():
    data = _dev_with_operation()
    yielded_ids = [item.get("id") for item, _target, _arm in occ.iter_work_items(data)]
    assert "e-1" not in yielded_ids


def test_claim_view_covers_operation():
    data = _dev_with_operation()
    views = claim_view.build_claim_views(data, live_session_ids=set())
    assert "op-1" in views
    v = views["op-1"]
    assert v["target_kind"] == "operation"
    assert v["exists"] is True
    assert v["flags"]["unclaimed"] is True


def test_claim_view_still_covers_accounts():
    data = {"name": "s", "profession": "sales", "milestones": [],
            "accounts": [{"id": "acc-1", "label": "顧客A"}]}
    views = claim_view.build_claim_views(data, live_session_ids=set())
    assert "acc-1" in views
    assert views["acc-1"]["target_kind"] == "account"


def test_claim_view_covers_acquisitions():
    data = {"name": "s", "profession": "sales", "milestones": [],
            "acquisitions": [{"id": "acq-1", "label": "獲得ターゲットA"}]}
    views = claim_view.build_claim_views(data, live_session_ids=set())
    assert "acq-1" in views
    assert views["acq-1"]["target_kind"] == "acquisition"


def test_claim_target_collections_is_superset_of_the_other_two_registries():
    for data in (
        {"name": "d", "profession": "dev", "milestones": [], "operations": []},
        {"name": "s", "profession": "sales", "milestones": [], "opportunities": [],
         "accounts": [], "acquisitions": []},
    ):
        claimable = set(occ.claim_target_collections(data))
        decomposed = set(occ.TARGET_DECOMPOSITION)
        aggregatable = set(occ.target_collections(data))
        assert decomposed <= claimable, (
            f"TARGET_DECOMPOSITION {decomposed - claimable} not covered by claim "
            f"registry — a decomposed Target would drop out of the claim view")
        assert aggregatable <= claimable, (
            f"target_collections {aggregatable - claimable} not covered by claim "
            f"registry")


def test_drift_guard_covers_descriptor_collections():
    contract = {
        "kind": "contract", "label": "契約", "profession": "legal",
        "type": "single-shot", "id_prefix": "ctr-", "collection": "contracts",
        "decomposition": {"id_field": "id", "arms": []},
        "fields": [], "phases": [{"key": "drafting", "label": "起草"}],
    }
    data = {"name": "L", "profession": "legal", "milestones": [],
            "target_classes": [contract], "contracts": []}
    claimable = set(occ.claim_target_collections(data))
    assert "contracts" in claimable
    assert set(occ.target_collections(data)) <= claimable


def test_operation_has_no_deadline_and_is_filtered():
    data = _dev_with_operation()
    op = data["operations"][0]
    assert deadline.deadline_of(op) == ""
    cands = list(occ.iter_deadline_candidates(data))
    op_cands = [c for c in cands if c["target_id"] == "op-1"]
    assert op_cands and op_cands[0]["kind"] == "operation"
    assert deadline.deadline_of(op_cands[0]["item"]) == ""
