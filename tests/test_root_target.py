import copy
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import root_target
import work_model
import occupation


def _dev_project(milestones=None):
    return {
        "name": "Beacon",
        "objective": "AI 開発の進捗を透明化する",
        "summary": "直近: root-target 化に着手",
        "profession": "dev",
        "milestones": milestones if milestones is not None else [],
    }


def _ms(id_, status="todo"):
    return {"id": id_, "status": status, "label": id_, "entries": []}


def test_arm_mapping_is_phase_less_and_evidence_less():
    arms = root_target.root_target_arms()
    assert arms["kind"] == "root"
    assert arms["phase_ball"] is None
    assert arms["state_model"] is None
    assert arms["evidence_arms"] == []
    assert arms["work_item_arm"]["item_type"] == "target"
    assert arms["work_item_arm"]["via"] == "occupation.iter_target_records"
    assert arms["work_item_arm"]["arm"] is None
    assert arms["decision"]["kind"] == "completion_approval"
    assert arms["deliverable"]["kind"] == "achievement"


def test_arm_mapping_read_is_a_fresh_copy():
    a = root_target.root_target_arms()
    a["evidence_arms"].append("boom")
    a["work_item_arm"]["via"] = "tampered"
    b = root_target.root_target_arms()
    assert b["evidence_arms"] == []
    assert b["work_item_arm"]["via"] == "occupation.iter_target_records"


def test_projection_shape_matches_shared_frame():
    data = _dev_project([_ms("ms-1", "in_progress")])
    root = root_target.project_as_root_target(data)
    for key in ("id", "label", "status", "kind", "work_items_total",
                "work_items_done", "work_items_open", "profession", "arms",
                "projection", "narrative"):
        assert key in root
    assert root["work_items_open"] == root["projection"]["counts"]["open"]
    assert root["id"] == "root"
    assert root["kind"] == "root"
    assert root["label"] == "Beacon"
    assert root["profession"] == "dev"


def test_narrative_is_root_owned_not_derived():
    data = _dev_project([_ms("ms-1", "in_progress")])
    root = root_target.project_as_root_target(data)
    narrative = root["narrative"]
    assert narrative["objective"] == "AI 開発の進捗を透明化する"
    assert narrative["summary"] == "直近: root-target 化に着手"
    assert "counts" not in narrative
    assert "targets" not in narrative


def test_narrative_survives_when_all_children_removed():
    data = _dev_project([])
    root = root_target.project_as_root_target(data)
    assert root["narrative"]["objective"] == "AI 開発の進捗を透明化する"
    assert root["narrative"]["summary"] == "直近: root-target 化に着手"
    assert root["projection"]["counts"] == {"total": 0, "done": 0, "open": 0}
    assert root["projection"]["targets"] == []


def test_projection_is_synthesized_rollup_over_children():
    data = _dev_project([
        _ms("ms-1", "done"),
        _ms("ms-2", "in_progress"),
        _ms("ms-3", work_model.DONE_STATUS),
    ])
    proj = root_target.synthesized_projection(data)
    assert proj["counts"] == {"total": 3, "done": 2, "open": 1}
    assert len(proj["targets"]) == 3
    assert proj["deliverables"] == [
        {"target_class": "milestone", "kind": "feature-map", "label": "機能",
         "projector": "changelog", "ref": ""},
    ]


def test_deliverable_union_is_empty_when_no_adopted_class_declares_one():
    sales = {"name": "S", "profession": "sales", "opportunities": []}
    assert root_target.synthesized_projection(sales)["deliverables"] == []


def test_deliverable_union_present_even_with_no_children():
    proj = root_target.synthesized_projection(_dev_project([]))
    assert [(d["kind"], d["projector"]) for d in proj["deliverables"]] \
        == [("feature-map", "changelog")]


def test_top_level_counts_agree_with_projection():
    data = _dev_project([_ms("ms-1", "done"), _ms("ms-2", "in_progress")])
    root = root_target.project_as_root_target(data)
    assert root["work_items_total"] == root["projection"]["counts"]["total"]
    assert root["work_items_done"] == root["projection"]["counts"]["done"]


def test_children_counted_as_root_work_items():
    data = _dev_project([
        _ms("ms-1", "done"),
        _ms("ms-2", "in_progress"),
        _ms("ms-3", work_model.DONE_STATUS),
    ])
    root = root_target.project_as_root_target(data)
    assert root["work_items_total"] == 3
    assert root["work_items_done"] == 2


