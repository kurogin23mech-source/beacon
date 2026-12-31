from __future__ import annotations

import datetime
import os
import subprocess
import sys

import pytest

import date_window as dw
import progress_window as pw
import search


def _dev_project() -> dict:
    return {
        "project_id": "p-test",
        "name": "Test",
        "milestones": [
            {
                "id": "ms-1", "title": "古い完了済", "status": "done",
                "created_at": "", "entries": [
                    {"id": "e-1", "type": "commit", "description": "ancient",
                     "created_at": ""},
                ],
            },
            {
                "id": "ms-2", "title": "昨日動いた", "status": "in_progress",
                "created_at": "2026-01-05T00:00:00Z",
                "entries": [
                    {"id": "e-2", "type": "commit", "description": "fix a",
                     "created_at": "2026-10-14"},
                    {"id": "e-3", "type": "task", "description": "work item",
                     "created_at": "2026-05-01T00:00:00Z",
                     "done_at": "2026-10-14T09:00:00Z"},
                    {"id": "e-4", "type": "pr", "description": "old pr",
                     "created_at": "2026-06-01"},
                ],
            },
            {
                "id": "ms-3", "title": "昨日作っただけ", "status": "todo",
                "created_at": "2026-10-14T10:00:00Z", "entries": [],
            },
        ],
        "operations": [
            {
                "id": "op-1", "title": "運用", "status": "open",
                "entries": [
                    {"id": "e-9", "type": "run", "description": "daily run",
                     "created_at": "2026-10-14T22:00:00Z"},
                ],
            },
        ],
    }


def _sales_project() -> dict:
    return {
        "project_id": "p-sales", "name": "Sales", "profession": "sales",
        "opportunities": [
            {
                "id": "opp-1", "label": "A社 商談", "phase": "proposal",
                "activities": [
                    {"id": "act-1", "description": "提案書送付",
                     "created_at": "2026-10-14T03:00:00Z"},
                ],
                "communications": [],
            },
            {
                "id": "opp-2", "label": "B社 商談", "phase": "lead",
                "activities": [
                    {"id": "act-9", "description": "初回打診",
                     "created_at": "2026-02-01T03:00:00Z"},
                ],
            },
        ],
        "accounts": [], "milestones": [], "operations": [],
    }


YESTERDAY = ("2026-10-14", "2026-10-14")
ANCIENT = ("2020-01-01", "2020-01-02")


def test_absent_timestamp_is_undated_not_a_match():
    assert dw.classify("", *YESTERDAY) == dw.UNDATED
    assert dw.classify("", *ANCIENT) == dw.UNDATED
    assert dw.classify("", "", "") == dw.IN_WINDOW


def test_date_only_upper_bound_covers_the_whole_day():
    assert dw.classify("2026-10-14T10:00:00Z", "2026-10-14", "2026-10-14") \
        == dw.IN_WINDOW
    assert dw.classify("2026-10-14T23:59:59.999999Z",
                       "2026-10-14", "2026-10-14") == dw.IN_WINDOW
    assert dw.classify("2026-10-15T00:00:00Z", "2026-10-14", "2026-10-14") \
        == dw.OUT_OF_WINDOW
    assert dw.classify("2026-10-13T23:59:59Z", "2026-10-14", "2026-10-14") \
        == dw.OUT_OF_WINDOW


def test_classify_any_needs_only_one_real_stamp():
    assert dw.classify_any(["", "2026-10-14T01:00:00Z"], *YESTERDAY) \
        == dw.IN_WINDOW
    assert dw.classify_any(["", ""], *YESTERDAY) == dw.UNDATED
    assert dw.classify_any(["2026-01-01", ""], *YESTERDAY) == dw.OUT_OF_WINDOW


