from __future__ import annotations

import occupation


def _dev_project():
    return {
        "name": "dev", "profession": "dev",
        "milestones": [
            {"id": "ms-1", "title": "M", "status": "in_progress",
             "occupation": {"session_id": "sv-dev"},
             "entries": [
                 {"id": "e-1", "type": "task", "description": "T",
                  "deadline": "2026-08-06", "status": "todo"},
                 {"id": "e-9", "type": "commit", "description": "did T",
                  "meta": {"session_id": "sess-1"}},
             ]},
        ],
    }


def _sales_project():
    import sales_entities as _se
    phases = [dict(p) for p in _se.DEFAULT_OPPORTUNITY_PHASES]
    entry_phase = _se.default_opportunity_phase({"opportunity_phases": phases})
    return {
        "name": "sales", "profession": "sales", "milestones": [],
        "opportunity_phases": phases,
        "opportunities": [
            {"id": "opp-1", "label": "O", "status": "open", "phase": entry_phase,
             "occupation": {"session_id": "sv-sales"},
             "activities": [
                 {"id": "act-1", "description": "call", "deadline": "2026-08-06",
                  "status": "todo"},
             ],
             "communications": [{"id": "comm-1", "description": "deck"}]},
        ],
    }


def _account_project():
    return {
        "name": "acct", "profession": "sales", "milestones": [],
        "accounts": [
            {"id": "acc-1", "name": "A", "label": "A", "phase": "リード",
             "phase_history": [], "occupation": {"session_id": "sv-acct"},
             "nurturings": [
                 {"id": "nrt-1", "description": "follow up",
                  "deadline": "2026-08-06", "status": "todo"},
             ],
             "communications": [{"id": "comm-a1", "description": "intro call"}]},
        ],
    }


def _synthetic_project():
    from synth_profession import build_synthetic_project
    return build_synthetic_project()


PROFESSIONS = {
    "dev": {"project": _dev_project, "target_id": "ms-1", "work_item_id": "e-1"},
    "sales": {"project": _sales_project, "target_id": "opp-1",
              "work_item_id": "act-1"},
    "compliance": {"project": _synthetic_project, "target_id": "obl-1",
                   "work_item_id": "duty-1"},
}


def _probe_project_targets(project, target_id, work_item_id):
    return any(r.get("id") == target_id
               for r in occupation.project_targets(project))


def _probe_iter_target_records(project, target_id, work_item_id):
    return any(r.get("id") == target_id
               for r in occupation.iter_target_records(project))


def _probe_iter_work_items(project, target_id, work_item_id):
    return any(wi.get("id") == work_item_id
               for wi, _t, _a in occupation.iter_work_items(project))


def _probe_iter_deadline_candidates(project, target_id, work_item_id):
    return any(c["item"].get("id") == work_item_id
               for c in occupation.iter_deadline_candidates(project))


GREEN_PROBES = {
    "project_targets": _probe_project_targets,
    "iter_target_records": _probe_iter_target_records,
    "iter_work_items": _probe_iter_work_items,
    "iter_deadline_candidates": _probe_iter_deadline_candidates,
}


import target_state
import claim_view


def _release_project():
    return {
        "name": "rel", "profession": "dev", "milestones": [],
        "release_targets": [
            {"id": "rel-1", "label": "v1.0", "kind": "release",
             "status": "in_progress", "phase": "draft", "version": "1.0.0",
             "who_has_the_ball": "self",
             "occupation": {"session_id": "sv-rel"},
             "phase_history": [], "work_items": [], "evidence": []},
        ],
    }


def _operation_project():
    return {
        "name": "ops", "profession": "dev", "milestones": [],
        "operations": [
            {"id": "op-1", "title": "health check", "status": "todo",
             "occupation": {"session_id": "sv-op"},
             "entries": [
                 {"id": "e-op1", "type": "operation_task",
                  "description": "prep", "status": "todo"},
             ]},
        ],
    }


TARGET_CLASSES = {
    "milestone": {"project": _dev_project, "target_id": "ms-1",
                  "work_item_id": "e-1"},
    "opportunity": {"project": _sales_project, "target_id": "opp-1",
                    "work_item_id": "act-1"},
    "operation": {"project": _operation_project, "target_id": "op-1",
                  "work_item_id": None},
    "account": {"project": _account_project, "target_id": "acc-1",
                "work_item_id": "nrt-1"},
    "release": {"project": _release_project, "target_id": "rel-1",
                "work_item_id": None},
    "obligation": {"project": _synthetic_project, "target_id": "obl-1",
                   "work_item_id": "duty-1"},
}


def _manifest_tc(project, kind):
    for tc in occupation.profession_manifest(project)["target_classes"]:
        if tc["kind"] == kind:
            return tc
    return None


def _find_target_record(project, kind, target_id):
    tc = _manifest_tc(project, kind)
    if tc is None:
        return None
    for rec in project.get(tc["collection"], []) or []:
        if isinstance(rec, dict) and rec.get("id") == target_id:
            return rec
    return None


def _cap_phase_advance(project, kind, target_id, work_item_id):
    model = target_state.state_model_for(project, kind)
    if not model or not model.get("state_field"):
        return False
    adv = model.get("advanceable_states")
    if adv:
        rec = _find_target_record(project, kind, target_id)
        if rec is None:
            return False
        cur = rec.get(model["state_field"], "")
        to = next((s for s in adv if s != cur), None)
        if to is None:
            return True
        try:
            _r, _old, new = target_state.set_target_state(project, target_id, to)
            return new == to
        except Exception:
            return False
    return model.get("shape") == target_state.SHAPE_FUNNEL


def _cap_deadline(project, kind, target_id, work_item_id):
    return _probe_iter_deadline_candidates(project, target_id, work_item_id)


def _cap_evidence(project, kind, target_id, work_item_id):
    return any(t.get("id") == target_id
               for _ev, t, _a in occupation.iter_evidence(project))


def _a_gated_state(project, kind, model):
    routed = model.get("routed_states") or {}
    if routed:
        return next(iter(routed))
    if model.get("shape") == target_state.SHAPE_FUNNEL:
        import sales_entities as _se
        return next((p["name"] for p in _se.opportunity_phases(project)
                     if p.get("terminal")), None)
    return None


def _cap_completion_gate(project, kind, target_id, work_item_id):
    model = target_state.state_model_for(project, kind)
    if not model:
        return False
    if model.get("never_terminal"):
        return False
    banned = _a_gated_state(project, kind, model)
    if banned is None:
        return False
    try:
        target_state.set_target_state(project, target_id, banned)
        return False
    except target_state.TargetStateError:
        return True


def _cap_claim(project, kind, target_id, work_item_id):
    return target_id in claim_view.build_claim_views(project)


def _na_never(tc):
    return False


def _na_deadline(tc):
    return tc.get("work_item_arm") is None


def _na_evidence(tc):
    return not tc.get("evidence_arms")


def _na_completion_gate(tc):
    return bool((tc.get("state_model") or {}).get("never_terminal"))


MUST_HAVE_CAPABILITIES = {
    "phase_advance": {"probe": _cap_phase_advance, "na": _na_never},
    "deadline": {"probe": _cap_deadline, "na": _na_deadline},
    "evidence": {"probe": _cap_evidence, "na": _na_evidence},
    "completion_gate": {"probe": _cap_completion_gate, "na": _na_completion_gate},
    "claim": {"probe": _cap_claim, "na": _na_never},
}
