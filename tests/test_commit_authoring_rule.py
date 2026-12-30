import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import core
import report_primitive as rp


def make_project(**kwargs):
    base = {"name": "test", "milestones": []}
    base.update(kwargs)
    return base


def make_ms(ms_id="ms-1", title="Test MS", status="in_progress", progress=0,
            entries=None):
    return {
        "id": ms_id, "title": title, "status": status,
        "progress": progress, "target_date": "",
        "entries": entries or [], "commits": [],
    }


def make_task(eid="e-1", desc="task1"):
    return {
        "id": eid, "type": "task", "description": desc,
        "status": "todo", "date": "2026-05-11",
        "created_at": "2026-05-11", "done_at": None, "meta": {},
    }


def _commit_report(**payload_overrides):
    payload = {
        "hash": "abc1234", "message": "Fix bug", "date": "2026-05-11",
        "summary": "", "progress": "", "behavior": "",
        "resolves": "", "resolves_explicit": False,
        "ms_id": "ms-1", "actor": {}, "author": {},
    }
    payload.update(payload_overrides)
    return rp.make_report(kind="commit", actor="tester", payload=payload,
                          subject=payload.get("ms_id", ""), origin_verb="log")


def _fresh_registry():
    rules = rp.new_authoring_registry()
    rp.register_authoring_rule(rules, "commit", core.commit_authoring_rule)
    return rules


def test_apply_report_authors_commit_entry():
    ms = make_ms()
    data = make_project(milestones=[ms])
    outcome = rp.apply_report(data, _commit_report(), rules=_fresh_registry(),
                              seen={})
    assert outcome["status"] == "authored"
    assert outcome["result"]["status"] == "logged"
    assert len(ms["entries"]) == 1
    assert ms["entries"][0]["type"] == "commit"
    assert ms["entries"][0]["meta"]["hash"] == "abc1234"


def test_rule_matches_authoring_signature():
    ms = make_ms()
    data = make_project(milestones=[ms])
    result = core.commit_authoring_rule(data, _commit_report())
    assert result["status"] == "logged"
    assert result["milestone"] == "ms-1"


def test_log_commit_routes_through_seam_same_result():
    ms_a = make_ms(entries=[make_task(desc="Fix authentication bug")])
    data_a = make_project(milestones=[ms_a])
    result_a = core.log_commit(
        data_a, ms_id="ms-1", commit_hash="abc1234",
        message="Fix authentication", date="2026-05-11",
    )

    ms_b = make_ms(entries=[make_task(desc="Fix authentication bug")])
    data_b = make_project(milestones=[ms_b])
    outcome_b = rp.apply_report(
        data_b,
        _commit_report(hash="abc1234", message="Fix authentication"),
        rules=_fresh_registry(), seen={},
    )
    result_b = outcome_b["result"]

    assert result_a == result_b
    assert ms_a["entries"][0].get("entries", [])[0]["meta"]["hash"] == "abc1234"
    assert ms_b["entries"][0].get("entries", [])[0]["meta"]["hash"] == "abc1234"


def test_server_authors_task_resolution_from_raw_text():
    ms = make_ms(entries=[make_task(eid="e-7", desc="Fix authentication bug")])
    data = make_project(milestones=[ms])
    result = core.commit_authoring_rule(
        data, _commit_report(hash="def5678", message="Fix authentication"))
    assert result["matched_task"] == "e-7"
    assert len(ms["entries"][0].get("entries", [])) == 1


def test_explicit_resolves_is_honoured_as_reported_decision():
    t1 = make_task(eid="e-1", desc="Fix authentication login flow")
    t2 = make_task(eid="e-2", desc="Refactor database layer")
    ms = make_ms(entries=[t1, t2])
    data = make_project(milestones=[ms])
    result = core.commit_authoring_rule(
        data,
        _commit_report(hash="abc1234", message="Fix authentication",
                       resolves="e-2", resolves_explicit=True),
    )
    assert result["matched_task"] == "e-2"
    assert len(t2.get("entries", [])) == 1
    assert len(t1.get("entries", [])) == 0


def test_in_ledger_hash_dedup_is_authoritative():
    existing = {
        "id": "e-9", "type": "commit", "description": "prior",
        "status": "done", "meta": {"hash": "abc1234", "message": "prior"},
    }
    ms = make_ms(entries=[existing])
    data = make_project(milestones=[ms])
    outcome = rp.apply_report(data, _commit_report(hash="abc1234"),
                              rules=_fresh_registry(), seen={})
    assert outcome["result"]["status"] == "duplicate"
    assert len(ms["entries"]) == 1


def test_report_key_dedup_prevents_double_author_on_replay():
    ms = make_ms()
    data = make_project(milestones=[ms])
    rules, seen = _fresh_registry(), {}
    report = _commit_report(hash="feed777")
    first = rp.apply_report(data, report, rules=rules, seen=seen)
    second = rp.apply_report(data, report, rules=rules, seen=seen)
    assert first["status"] == "authored"
    assert second["status"] == "duplicate"
    assert len(ms["entries"]) == 1


def test_progress_is_client_reported_not_derived():
    ms = make_ms(progress=10)
    data = make_project(milestones=[ms])
    core.commit_authoring_rule(data, _commit_report(hash="a1", progress="30"))
    assert ms["progress"] == 30

    ms2 = make_ms(progress=42)
    data2 = make_project(milestones=[ms2])
    core.commit_authoring_rule(data2, _commit_report(hash="a2", progress=""))
    assert ms2["progress"] == 42
