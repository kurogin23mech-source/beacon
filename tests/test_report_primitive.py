import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import report_primitive as rp


def test_make_report_defaults_and_mode():
    r = rp.make_report(kind="commit", actor="alice",
                       payload={"hash": "abc123", "message": "feat: x"})
    assert r["mode"] == rp.REPORT
    assert r["kind"] == "commit"
    assert r["actor"] == "alice"
    assert r["payload"] == {"hash": "abc123", "message": "feat: x"}
    for k in ("subject", "evidence", "occurred_at", "origin_verb", "session_id",
              "source", "idempotency_key"):
        assert k in r


def test_make_report_envelope_shape_matches_schema():
    r = rp.make_report(kind="commit", actor="a", payload={"hash": "x"})
    assert set(r) == set(rp.REPORT_SCHEMA) | {"mode"}


def test_make_report_requires_kind_and_actor():
    with pytest.raises(ValueError):
        rp.make_report(kind="", actor="alice", payload={})
    with pytest.raises(ValueError):
        rp.make_report(kind="commit", actor="  ", payload={})


def test_make_report_copies_payload_and_evidence():
    payload = {"hash": "a"}
    evidence = ["a"]
    r = rp.make_report(kind="commit", actor="a", payload=payload, evidence=evidence)
    payload["hash"] = "MUTATED"
    evidence.append("b")
    assert r["payload"] == {"hash": "a"}
    assert r["evidence"] == ["a"]


def test_make_request_requires_action_and_actor():
    q = rp.make_request(action="pr_merge", actor="alice", subject="e-1")
    assert q["mode"] == rp.REQUEST
    assert q["action"] == "pr_merge"
    with pytest.raises(ValueError):
        rp.make_request(action="", actor="alice")


def test_describe_schema_is_isolated_copy():
    s = rp.describe_report_schema()
    s["kind"]["required"] = False
    assert rp.REPORT_SCHEMA["kind"]["required"] is True


def test_report_schema_declares_required_core_fields():
    s = rp.describe_report_schema()
    assert s["kind"]["required"] and s["actor"]["required"] and s["payload"]["required"]
    assert not s["subject"]["required"]


def test_validate_report_ok():
    r = rp.make_report(kind="commit", actor="a", payload={"hash": "x"})
    assert rp.validate_report(r) == []


def test_validate_report_missing_required():
    problems = rp.validate_report({"kind": "commit"})
    assert any("actor" in p for p in problems)
    assert any("payload" in p for p in problems)


def test_validate_report_type_mismatch():
    r = {"kind": "commit", "actor": "a", "payload": "not-a-dict"}
    problems = rp.validate_report(r)
    assert any("payload" in p and "object" in p for p in problems)


def test_validate_report_tolerates_extra_keys():
    r = rp.make_report(kind="commit", actor="a", payload={"hash": "x"})
    r["future_field"] = "ignored"
    assert rp.validate_report(r) == []


def test_validate_report_empty_payload_is_present():
    r = rp.make_report(kind="ping", actor="a", subject="ms-1", payload={})
    assert rp.validate_report(r) == []


def test_report_key_explicit():
    r = rp.make_report(kind="commit", actor="a", payload={"hash": "x"},
                       idempotency_key="commit-abc")
    assert rp.report_key(r) == "commit-abc"


def test_report_key_derived_is_stable_and_order_independent():
    r1 = rp.make_report(kind="commit", actor="a", subject="ms-1",
                        payload={"hash": "x", "message": "m"})
    r2 = rp.make_report(kind="commit", actor="a", subject="ms-1",
                        payload={"message": "m", "hash": "x"})
    assert rp.report_key(r1) == rp.report_key(r2)


def test_report_key_differs_on_different_facts():
    r1 = rp.make_report(kind="commit", actor="a", payload={"hash": "x"})
    r2 = rp.make_report(kind="commit", actor="a", payload={"hash": "y"})
    assert rp.report_key(r1) != rp.report_key(r2)


def test_report_key_distinguishes_nested_payload():
    r1 = rp.make_report(kind="commit", actor="a", payload={"resolves": ["e-1"]})
    r2 = rp.make_report(kind="commit", actor="a", payload={"resolves": ["e-2"]})
    assert rp.report_key(r1) != rp.report_key(r2)


def test_new_authoring_registry_is_empty():
    assert rp.new_authoring_registry() == {}


def test_apply_report_no_rule():
    rules = rp.new_authoring_registry()
    r = rp.make_report(kind="commit", actor="a", payload={"hash": "x"})
    out = rp.apply_report({}, r, rules=rules, seen={})
    assert out["status"] == "no_rule"


def test_apply_report_invalid():
    out = rp.apply_report({}, {"kind": "commit"}, rules={}, seen={})
    assert out["status"] == "invalid"
    assert out["problems"]


def test_apply_report_requires_seen_dict():
    rules = rp.new_authoring_registry()
    rp.register_authoring_rule(rules, "commit", lambda d, r: {"ok": True})
    r = rp.make_report(kind="commit", actor="a", payload={"hash": "x"})
    with pytest.raises(ValueError):
        rp.apply_report({}, r, rules=rules, seen=set())


def test_register_rule_isolated_and_validated():
    rules = rp.new_authoring_registry()
    rp.register_authoring_rule(rules, "commit", lambda d, r: {"ok": True})
    assert rp.authoring_rule_for(rules, "commit") is not None
    assert rp.authoring_rule_for({}, "commit") is None
    with pytest.raises(ValueError):
        rp.register_authoring_rule(rules, "", lambda d, r: {})
    with pytest.raises(ValueError):
        rp.register_authoring_rule(rules, "commit2", "not-callable")


def test_register_rule_no_silent_overwrite():
    rules = rp.new_authoring_registry()
    rp.register_authoring_rule(rules, "commit", lambda d, r: {"v": 1})
    with pytest.raises(ValueError):
        rp.register_authoring_rule(rules, "commit", lambda d, r: {"v": 2})
    rp.register_authoring_rule(rules, "commit", lambda d, r: {"v": 2}, replace=True)
    assert rp.authoring_rule_for(rules, "commit")({}, {}) == {"v": 2}


def test_apply_report_authored_and_idempotent():
    def author_commit(project_data, report):
        entry = {"hash": report["payload"]["hash"], "actor": report["actor"]}
        project_data.setdefault("log", []).append(entry)
        return entry

    rules = rp.new_authoring_registry()
    seen = {}
    rp.register_authoring_rule(rules, "commit", author_commit)
    data = {}
    r = rp.make_report(kind="commit", actor="alice", subject="ms-1",
                       payload={"hash": "abc"}, idempotency_key="commit-abc")

    first = rp.apply_report(data, r, rules=rules, seen=seen)
    assert first["status"] == "authored"
    assert data["log"] == [{"hash": "abc", "actor": "alice"}]

    second = rp.apply_report(data, r, rules=rules, seen=seen)
    assert second["status"] == "duplicate"
    assert data["log"] == [{"hash": "abc", "actor": "alice"}]
