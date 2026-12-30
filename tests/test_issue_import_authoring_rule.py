import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import core
import report_primitive as rp


def make_project(**kwargs):
    base = {"name": "test", "milestones": []}
    base.update(kwargs)
    return base


def make_ms(ms_id="ms-1", title="Test MS", status="in_progress", entries=None):
    return {
        "id": ms_id, "title": title, "status": status,
        "progress": 0, "target_date": "",
        "entries": entries or [], "commits": [],
    }


def _issue_report(**payload_overrides):
    payload = {
        "number": 42, "url": "https://github.com/o/r/issues/42",
        "title": "Widget crashes on empty input", "body": "steps...",
        "date": "", "ms_id": "ms-1", "created_by": "tester",
    }
    payload.update(payload_overrides)
    return rp.make_report(kind="issue_import", actor="tester", payload=payload,
                          subject=payload.get("ms_id", ""),
                          origin_verb="issue_import")


def _fresh_registry():
    rules = rp.new_authoring_registry()
    rp.register_authoring_rule(rules, "issue_import",
                               core.issue_import_authoring_rule)
    return rules


def test_apply_report_authors_issue_task():
    ms = make_ms()
    data = make_project(milestones=[ms])
    outcome = rp.apply_report(data, _issue_report(), rules=_fresh_registry(),
                              seen={})
    assert outcome["status"] == "authored"
    assert outcome["result"]["status"] == "imported"
    assert len(ms["entries"]) == 1
    e = ms["entries"][0]
    assert e["type"] == "task"
    assert e["meta"]["issue_number"] == 42


def test_rule_matches_authoring_signature():
    ms = make_ms()
    data = make_project(milestones=[ms])
    result = core.issue_import_authoring_rule(data, _issue_report())
    assert result["status"] == "imported"
    assert result["entry_id"] == ms["entries"][0]["id"]


def test_issue_import_routes_through_seam_same_entry():
    ms_a = make_ms()
    data_a = make_project(milestones=[ms_a])
    eid = core.issue_import(
        data_a, ms_id="ms-1", number=42,
        url="https://github.com/o/r/issues/42",
        title="Widget crashes on empty input", body="steps...")
    assert isinstance(eid, str)
    assert ms_a["entries"][0]["id"] == eid

    ms_b = make_ms()
    data_b = make_project(milestones=[ms_b])
    rp.apply_report(data_b, _issue_report(), rules=_fresh_registry(), seen={})

    ea, eb = ms_a["entries"][0], ms_b["entries"][0]
    assert ea["description"] == eb["description"]
    assert ea["meta"]["issue_number"] == eb["meta"]["issue_number"]
    assert ea["meta"]["priority"] == eb["meta"]["priority"]


def test_server_authors_description_interpretation():
    ms = make_ms()
    data = make_project(milestones=[ms])
    core.issue_import_authoring_rule(
        data, _issue_report(number=7, title="Fix parser"))
    assert ms["entries"][0]["description"] == "#7: Fix parser"


def test_server_stamps_untriaged_priority():
    ms = make_ms()
    data = make_project(milestones=[ms])
    core.issue_import_authoring_rule(data, _issue_report())
    assert ms["entries"][0]["meta"]["priority"] == core.UNTRIAGED_PRIORITY


def test_titleless_issue_description_fallback():
    ms = make_ms()
    data = make_project(milestones=[ms])
    core.issue_import_authoring_rule(data, _issue_report(number=99, title=""))
    assert ms["entries"][0]["description"] == "Issue #99"


def test_body_becomes_detail_truncated():
    ms = make_ms()
    data = make_project(milestones=[ms])
    core.issue_import_authoring_rule(data, _issue_report(body="x" * 600))
    assert ms["entries"][0]["detail"] == "x" * 500
