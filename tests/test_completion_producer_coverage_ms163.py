import os

import capability_ledger as cl
import target_state as _ts
import importlib.util

_CHK_PATH = os.path.join(os.path.dirname(__file__), "..", "scripts",
                         "check-capability-scope.py")
_spec = importlib.util.spec_from_file_location("check_capability_scope", _CHK_PATH)
chk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(chk)


def _all_defined_functions() -> set:
    names = set()
    for _rel, _tree, funcs in chk._load_trees(chk._completion_scan_paths()):
        for name, _s, _e in funcs:
            names.add(name)
    return names


def _all_wired_call_tokens() -> set:
    tokens = set()
    for calls in chk._direct_call_tokens(
            chk._load_trees(chk._completion_scan_paths())).values():
        tokens |= calls
    return tokens


def test_completion_terminal_handlers_resolve_to_real_functions():
    defined = _all_defined_functions()
    declared = set()
    for handlers in cl.COMPLETION_TERMINAL_HANDLERS.values():
        declared |= set(handlers)
    declared |= set(cl.DESCRIPTOR_TERMINAL_HANDLERS)
    declared |= set(cl.SHARED_SPINE_TERMINAL_HANDLERS)
    missing = sorted(h for h in declared if h not in defined)
    assert not missing, (
        "COMPLETION_TERMINAL_HANDLERS names a function that does not exist "
        f"(rename → registry rot): {missing}")


def test_every_terminable_class_has_a_terminal_handler_entry():
    missing = sorted(kind for kind, _gate in chk._terminable_builtin_classes()
                     if kind not in cl.COMPLETION_TERMINAL_HANDLERS)
    assert not missing, (
        "terminable built-in class(es) with no COMPLETION_TERMINAL_HANDLERS entry "
        f"(add a row + wire its terminal to on_target_completion): {missing}")


def test_producer_call_tokens_are_wired():
    wired = _all_wired_call_tokens()
    for dim, tokens in cl.COMPLETION_PRODUCER_CALLS.items():
        assert any(t in wired for t in tokens), (
            f"no producer for dimension {dim!r} is wired at any completion seam "
            f"(tokens {sorted(tokens)}) — an L2-in-name-only dimension")


def test_terminable_classes_match_target_state_never_terminal():
    kinds = {k for k, _g in chk._terminable_builtin_classes()}
    assert "account" not in kinds
    for k in ("milestone", "operation", "opportunity", "acquisition"):
        assert k in kinds, f"{k} should be terminable (has a completion_gate)"


def test_producer_coverage_clean_on_real_code():
    assert chk.find_producer_coverage_gaps() == []


def test_producer_coverage_flags_a_dimension_nobody_produces(monkeypatch):
    monkeypatch.setattr(cl, "COMPLETION_DIMENSIONS",
                        {**cl.COMPLETION_DIMENSIONS,
                         "phantom": {"mode": "builtin-producer", "advice": "x"}})
    monkeypatch.setattr(cl, "COMPLETION_PRODUCER_CALLS",
                        {**cl.COMPLETION_PRODUCER_CALLS,
                         "phantom": frozenset({"produce_phantom_nonexistent"})})
    gaps = chk.find_producer_coverage_gaps()
    assert [g["dimension"] for g in gaps] == ["phantom"]
    assert gaps[0]["status"] == "new_violation"


def test_producer_coverage_declaration_driven_needs_no_producer(monkeypatch):
    monkeypatch.setattr(cl, "COMPLETION_DIMENSIONS",
                        {"decl_only": {"mode": "declaration-driven", "advice": "x"}})
    monkeypatch.setattr(cl, "COMPLETION_PRODUCER_CALLS", {"decl_only": frozenset()})
    assert chk.find_producer_coverage_gaps() == []


def test_completion_seam_clean_after_fix():
    assert chk.find_completion_seam_gaps() == []
    result = chk.run()
    assert result["new_completion_seam"] == []
    assert result["pending_completion_seam"] == []
    assert result["ok"] is True