def test_search_excludes_undated_and_reports_how_many():
    project = _dev_project()
    ancient = search.search_project(project, [], type=["milestone"],
                                    from_date=ANCIENT[0], to_date=ANCIENT[1])
    assert ancient["total"] == 0, \
        "an undated milestone must not match a 2020 window"
    assert ancient["undated"]["excluded"] == 1
    assert ancient["undated"]["by_type"] == {"milestone": 1}

    recent = search.search_project(project, [], type=["milestone"],
                                   from_date=YESTERDAY[0], to_date=YESTERDAY[1])
    assert [r["id"] for r in ancient["results"]] != [r["id"] for r in recent["results"]] \
        or recent["total"] == 0 and ancient["total"] == 0

    unfiltered = search.search_project(project, [], type=["milestone"])
    assert unfiltered["undated"] == {"excluded": 0, "by_type": {}}
    assert unfiltered["total"] == 3


def test_search_window_covers_the_whole_end_day():
    project = {"project_id": "p", "milestones": [
        {"id": "ms-1", "title": "m", "status": "todo", "created_at": "2026-01-01",
         "entries": [{"id": "e-1", "type": "commit", "description": "x",
                      "created_at": "2026-10-14T18:30:00Z"}]}]}
    res = search.search_project(project, [], type=["commit"],
                               from_date="2026-10-14", to_date="2026-10-14")
    assert res["total"] == 1, "a timestamped commit fell outside its own day"


def test_derive_returns_the_target_that_moved_not_the_one_created():
    result = pw.derive(_dev_project(), from_date=YESTERDAY[0], to_date=YESTERDAY[1])
    ids = [t["target_id"] for t in result["targets"]]
    assert "ms-2" in ids, "the Target that took commits yesterday must be returned"
    assert "ms-3" not in ids, (
        "a Target created in the window with nothing attached is not progress "
        "(受入条件 1: the Target's own creation date is not evidence)")
    assert "ms-1" not in ids, "a long-finished Target must not be returned"


def test_derive_counts_each_in_window_moment_of_a_record():
    result = pw.derive(_dev_project(), from_date=YESTERDAY[0], to_date=YESTERDAY[1])
    ms2 = next(t for t in result["targets"] if t["target_id"] == "ms-2")
    assert ms2["evidence_by_kind"] == {"commit": 1, "task": 1}, \
        "the out-of-window PR must not count; the done-yesterday task must"
    task = next(e for e in ms2["evidence"] if e["kind"] == "task")
    assert task["at"] == "2026-10-14T09:00:00Z"


def test_derive_returns_nothing_for_an_unrelated_period():
    result = pw.derive(_dev_project(), from_date=ANCIENT[0], to_date=ANCIENT[1])
    assert result["targets"] == []
    assert result["moved"] is False
    assert result["target_count"] == 0


def test_derive_reports_records_it_could_not_judge():
    result = pw.derive(_dev_project(), from_date=ANCIENT[0], to_date=ANCIENT[1])
    assert result["undated"]["count"] == 1
    assert result["undated"]["by_kind"] == {"commit": 1}


def test_derive_sees_an_operation_whose_arms_are_undeclared():
    result = pw.derive(_dev_project(), from_date=YESTERDAY[0], to_date=YESTERDAY[1])
    ids = [t["target_id"] for t in result["targets"]]
    assert "op-1" in ids, "the Operation's daily run is evidence it moved"


def test_derive_reaches_evidence_nested_two_levels_deep():
    project = {"project_id": "p", "milestones": [{
        "id": "ms-1", "title": "m", "status": "in_progress",
        "created_at": "2026-01-01T00:00:00Z",
        "entries": [{
            "id": "e-pr", "type": "pr", "description": "the PR",
            "created_at": "2026-06-01",
            "entries": [{
                "id": "e-nested", "type": "commit",
                "description": "commit nested under the PR",
                "created_at": "2026-10-14",
            }],
        }],
    }]}
    result = pw.derive(project, from_date=YESTERDAY[0], to_date=YESTERDAY[1])
    assert result["target_count"] == 1, \
        "a commit nested under a PR is still the Target's movement"
    t = result["targets"][0]
    assert [e["id"] for e in t["evidence"]] == ["e-nested"], \
        "the nested commit must be reached; the out-of-window PR must not count"