def test_cancelled_children_excluded():
    data = _dev_project([
        _ms("ms-1", "done"),
        _ms("ms-2", work_model.CANCELLED_STATUS),
    ])
    root = root_target.project_as_root_target(data)
    assert root["work_items_total"] == 1
    assert root["work_items_done"] == 1


def test_status_todo_when_no_children():
    root = root_target.project_as_root_target(_dev_project([]))
    assert root["status"] == work_model.TODO_STATUS


def test_status_active_when_children_present():
    root = root_target.project_as_root_target(
        _dev_project([_ms("ms-1", "in_progress")]))
    assert root["status"] == "active"


def test_status_active_even_when_all_children_done():
    root = root_target.project_as_root_target(
        _dev_project([_ms("ms-1", "done")]))
    assert root["status"] == "active"
    assert root["status"] != work_model.DONE_STATUS


def test_view_does_not_mutate_input():
    data = _dev_project([_ms("ms-1", "in_progress"), _ms("ms-2", "done")])
    before = copy.deepcopy(data)
    root_target.project_as_root_target(data)
    assert data == before, "project_as_root_target must not mutate the project"


def test_view_adds_no_new_records():
    data = _dev_project([_ms("ms-1")])
    keys_before = set(data.keys())
    root_target.project_as_root_target(data)
    assert set(data.keys()) == keys_before


def test_sales_project_reads_as_root_via_iter_target_records():
    data = {
        "name": "Sales Co",
        "objective": "新規顧客 10 社",
        "profession": "sales",
        "opportunities": [
            {"id": "opp-1", "status": "in_progress", "label": "A 社"},
            {"id": "opp-2", "status": "done", "label": "B 社"},
        ],
    }
    root = root_target.project_as_root_target(data)
    assert root["kind"] == "root"
    assert root["profession"] == "sales"
    assert root["work_items_total"] == 2
    assert root["work_items_done"] == 1
    assert root["status"] == "active"


def test_build_new_project_reads_back_as_root_dev():
    data = occupation.build_new_project("Proj", "大目的テキスト", "dev")
    root = root_target.project_as_root_target(data)
    assert root["kind"] == "root"
    assert root["label"] == "Proj"
    assert root["profession"] == "dev"
    assert root["narrative"]["objective"] == "大目的テキスト"
    assert root["status"] == work_model.TODO_STATUS
    assert root["projection"]["counts"] == {"total": 0, "done": 0, "open": 0}


def test_build_new_project_reads_back_as_root_sales():
    data = occupation.build_new_project("Sales Co", "受注 10 社", "sales")
    root = root_target.project_as_root_target(data)
    assert root["kind"] == "root"
    assert root["profession"] == "sales"
    assert root["narrative"]["objective"] == "受注 10 社"
    assert root["projection"]["counts"]["total"] == 0


def test_narrative_home_exists_at_birth():
    for prof in ("dev", "sales", "backoffice", "legal"):
        data = occupation.build_new_project("p", "obj", prof)
        assert "objective" in data
        assert "summary" in data
        assert data["objective"] == "obj"
        assert "adopted_target_classes" in data


def test_narrative_key_set_is_synced_across_the_import_boundary():
    assert set(root_target.root_narrative({}).keys()) \
        == set(root_target.ROOT_NARRATIVE_KEYS)
    for prof in ("dev", "sales", "backoffice", "legal"):
        data = occupation.build_new_project("p", "obj", prof)
        for key in root_target.ROOT_NARRATIVE_KEYS:
            assert key in data, f"{prof}: build_new_project must stamp {key!r}"


def test_set_root_label():
    data = {"name": "old", "milestones": []}
    root_target.set_root_label(data, "new")
    assert data["name"] == "new"


def test_set_root_archived_coerces_to_bool():
    data = {"name": "p", "milestones": []}
    root_target.set_root_archived(data, True)
    assert data["archived"] is True
    root_target.set_root_archived(data, False)
    assert data["archived"] is False
    root_target.set_root_archived(data, 1)
    assert data["archived"] is True


def test_set_root_seams_touch_only_their_field():
    data = {"name": "p", "archived": False, "milestones": [{"id": "ms-1"}]}
    root_target.set_root_label(data, "q")
    assert data["milestones"] == [{"id": "ms-1"}]
    assert data["archived"] is False


def test_scale_many_children():
    ms = [_ms(f"ms-{i}", "done" if i % 2 == 0 else "in_progress")
          for i in range(500)]
    data = _dev_project(ms)
    before = copy.deepcopy(data)
    root = root_target.project_as_root_target(data)
    assert root["work_items_total"] == 500
    assert root["work_items_done"] == 250
    assert data == before