_PREFIX_PRODUCER_CALLS = {
    "deliverable": frozenset({"capture_target_completion"}),
    "decision": frozenset({"decision_event_from_completion_verdict",
                           "_record_completion_verdict_decision"}),
}


def test_completion_seam_detects_the_混用_synthetically(monkeypatch):
    monkeypatch.setattr(cl, "COMPLETION_PRODUCER_CALLS", _PREFIX_PRODUCER_CALLS)
    gaps = {(g["class"], g["dimension"]) for g in chk.find_completion_seam_gaps()}
    for expected in (("opportunity", "decision"), ("opportunity", "deliverable"),
                     ("operation", "deliverable"), ("acquisition", "decision"),
                     ("acquisition", "deliverable"),
                     (cl.DESCRIPTOR_TERMINAL_SENTINEL, "decision"),
                     (cl.DESCRIPTOR_TERMINAL_SENTINEL, "deliverable")):
        assert expected in gaps, f"seam check failed to detect gap {expected}"
    assert ("milestone", "decision") not in gaps
    assert ("milestone", "deliverable") not in gaps
    assert ("operation", "decision") not in gaps


def test_milestone_completion_is_fully_covered():
    gaps = {(g["class"], g["dimension"]) for g in chk.find_completion_seam_gaps()}
    assert ("milestone", "decision") not in gaps
    assert ("milestone", "deliverable") not in gaps


def test_fresh_seam_gap_fails_when_a_producer_is_unwired(monkeypatch):
    monkeypatch.setattr(cl, "COMPLETION_PRODUCER_CALLS", _PREFIX_PRODUCER_CALLS)
    gaps = chk.find_completion_seam_gaps()
    assert gaps, "expected gaps to surface"
    assert all(g["status"] == "new_violation" for g in gaps)
    assert chk.run()["ok"] is False


def test_known_completion_seam_gap_is_empty():
    assert cl.KNOWN_COMPLETION_SEAM_GAP == frozenset()


def test_no_stale_completion_seam_gap():
    detected = {(g["class"], g["dimension"]) for g in chk.find_completion_seam_gaps()}
    stale = sorted(row for row in cl.KNOWN_COMPLETION_SEAM_GAP if row not in detected)
    assert not stale, (
        "KNOWN_COMPLETION_SEAM_GAP has rows with no corresponding detected gap — the seam "
        f"was fixed but the allowlist row lingers, drop it: {stale}")


def test_server_is_in_the_completion_scan_population():
    paths = chk._completion_scan_paths()
    assert any(os.path.sep + "server" + os.path.sep in p for p in paths), (
        "server/ is not in the completion-seam scan population (e-5878)")


def test_on_target_completion_captures_a_declared_deliverable(isolated_project):
    import target_completion as tc
    import deliverable_changelog as dc
    data = {"name": "P", "profession": "dev", "milestones": []}
    tc.on_target_completion(data, {"id": "ms-9", "title": "X", "status": "done"},
                            verdict="done", reason="done それ")
    assert [e["title"] for e in dc.active_deliverables(data)] == ["X"]


def test_on_target_completion_noops_and_never_raises_in_local_mode(isolated_project):
    import target_completion as tc
    import deliverable_changelog as dc
    data = {"name": "P", "profession": "sales", "opportunities": []}
    tc.on_target_completion(data, {"id": "opp-3"}, verdict="closed_won", reason="決着")
    assert dc.CHANGELOG_KEY not in data


def test_all_four_gap_terminals_reference_the_generic_seam():
    calls = chk._direct_call_tokens(chk._load_trees(chk._completion_scan_paths()))
    for handler in ("cmd_opportunity_judge", "cmd_operation_close",
                    "cmd_acquisition_status", "cmd_target_close"):
        assert "on_target_completion" in calls.get(handler, set()), (
            f"{handler} no longer calls the generic completion seam "
            "target_completion.on_target_completion (e-5879/5880 wiring dropped)")
