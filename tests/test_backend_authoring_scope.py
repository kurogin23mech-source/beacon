import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import backend_authoring
import principal
import report_primitive as rp


def _project():
    return {"name": "t", "milestones": [
        {"id": "ms-1", "title": "T", "status": "in_progress",
         "progress": 0, "entries": [], "commits": []}]}


def _rule(project_data, report):
    project_data.setdefault("_authored", []).append(report.get("kind"))
    return {"status": "authored-by-rule"}


def _registry():
    rules = rp.new_authoring_registry()
    rp.register_authoring_rule(rules, "commit", _rule)
    return rules


def _report():
    return rp.make_report(kind="commit", actor="a", payload={"hash": "h1"})


def test_in_scope_authors():
    data = _project()
    out = rp.apply_report(data, _report(), rules=_registry(), seen={},
                          authorizing_scope={"proj-A", "proj-B"},
                          target_project_id="proj-A")
    assert out["status"] == "authored"
    assert data.get("_authored") == ["commit"]


def test_out_of_scope_refused_and_rule_never_runs():
    data = _project()
    seen = {}
    out = rp.apply_report(data, _report(), rules=_registry(), seen=seen,
                          authorizing_scope={"proj-A"},
                          target_project_id="proj-EVIL")
    assert out["status"] == "out_of_scope"
    assert out["target_project_id"] == "proj-EVIL"
    assert out["authorizing_scope"] == ["proj-A"]
    assert "_authored" not in data
    assert seen == {}


def test_none_scope_skips_gate_local_mode_unaffected():
    data = _project()
    out = rp.apply_report(data, _report(), rules=_registry(), seen={})
    assert out["status"] == "authored"
    assert data.get("_authored") == ["commit"]


def test_empty_scope_refuses_everything():
    data = _project()
    out = rp.apply_report(data, _report(), rules=_registry(), seen={},
                          authorizing_scope=set(), target_project_id="proj-A")
    assert out["status"] == "out_of_scope"
    assert "_authored" not in data


def _svc(grant):
    return principal.make_service_identity("svc-1", grant, org_id="org-1")


def test_backend_authors_within_effective_scope():
    data = _project()
    out = backend_authoring.apply_report_as_backend(
        data, _report(), rules=_registry(), seen={},
        service_identity=_svc(["proj-A", "proj-B"]),
        work_unit_scope=["proj-A"], originating_scope=["proj-A", "proj-B"],
        target_project_id="proj-A")
    assert out["status"] == "authored"
    assert data.get("_authored") == ["commit"]


def test_backend_confused_deputy_clamped_by_ceiling():
    data = _project()
    out = backend_authoring.apply_report_as_backend(
        data, _report(), rules=_registry(), seen={},
        service_identity=_svc(["proj-A"]),
        work_unit_scope=["proj-A", "proj-B"],
        originating_scope=["proj-A", "proj-B"],
        target_project_id="proj-B")
    assert out["status"] == "out_of_scope"
    assert "_authored" not in data


def test_backend_clamped_by_originating_scope():
    data = _project()
    out = backend_authoring.apply_report_as_backend(
        data, _report(), rules=_registry(), seen={},
        service_identity=_svc(["proj-A", "proj-B", "proj-C"]),
        work_unit_scope=["proj-A", "proj-B", "proj-C"],
        originating_scope=["proj-A"],
        target_project_id="proj-B")
    assert out["status"] == "out_of_scope"


def test_backend_malformed_service_identity_raises():
    import pytest
    data = _project()
    with pytest.raises(ValueError):
        backend_authoring.apply_report_as_backend(
            data, _report(), rules=_registry(), seen={},
            service_identity={"bogus": True}, work_unit_scope=["proj-A"],
            originating_scope=["proj-A"], target_project_id="proj-A")