def test_derive_reaches_evidence_three_levels_deep():
    project = {"project_id": "p", "milestones": [{
        "id": "ms-1", "title": "m", "status": "in_progress",
        "created_at": "2026-01-01T00:00:00Z",
        "entries": [{"id": "l1", "type": "pr", "description": "l1",
                     "created_at": "2026-06-01",
                     "entries": [{"id": "l2", "type": "save", "description": "l2",
                                  "created_at": "2026-06-02",
                                  "entries": [{"id": "l3", "type": "commit",
                                               "description": "deep",
                                               "created_at": "2026-10-14"}]}]}],
    }]}
    result = pw.derive(project, from_date=YESTERDAY[0], to_date=YESTERDAY[1])
    assert [e["id"] for e in result["targets"][0]["evidence"]] == ["l3"]


def test_derive_is_occupation_generic_without_naming_an_arm():
    result = pw.derive(_sales_project(), from_date=YESTERDAY[0], to_date=YESTERDAY[1])
    ids = [t["target_id"] for t in result["targets"]]
    assert ids == ["opp-1"], f"expected only the moved opportunity, got {ids}"


def test_progress_window_hardcodes_no_arm_or_collection_name():
    import ast
    import capability_ledger as cl

    src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "lib", "progress_window.py")
    tree = ast.parse(open(src, encoding="utf-8").read())
    concretes = set(cl.PROFESSION_CONCRETE_ARMS) | set(cl.PROFESSION_CONCRETE_COLLECTIONS)
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and node.value in concretes:
            hits.append(node.value)
    assert hits == [], (
        f"lib/progress_window.py names profession concretes in code: {hits}. "
        "Read arms through occupation.target_decomposition instead.")


def test_derive_attributes_a_decision_through_its_work_item():
    project = _dev_project()
    decisions = [
        {"decision_id": "dec-1", "what": "採用", "created_at": "2026-10-14T12:00:00Z",
         "related": {"task_id": "e-3"}},
        {"decision_id": "dec-2", "what": "却下", "created_at": "2026-10-14T12:00:00Z",
         "related": {"target_id": "ms-2"}},
        {"decision_id": "dec-3", "what": "無関係", "created_at": "2026-01-01T00:00:00Z",
         "related": {"target_id": "ms-2"}},
    ]
    result = pw.derive(project, from_date=YESTERDAY[0], to_date=YESTERDAY[1],
                       decisions=decisions)
    ms2 = next(t for t in result["targets"] if t["target_id"] == "ms-2")
    assert ms2["evidence_by_kind"].get("decision") == 2


def test_derive_says_which_sources_it_did_not_consult():
    looked = pw.derive(_dev_project(), from_date=YESTERDAY[0],
                       to_date=YESTERDAY[1], documents=[], decisions=[])
    assert looked["sources_unavailable"] == []
    assert set(looked["sources_consulted"]) == {
        "entry", "document", "decision", "shipping"}

    blind = pw.derive(_dev_project(), from_date=YESTERDAY[0], to_date=YESTERDAY[1])
    assert blind["sources_unavailable"] == ["document", "decision"]


def test_derive_caps_evidence_rows_without_understating_the_count():
    project = {"project_id": "p", "milestones": [{
        "id": "ms-1", "title": "m", "status": "todo", "created_at": "2026-01-01",
        "entries": [{"id": f"e-{i}", "type": "commit", "description": f"c{i}",
                     "created_at": "2026-10-14"} for i in range(10)]}]}
    result = pw.derive(project, from_date=YESTERDAY[0], to_date=YESTERDAY[1],
                       evidence_limit=3)
    t = result["targets"][0]
    assert len(t["evidence"]) == 3
    assert t["evidence_count"] == 10, "a capped list must not lower the count"


