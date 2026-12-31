from __future__ import annotations

import importlib.util
import os

import capability_ledger as cl
import occupation
import capability_profession_matrix as matrix
import session_log

_CHK_PATH = os.path.join(os.path.dirname(__file__), "..", "scripts",
                         "check-capability-scope.py")
_spec = importlib.util.spec_from_file_location("check_capability_scope", _CHK_PATH)
chk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(chk)


def _ratchet_capability_universe() -> set:
    verbs = {v for v, _ in cl.KNOWN_COLLECTION_COUPLING}
    verbs |= {v for v, _ in cl.KNOWN_SYMBOL_REACH}
    sites = {s for s, _ in cl.KNOWN_ARM_REACH}
    return verbs | sites


def _matrix_lit_capabilities() -> dict:
    out = {}
    for cap, probe in matrix.GREEN_PROBES.items():
        lit_all = True
        for name, spec in matrix.PROFESSIONS.items():
            project = spec["project"]()
            if not probe(project, spec["target_id"], spec["work_item_id"]):
                lit_all = False
                break
        out[cap] = lit_all
    return out


def _reconcile_subjects():
    subjects = [(cap, ok) for cap, ok in _matrix_lit_capabilities().items()]
    sales = _sales_project_with_session_stamped_evidence()
    collected = session_log.collect_project_entries(sales, "sess-X")
    subjects.append(("session_log", "comm-9" in collected["commit_ids"]))
    return subjects


def _reconcile_offenders(subjects, universe):
    return [(k, g, k in universe) for k, g in subjects if g == (k in universe)]


def test_reconcile_green_iff_ratchet_absent():
    bad = _reconcile_offenders(_reconcile_subjects(), _ratchet_capability_universe())
    assert bad == [], (
        "matrix ↔ ratchet inconsistency (green must be ratchet-ABSENT, red must be "
        "ratchet-PRESENT): " + "; ".join(
            f"{k}: green={g}, in_ratchet={p}" for k, g, p in bad))


def test_reconcile_is_not_vacuous():
    planted = _reconcile_offenders([("planted", True)], {"planted"})
    assert planted, (
        "reconcile predicate is vacuous — a green+ratcheted subject was not caught")
    subs = dict(_reconcile_subjects())
    assert subs.get("session_log") is False, "session_log expected behaviorally RED"
    assert "session_log" in _ratchet_capability_universe(), (
        "session_log expected in a ratchet — the reconcile tie would be inert")


def test_all_matrix_probes_are_green_so_none_needs_a_ratchet():
    lit = _matrix_lit_capabilities()
    red = sorted(cap for cap, ok in lit.items() if not ok)
    assert red == [], (
        "abstraction-consuming capability went RED for some profession — fix the "
        "occupation abstraction (do NOT add a ratchet row for it): " + ", ".join(red))


def _sales_project_with_session_stamped_evidence():
    return {
        "name": "sales", "profession": "sales", "milestones": [],
        "opportunities": [
            {"id": "opp-1", "label": "O", "status": "open",
             "communications": [
                 {"id": "comm-9", "type": "commit", "description": "shipped deck",
                  "meta": {"session_id": "sess-X"}},
             ]},
        ],
    }


def test_session_log_arm_coupling_is_behaviorally_red_and_ratcheted():
    sales = _sales_project_with_session_stamped_evidence()
    collected = session_log.collect_project_entries(sales, "sess-X")
    assert "comm-9" not in collected["commit_ids"], (
        "session_log now collects the sales evidence arm — it was greened. Delete "
        "('session_log','entries') from KNOWN_ARM_REACH (the reconcile requires "
        "red ⇔ ratchet-present).")
    assert ("session_log", "entries") in cl.KNOWN_ARM_REACH


def test_no_ratchet_entry_is_stale_on_the_real_tree():
    detected_coll = {(c["verb"], c["collection"])
                     for c in chk.find_collection_coupling()}
    detected_sym = {(v["verb"], v["symbol"])
                    for v in chk.find_invariant_violations()}
    detected_arm = {(a["site"], a["arm"]) for a in chk.find_arm_coupling()}

    stale = []
    stale += [f"collection {v}→{c}" for v, c in
              sorted(cl.KNOWN_COLLECTION_COUPLING - detected_coll)]
    stale += [f"symbol {v}→{s}" for v, s in
              sorted(cl.KNOWN_SYMBOL_REACH - detected_sym)]
    stale += [f"arm {s}→{a}" for s, a in
              sorted(cl.KNOWN_ARM_REACH - detected_arm)]
    assert stale == [], (
        "ratchet rows no longer detected on the tree (the surface was greened — "
        "delete the rows): " + "; ".join(stale))


def test_synthetic_profession_proves_declaration_driven():
    spec = matrix.PROFESSIONS["compliance"]
    project = spec["project"]()
    for cap, probe in matrix.GREEN_PROBES.items():
        assert probe(project, spec["target_id"], spec["work_item_id"]), (
            f"synthetic profession did NOT light up {cap} — the abstraction is not "
            f"declaration-driven (a new occupation would not light up either)")
