import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import occupation
import target_engine as te


UNDERTAKING = {
    "kind": "undertaking",
    "label": "やること",
    "type": "single-shot",
    "id_prefix": "ut-",
    "collection": "undertakings",
    "decomposition": {"id_field": "id", "arms": ["work_items", "evidence"]},
    "fields": [],
    "phases": [{"key": "started", "label": "着手"},
               {"key": "enough", "label": "十分やった", "terminal": True}],
}


def _adopting_release(profession):
    base = {"name": "p", "profession": profession,
            "adopted_target_classes": ["release"]}
    base.setdefault("milestones", [])
    return base


def _operate_release(data):
    desc = occupation.effective_get_descriptor(data, "release")
    assert desc is not None, "adopted catalog class must resolve to a descriptor"
    occupation.assert_target_class_owned(data, "release")
    rec = te.create_target(data, desc, label="v1", actor="claude")
    assert rec["phase"] == "draft"
    te.advance_target(data, desc, rec["id"], actor="claude")
    assert rec["phase"] == "published"
    return [t["id"] for t in occupation.project_targets(data)]


def test_dev_adopting_release_can_operate_and_enumerate_it():
    dev = _adopting_release("dev")
    assert "release" in occupation.owned_target_classes(dev)
    assert "rel-1" in _operate_release(dev)


def test_non_dev_adopting_release_can_operate_and_enumerate_it():
    legal = _adopting_release("legal")
    assert "release" in occupation.owned_target_classes(legal)
    assert "rel-1" in _operate_release(legal)


def test_same_catalog_class_two_professions_are_independent():
    dev, legal = _adopting_release("dev"), _adopting_release("legal")
    _operate_release(dev)
    _operate_release(legal)
    assert dev["release_targets"][0]["id"] == "rel-1"
    assert legal["release_targets"][0]["id"] == "rel-1"
    assert dev is not legal and dev["release_targets"] is not legal["release_targets"]


def test_a_legal_project_that_did_not_adopt_release_does_not_own_it():
    legal = {"name": "p", "profession": "legal", "milestones": [],
             "adopted_target_classes": []}
    assert "release" not in occupation.owned_target_classes(legal)


def test_operating_release_without_adopting_it_is_refused():
    legal = {"name": "p", "profession": "legal", "milestones": [],
             "adopted_target_classes": []}
    with pytest.raises(occupation.TargetClassProfessionError):
        occupation.assert_target_class_owned(legal, "release")


def test_legal_project_declaring_undertaking_beyond_its_empty_default():
    legal = {"name": "p", "profession": "legal", "milestones": [],
             "adopted_target_classes": [], "target_classes": [dict(UNDERTAKING)]}
    assert "undertaking" in occupation.owned_target_classes(legal)

    occupation.assert_target_class_owned(legal, "undertaking")
    rec = te.create_target(legal, UNDERTAKING, label="掃除", actor="claude")
    te.advance_target(legal, UNDERTAKING, rec["id"], actor="claude")
    assert rec["phase"] == "enough"
    assert rec["id"] in [t["id"] for t in occupation.project_targets(legal)]


def test_a_project_can_carry_both_an_adopted_and_a_declared_class():
    legal = {"name": "p", "profession": "legal", "milestones": [],
             "adopted_target_classes": ["release"],
             "target_classes": [dict(UNDERTAKING)]}
    owned = occupation.owned_target_classes(legal)
    assert "release" in owned and "undertaking" in owned