def _shipping_project() -> dict:
    return {
        "project_id": "p-ship", "name": "Ship",
        "milestones": [
            {"id": "ms-1", "title": "carried", "status": "observing",
             "created_at": "2026-01-01T00:00:00Z", "entries": []},
            {"id": "ms-2", "title": "untouched", "status": "todo",
             "created_at": "2026-01-01T00:00:00Z", "entries": []},
        ],
        "pushes": [
            {"id": "push-1", "summary": "pushed the fix", "ms_id": "ms-1",
             "pushed_at": "2026-10-14T09:00:00Z"},
            {"id": "push-2", "summary": "no target named", "ms_id": "",
             "pushed_at": "2026-10-14T10:00:00Z"},
        ],
        "deployments": [
            {"id": "deploy-1", "description": "shipped to production",
             "milestones": ["ms-1", "ms-2"], "date": "2026-10-14T11:00:00Z"},
            {"id": "deploy-2", "description": "hotfix, target unknown",
             "milestones": [], "date": "2026-10-14T12:00:00Z"},
        ],
        "releases": [
            {"id": "rel-1", "semver": "v1.2.3", "description": "cut v1.2.3",
             "deploy_ids": ["deploy-1"], "date": "2026-10-14T13:00:00Z"},
        ],
    }


def test_a_day_whose_only_story_is_shipping_counts_as_moved():
    project = _shipping_project()
    for m in project["milestones"]:
        m["entries"] = []
    result = pw.derive(project, from_date=YESTERDAY[0], to_date=YESTERDAY[1])
    assert result["moved"] is True, \
        "a day that shipped to production must not read as 'nothing happened'"
    assert result["evidence_count"] > 0


def test_shipping_is_attributed_to_every_target_it_names():
    result = pw.derive(_shipping_project(), from_date=YESTERDAY[0],
                       to_date=YESTERDAY[1], evidence_limit=0)
    by_target = {t["target_id"]: t["evidence_by_kind"] for t in result["targets"]}
    assert by_target["ms-1"].get("push") == 1
    assert by_target["ms-1"].get("deploy") == 1
    assert by_target["ms-2"].get("deploy") == 1, \
        "the second Target the deploy named must receive it too"
    assert by_target["ms-1"].get("release") == 1


def test_unattributed_shipping_is_reported_not_dropped_or_guessed():
    result = pw.derive(_shipping_project(), from_date=YESTERDAY[0],
                       to_date=YESTERDAY[1], evidence_limit=0)
    unattr = result["unattributed"]
    assert unattr["count"] == 2, "the push and deploy naming nothing"
    assert unattr["by_kind"] == {"deploy": 1, "push": 1}
    ids = {r["id"] for r in unattr["evidence"]}
    assert ids == {"push-2", "deploy-2"}

    for t in result["targets"]:
        assert "push-2" not in {e["id"] for e in t["evidence"]}
        assert "deploy-2" not in {e["id"] for e in t["evidence"]}


def test_shipping_outside_the_window_does_not_count():
    project = _shipping_project()
    result = pw.derive(project, from_date=ANCIENT[0], to_date=ANCIENT[1])
    assert result["moved"] is False
    assert result["unattributed"]["count"] == 0


def test_the_two_deploy_collection_spellings_are_not_counted_twice():
    project = _shipping_project()
    project["deploys"] = list(project["deployments"])
    result = pw.derive(project, from_date=YESTERDAY[0], to_date=YESTERDAY[1],
                       evidence_limit=0)
    ms1 = next(t for t in result["targets"] if t["target_id"] == "ms-1")
    assert ms1["evidence_by_kind"]["deploy"] == 1, \
        "a project carrying both spellings must not double-count the deploy"
    assert result["unattributed"]["by_kind"]["deploy"] == 1


