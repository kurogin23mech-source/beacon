import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import sales_entities as se
import deadline
import work_model


def _data_with_activity(deadline_str="2026-08-07", ball="self"):
    data = {"opportunities": [{"id": "opp-1", "phase": "初回", "activities": []}]}
    aid = se.activity_add(data, "opp-1", "8/7会食", deadline=deadline_str,
                          who_has_the_ball=ball, created_at="2026-08-01T00:00:00Z")
    return data, aid


def test_valid_activity_status_includes_cancelled():
    assert se.VALID_ACTIVITY_STATUS == {
        work_model.TODO_STATUS, work_model.DONE_STATUS, work_model.CANCELLED_STATUS}


def test_set_status_rejects_cancelled_routes_to_cancel():
    data, aid = _data_with_activity()
    try:
        se.activity_set_status(data, aid, "cancelled", reason="t")
        assert False, "should have raised"
    except ValueError as e:
        assert "activity_cancel" in str(e)


def test_set_status_still_sets_done_and_todo():
    data, aid = _data_with_activity()
    se.activity_set_status(data, aid, "done", at="2026-08-09T00:00:00Z", reason="t")
    act = se.find_activity(data, aid)[1]
    assert act["status"] == "done"
    assert act.get("meta", {}).get("done_by")


def test_activity_cancel_stamps_and_excludes_from_overdue():
    data, aid = _data_with_activity(deadline_str="2026-08-01")
    se.activity_cancel(data, aid, reason="やらないことにした")
    act = se.find_activity(data, aid)[1]
    assert act["status"] == "cancelled"
    assert act["meta"]["cancel_reason"] == "やらないことにした"
    acts = data["opportunities"][0]["activities"]
    assert deadline.overdue_work_items(acts, "2026-08-20") == []


def test_activity_update_changes_deadline_ball_description():
    data, aid = _data_with_activity()
    se.activity_update(data, aid, deadline="2026-08-15",
                       who_has_the_ball="counterpart", description="8/7会食(再調整)")
    act = se.find_activity(data, aid)[1]
    assert act["deadline"] == "2026-08-15"
    assert act["who_has_the_ball"] == "counterpart"
    assert act["description"] == "8/7会食(再調整)"


def test_activity_update_empty_is_no_change():
    data, aid = _data_with_activity(deadline_str="2026-08-07", ball="self")
    se.activity_update(data, aid, description="説明だけ変更")
    act = se.find_activity(data, aid)[1]
    assert act["deadline"] == "2026-08-07"
    assert act["who_has_the_ball"] == "self"
    assert act["description"] == "説明だけ変更"


def test_activity_update_rejects_bad_ball():
    data, aid = _data_with_activity()
    try:
        se.activity_update(data, aid, who_has_the_ball="nobody")
        assert False, "should have raised"
    except ValueError as e:
        assert "ball must be" in str(e)


def test_activity_update_unknown_id_raises():
    data, _ = _data_with_activity()
    try:
        se.activity_update(data, "act-999", deadline="2026-08-15")
        assert False, "should have raised"
    except ValueError as e:
        assert "not found" in str(e).lower()


def test_update_deadline_moves_out_of_overdue():
    data, aid = _data_with_activity(deadline_str="2026-08-05")
    acts = data["opportunities"][0]["activities"]
    assert [it["id"] for it, _ in deadline.overdue_work_items(acts, "2026-08-09")] == [aid]
    se.activity_update(data, aid, deadline="2026-08-20")
    assert deadline.overdue_work_items(acts, "2026-08-09") == []


def _sales_data():
    return {
        "profession": "sales",
        "opportunities": [
            {"id": "opp-1", "phase": "初回", "status": "open", "title": "A社商談",
             "activities": []},
        ],
    }


def test_overdue_activities_across_opps_oldest_first():
    data = _sales_data()
    se.activity_add(data, "opp-1", "8/7会食", deadline="2026-08-07",
                    who_has_the_ball="self", created_at="2026-08-01T00:00:00Z")
    se.activity_add(data, "opp-1", "相手待ち打診", deadline="2026-08-06",
                    who_has_the_ball="counterpart", created_at="2026-08-01T00:00:00Z")
    se.activity_add(data, "opp-1", "来週の資料", deadline="2026-08-25",
                    who_has_the_ball="self", created_at="2026-08-01T00:00:00Z")
    rows = se.overdue_activities(data, "2026-08-09")
    assert [r["description"] for r in rows] == ["相手待ち打診", "8/7会食"]
    assert rows[0]["opp_id"] == "opp-1"
    assert rows[0]["opp_title"] == "A社商談"
    assert rows[0]["who_has_the_ball"] == "counterpart"


def test_overdue_activities_excludes_done_and_cancelled():
    data = _sales_data()
    a1 = se.activity_add(data, "opp-1", "済んだ会食", deadline="2026-08-01",
                         created_at="2026-08-01T00:00:00Z")
    a2 = se.activity_add(data, "opp-1", "やめた打診", deadline="2026-08-01",
                         created_at="2026-08-01T00:00:00Z")
    se.activity_set_status(data, a1, "done", at="2026-08-09T00:00:00Z", reason="t")
    se.activity_cancel(data, a2, reason="不要")
    assert se.overdue_activities(data, "2026-08-20") == []


def test_overdue_activities_skips_cancelled_opportunity():
    data = _sales_data()
    se.activity_add(data, "opp-1", "会食", deadline="2026-08-01",
                    created_at="2026-08-01T00:00:00Z")
    data["opportunities"][0]["status"] = se.work_base.CANCELLED_STATUS
    assert se.overdue_activities(data, "2026-08-20") == []
