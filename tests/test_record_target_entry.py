import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import occupation


def _dev(active=True):
    ms = {"id": "ms-1", "status": "in_progress" if active else "todo",
          "label": "MVP", "entries": []}
    return {"profession": "dev", "milestones": [ms]}


def test_empty_target_records_onto_active_milestone():
    data = _dev()
    rec = occupation.record_target_entry(data, "", description="doc add: x",
                                         source="auto", date="2026-08-02",
                                         revision_id="d1")
    assert rec["recorded"] is True
    assert rec["target"] == "ms-1"
    assert len(data["milestones"][0]["entries"]) == 1


def test_explicit_milestone_records_onto_that_milestone():
    data = {"profession": "dev", "milestones": [
        {"id": "ms-1", "status": "done", "label": "A", "entries": []},
        {"id": "ms-2", "status": "todo", "label": "B", "entries": []}]}
    rec = occupation.record_target_entry(data, "ms-2", description="x",
                                         source="auto", date="2026-08-02")
    assert rec["recorded"] is True and rec["target"] == "ms-2"
    assert len(data["milestones"][1]["entries"]) == 1


def test_operation_records_onto_operation_entries():
    data = {"profession": "dev", "milestones": [],
            "operations": [{"id": "op-1", "entries": []}]}
    rec = occupation.record_target_entry(data, "op-1", description="x",
                                         source="auto", date="2026-08-02")
    assert rec["recorded"] is True
    assert len(data["operations"][0]["entries"]) == 1


def test_empty_target_no_milestone_is_noop_not_error():
    data = {"profession": "sales", "milestones": [], "opportunities": []}
    rec = occupation.record_target_entry(data, "", description="doc add: x",
                                         source="auto", date="2026-08-02")
    assert rec["recorded"] is False
    assert rec["reason"] == "no-milestone"


def test_sales_target_is_noop():
    data = {"profession": "sales", "milestones": [],
            "opportunities": [{"id": "opp-1", "label": "X"}]}
    rec = occupation.record_target_entry(data, "opp-1", description="x",
                                         source="auto", date="2026-08-02")
    assert rec["recorded"] is False
    assert rec["reason"] == "opportunity-no-changelog"


def test_unknown_prefix_target_never_records_onto_active_milestone():
    data = _dev()
    rec = occupation.record_target_entry(data, "ct-9", description="x",
                                         source="auto", date="2026-08-02")
    assert rec["recorded"] is False
    assert rec["reason"] == "unknown-no-changelog"
    assert data["milestones"][0]["entries"] == []


def test_trek_target_is_noop():
    data = _dev()
    rec = occupation.record_target_entry(data, "tk-abc", description="x",
                                         source="auto", date="2026-08-02")
    assert rec["recorded"] is False
    assert data["milestones"][0]["entries"] == []


def test_bad_explicit_milestone_id_raises():
    data = _dev()
    import pytest
    with pytest.raises(ValueError):
        occupation.record_target_entry(data, "ms-999", description="x",
                                       source="auto", date="2026-08-02")


def test_is_valid_link_target_hard_validates_sales_and_is_lenient_for_dev():
    data = {"profession": "sales",
            "accounts": [{"id": "acc-1"}],
            "opportunities": [{"id": "opp-1"}],
            "acquisitions": [{"id": "acq-1"}]}
    assert occupation.is_valid_link_target(data, "acc-1") is True
    assert occupation.is_valid_link_target(data, "acc-9") is False
    assert occupation.is_valid_link_target(data, "opp-1") is True
    assert occupation.is_valid_link_target(data, "acq-9") is False
    assert occupation.is_valid_link_target(data, "ms-5") is True
    assert occupation.is_valid_link_target(data, "tk-abc") is True
    assert occupation.is_valid_link_target(data, "ct-9") is True
    assert occupation.is_valid_link_target(data, "") is True


def test_hard_validated_collection_keys_are_known_target_kinds():
    import work_model
    known_kinds = set(work_model._TARGET_PREFIX_KIND.values())
    for kind in occupation._HARD_VALIDATED_COLLECTION:
        assert kind in known_kinds, f"{kind} not a known target kind"