def test_a_colliding_unrelated_field_is_not_read_as_attribution():
    project = {
        "project_id": "p", "name": "P",
        "milestones": [{"id": "ms-7", "title": "m", "status": "todo",
                        "created_at": "2026-01-01T00:00:00Z", "entries": []}],
        "pushes": [{"id": "push-1", "summary": "ms-7",
                    "pushed_by": "ms-7",
                    "branch": "ms-7",
                    "pushed_at": "2026-10-14T09:00:00Z"}],
    }
    result = pw.derive(project, from_date=YESTERDAY[0], to_date=YESTERDAY[1],
                       evidence_limit=0)
    assert result["target_count"] == 0, \
        "an author name / branch / free text equal to a Target id is not attribution"
    assert result["unattributed"]["count"] == 1, \
        "it is still a shipping record, so it belongs in unattributed"
    assert result["moved"] is True


def test_id_less_records_are_not_counted_twice_across_spellings():
    dep = {"description": "shipped", "milestones": ["ms-7"],
           "date": "2026-10-14T11:00:00Z"}
    project = {
        "project_id": "p", "name": "P",
        "milestones": [{"id": "ms-7", "title": "m", "status": "todo",
                        "created_at": "2026-01-01T00:00:00Z", "entries": []}],
        "deployments": [dict(dep)], "deploys": [dict(dep)],
    }
    result = pw.derive(project, from_date=YESTERDAY[0], to_date=YESTERDAY[1],
                       evidence_limit=0)
    ms7 = next(t for t in result["targets"] if t["target_id"] == "ms-7")
    assert ms7["evidence_by_kind"]["deploy"] == 1, \
        "the same id-less deploy under both spellings is one deploy"


def test_evidence_count_says_which_things_it_counts():
    project = _shipping_project()
    result = pw.derive(project, from_date=YESTERDAY[0], to_date=YESTERDAY[1],
                       evidence_limit=0)
    attributed = sum(t["evidence_count"] for t in result["targets"])
    assert result["attributed_evidence_count"] == attributed
    assert result["evidence_count"] == attributed + result["unattributed"]["count"]


def test_a_project_that_moved_only_by_shipping_is_listed_in_the_fold():
    project = _shipping_project()
    for m in project["milestones"]:
        m["entries"] = []
    project["pushes"] = []
    project["releases"] = []
    project["deployments"] = [
        {"id": "deploy-9", "description": "production, target unknown",
         "milestones": [], "date": "2026-10-14T12:00:00Z"}]
    result = pw.derive(project, from_date=YESTERDAY[0], to_date=YESTERDAY[1])
    assert result["target_count"] == 0 and result["moved"] is True

    out = pw.aggregate([{"project_id": "p-ship", "name": "Ship",
                         "result": result}],
                       from_date=YESTERDAY[0], to_date=YESTERDAY[1])
    assert [p["project_id"] for p in out["projects"]] == ["p-ship"], \
        "a project that moved only by shipping must still be listed"
    assert out["projects"][0]["target_count"] == 0
    assert out["projects"][0]["unattributed_count"] == 1
    assert out["unattributed"]["count"] == 1


def test_aggregate_drops_non_movers_but_keeps_unreadable_projects():
    moved = pw.derive(_dev_project(), from_date=YESTERDAY[0], to_date=YESTERDAY[1])
    still = pw.derive(_dev_project(), from_date=ANCIENT[0], to_date=ANCIENT[1])
    out = pw.aggregate([
        {"project_id": "p-moved", "name": "Moved", "result": moved},
        {"project_id": "p-still", "name": "Still", "result": still},
        {"project_id": "p-broken", "name": "Broken", "error": "API error 403"},
    ], from_date=YESTERDAY[0], to_date=YESTERDAY[1])

    assert [p["project_id"] for p in out["projects"]] == ["p-moved"]
    assert out["project_count"] == 1
    assert [u["project_id"] for u in out["unavailable"]] == ["p-broken"]
    assert "403" in out["unavailable"][0]["error"]


def test_aggregate_zero_movers_is_not_an_error():
    out = pw.aggregate([], from_date=YESTERDAY[0], to_date=YESTERDAY[1])
    assert out["projects"] == []
    assert out["project_count"] == 0
    assert out["unavailable"] == []


