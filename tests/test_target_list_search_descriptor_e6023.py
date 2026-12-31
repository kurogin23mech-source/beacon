import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import retro_query

OPPORTUNITY = {
    "kind": "opportunity", "label": "商談", "profession": "sales",
    "type": "single-shot", "id_prefix": "opp-", "collection": "opportunities",
    "decomposition": {"id_field": "id", "arms": ["activities"]},
    "phases": [{"key": "lead", "label": "リード"},
               {"key": "won", "label": "受注", "terminal": True}],
}


def _project():
    return {
        "name": "t", "milestones": [], "operations": [],
        "target_classes": [OPPORTUNITY],
        "opportunities": [{
            "id": "opp-1", "status": "lead",
            "entries": [
                {"id": "e-900", "type": "activity",
                 "meta": {"source": "human", "actor": {"machine": "m1"}}},
            ],
        }],
    }


def test_meta_index_covers_descriptor_class_entries():
    idx = retro_query._build_meta_index(_project())
    assert "e-900" in idx, (
        "opportunity's activity entry meta was not indexed — the meta index did "
        "not enumerate the descriptor class")
    assert idx["e-900"].get("source") == "human"


def test_entry_claimant_stays_milestone_scoped():
    project = {
        "name": "t", "milestones": [
            {"id": "ms-1", "status": "in_progress", "claim_holder": "alice",
             "entries": []},
        ],
        "operations": [], "target_classes": [OPPORTUNITY],
        "opportunities": [
            {"id": "opp-1", "status": "lead", "claim_holder": "bob", "entries": []},
        ],
    }
    ms_result = {"id": "e-1", "ms_id": "ms-1"}
    assert retro_query._entry_claimant(ms_result, {}, project) == "alice"
    opp_result = {"id": "e-2", "ms_id": ""}
    assert retro_query._entry_claimant(opp_result, {}, project) == ""


def test_meta_index_still_covers_milestones_and_operations():
    project = {
        "name": "t",
        "milestones": [{"id": "ms-1", "status": "in_progress",
                        "entries": [{"id": "e-1", "type": "commit",
                                     "meta": {"source": "human"}}]}],
        "operations": [{"id": "op-1", "status": "open",
                        "entries": [{"id": "e-2", "type": "run_record",
                                     "meta": {"source": "auto-op"}}]}],
    }
    idx = retro_query._build_meta_index(project)
    assert "e-1" in idx and "e-2" in idx