def test_aggregate_orders_projects_by_most_recent_movement():
    def _res(at):
        return {"moved": True, "target_count": 1, "evidence_count": 1,
                "last_evidence_at": at, "targets": [
                    {"target_id": "ms-1", "target_kind": "milestone",
                     "label": "l", "status": "todo", "evidence_count": 1,
                     "last_evidence_at": at}]}
    out = pw.aggregate([
        {"project_id": "old", "name": "old", "result": _res("2026-10-14T01:00:00Z")},
        {"project_id": "new", "name": "new", "result": _res("2026-10-14T20:00:00Z")},
    ])
    assert [p["project_id"] for p in out["projects"]] == ["new", "old"]


def test_aggregate_carries_the_caveats_of_projects_it_dropped():
    blind_still = pw.derive(_dev_project(), from_date=ANCIENT[0],
                            to_date=ANCIENT[1], documents=[], decisions=None)
    assert blind_still["moved"] is False
    assert blind_still["sources_unavailable"] == ["decision"]

    out = pw.aggregate([
        {"project_id": "p-still", "name": "Still", "result": blind_still},
    ], from_date=ANCIENT[0], to_date=ANCIENT[1])

    assert out["projects"] == [], "it still must not be listed as a mover"
    assert out["sources_unavailable"] == ["decision"], (
        "the dropped project's unread evidence source vanished from the "
        "cross-project answer")
    assert out["undated"]["count"] == blind_still["undated"]["count"] > 0, \
        "the dropped project's unjudgeable records vanished from the total"


def test_aggregate_reports_no_caveats_when_everything_was_readable():
    clean = pw.derive(_dev_project(), from_date="2026-10-14", to_date="2026-10-14",
                      documents=[], decisions=[])
    project = {"project_id": "p", "milestones": [{
        "id": "ms-1", "title": "m", "status": "todo",
        "created_at": "2026-01-01T00:00:00Z",
        "entries": [{"id": "e-1", "type": "commit", "description": "x",
                     "created_at": "2026-10-14"}]}]}
    spotless = pw.derive(project, from_date="2026-10-14", to_date="2026-10-14",
                         documents=[], decisions=[])
    out = pw.aggregate([
        {"project_id": "p", "name": "P", "result": spotless},
    ], from_date="2026-10-14", to_date="2026-10-14")
    assert out["sources_unavailable"] == []
    assert out["undated"]["count"] == 0
    assert clean["sources_unavailable"] == []


@pytest.mark.parametrize("spec,expected", [
    ("today", ("2026-10-15", "2026-10-15")),
    ("yesterday", ("2026-10-14", "2026-10-14")),
    ("昨日", ("2026-10-14", "2026-10-14")),
    ("3d", ("2026-10-13", "2026-10-15")),
    ("this-week", ("2026-10-12", "2026-10-15")),
    ("last-week", ("2026-10-05", "2026-10-11")),
    ("this-month", ("2026-10-01", "2026-10-15")),
    ("2026-09-30", ("2026-09-30", "2026-09-30")),
    ("2026-09-01..2026-09-30", ("2026-09-01", "2026-09-30")),
])
def test_parse_since_accepts_natural_periods(spec, expected):
    assert dw.parse_since(spec, today=datetime.date(2026, 10, 15)) == expected


@pytest.mark.parametrize("bad", ["", "lastweek", "3x", "0d",
                                  "2026-13-99..2026-01-01",
                                  "2026-10-10..2026-10-01"])
def test_parse_since_refuses_rather_than_substituting_a_window(bad):
    with pytest.raises(ValueError):
        dw.parse_since(bad, today=datetime.date(2026, 10, 15))


def test_inversion_harness_is_wired():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    script = os.path.join(root, "scripts", "invert-ms184-guards.py")
    assert os.path.isfile(script), f"missing inversion harness: {script}"
    proc = subprocess.run([sys.executable, script],
                          cwd=root, capture_output=True, text=True, timeout=900)
    assert proc.returncode == 0, (
        "inversion harness reports a fix that can be reverted without any test "
        f"going red:\n{proc.stdout[-4000:]}\n{proc.stderr[-2000:]}")
