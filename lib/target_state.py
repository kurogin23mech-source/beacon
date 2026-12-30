from __future__ import annotations

from typing import Optional

import work_base
import work_model as _wm


class TargetStateError(ValueError):
    pass


SHAPE_STATUS_ENUM = "status_enum"
SHAPE_TRANSITION_TABLE = "transition_table"
SHAPE_FUNNEL = "funnel"
SHAPE_PHASES = "phases"


GATE_SPINE = "spine"
GATE_SALES_JUDGE = "sales-judge"
GATE_SELF_CLOSE_BAN = "self-close-ban"


BUILTIN_TARGET_CLASSES: dict[str, dict] = {
    "milestone": {
        "collection": "milestones",
        "aggregatable": True,
        "arm_roles": {
            "work_item_arm": {"arm": "entries", "item_type": "task", "kind": "task",
                              "id_prefix": "e-"},
            "evidence_arms": [{"arm": "entries", "item_type": "commit"}],
            "changelog": {"arm": "entries", "recorder": "milestone"},
        },
        "deliverable": {"kind": "feature-map", "label": "機能",
                        "projector": "changelog"},
        "kind": "milestone",
        "shape": SHAPE_STATUS_ENUM,
        "state_field": "status",
        "advanceable_states": ("todo", "in_progress", "waiting"),
        "routed_states": {
            "done": "beacon milestone done <id> --review (目的達成 gate; "
                    "AI assembles evidence, human approves)",
            "observing": "beacon milestone observe <id> --review "
                         "(目的達成 gate — observing は完了主張なので迂回不可)",
            "cancelled": "beacon milestone delete <id>",
            "in_review": "review gate (beacon milestone done/observe --review)",
            "approved": "review gate (human approval)",
        },
        "ball_field": None,
        "monotonic": False,
        "phases_ref": None,
        "completion_gate": GATE_SPINE,
        "never_terminal": False,
    },
    "opportunity": {
        "collection": "opportunities",
        "aggregatable": True,
        "arm_roles": {
            "work_item_arm": {"arm": "activities", "item_type": None,
                              "kind": "activity", "id_prefix": "act-"},
            "evidence_arms": [{"arm": "communications", "item_type": None}],
            "changelog": None,
        },
        "kind": "opportunity",
        "shape": SHAPE_FUNNEL,
        "state_field": "phase",
        "advanceable_states": None,
        "routed_states": {},
        "ball_field": "who_has_the_ball",
        "monotonic": False,
        "phases_ref": "opportunity_phases",
        "completion_gate": GATE_SALES_JUDGE,
        "never_terminal": False,
        "funnel_seam": "sales-opportunity",
    },
    "operation": {
        "collection": "operations",
        "aggregatable": True,
        "arm_roles": {"work_item_arm": None, "evidence_arms": [],
                      "changelog": {"arm": "entries", "recorder": "plain"}},
        "kind": "operation",
        "shape": SHAPE_TRANSITION_TABLE,
        "state_field": "status",
        "advanceable_states": ("todo", "in_progress", "open"),
        "routed_states": {"closed": "beacon operation close <id>"},
        "ball_field": None,
        "monotonic": True,
        "phases_ref": None,
        "completion_gate": GATE_SPINE,
        "never_terminal": False,
    },
    "account": {
        "collection": "accounts",
        "aggregatable": True,
        "arm_roles": {
            "work_item_arm": {"arm": "nurturings", "item_type": None,
                              "kind": "nurturing", "id_prefix": "nrt-"},
            "evidence_arms": [{"arm": "communications", "item_type": None}],
            "changelog": None,
        },
        "kind": "account",
        "shape": SHAPE_FUNNEL,
        "state_field": "phase",
        "advanceable_states": None,
        "routed_states": {},
        "ball_field": None,
        "monotonic": False,
        "phases_ref": "account_phases",
        "never_terminal": True,
        "completion_gate": None,
        "funnel_seam": None,
        "phase_verb": "`beacon account phase {target_id} <phase>` で進めてください "
                      "(顧客フェーズは商談の成約からも自動 derive されます)。",
    },
    "acquisition": {
        "collection": "acquisitions",
        "aggregatable": False,
        "arm_roles": None,
        "kind": "acquisition",
        "shape": SHAPE_TRANSITION_TABLE,
        "state_field": "status",
        "advanceable_states": ("todo", "in_progress"),
        "routed_states": {
            "done": "beacon acquisition status <id> done "
                    "(terminal — stamps done_at via work_model.mark_done)",
            "cancelled": "beacon acquisition cancel <id> (soft-cancel)",
        },
        "ball_field": None,
        "monotonic": True,
        "phases_ref": None,
        "completion_gate": GATE_SELF_CLOSE_BAN,
        "never_terminal": False,
    },
}

REGISTRY_ONLY_KEYS = ("collection", "aggregatable", "arm_roles", "deliverable")
_REGISTRY_ONLY_KEYS = REGISTRY_ONLY_KEYS

BUILTIN_STATE_MODELS: dict[str, dict] = {
    kind: {k: v for k, v in cls.items() if k not in REGISTRY_ONLY_KEYS}
    for kind, cls in BUILTIN_TARGET_CLASSES.items()
}

_BASE_STATE_MODEL_KEYS = frozenset({
    "kind", "shape", "state_field", "advanceable_states", "routed_states",
    "ball_field", "monotonic", "phases_ref", "completion_gate", "never_terminal"})


def _validate_builtin_target_classes() -> None:
    for key, cls in BUILTIN_TARGET_CLASSES.items():
        assert key == cls.get("kind"), (
            f"BUILTIN_TARGET_CLASSES: outer key {key!r} != entry kind "
            f"{cls.get('kind')!r} — the outer key IS the kind, they must match")
        assert (cls.get("arm_roles") is not None) == bool(cls.get("aggregatable")), (
            f"{key}: aggregatable={cls.get('aggregatable')} must match arm_roles presence "
            "— an aggregatable class declares a full arm_roles dict; a non-aggregatable "
            "class declares arm_roles=None (else it silently drops out of _ARM_ROLES)")
        model = BUILTIN_STATE_MODELS[key]
        missing = _BASE_STATE_MODEL_KEYS - set(model)
        assert not missing, (
            f"{key}: state model missing base keys {sorted(missing)} — a state field named "
            f"one of REGISTRY_ONLY_KEYS {REGISTRY_ONLY_KEYS} would be silently stripped")
        is_funnel = cls.get("shape") == SHAPE_FUNNEL
        assert ("funnel_seam" in model) == is_funnel, (
            f"{key}: 'funnel_seam' present ⟺ SHAPE_FUNNEL (funnel classes route through it; "
            "non-funnel classes must not carry it)")
        if is_funnel and model.get("funnel_seam") is None:
            assert (model.get("phase_verb") or "").strip(), (
                f"{key}: a seamless funnel (funnel_seam=None) MUST declare a non-empty "
                "phase_verb — set_target_state interpolates it in the error path")
        import target_descriptor as _td
        dl_problems = _td.validate_deliverable(cls.get("deliverable"), key)
        assert not dl_problems, (
            f"{key}: invalid deliverable declaration — {dl_problems}")


_validate_builtin_target_classes()


def _descriptor_state_model(desc: dict) -> dict:
    import target_descriptor as _td
    all_phases = _td.phase_keys(desc)
    terminal = set(_td.terminal_phase_keys(desc))
    advanceable = tuple(p for p in all_phases if p not in terminal)
    return {
        "kind": (desc.get("kind") or "").strip(),
        "shape": SHAPE_PHASES,
        "state_field": "phase",
        "advanceable_states": advanceable,
        "routed_states": {
            p: "beacon target close --class %s <id>" % (desc.get("kind") or "")
            for p in sorted(terminal)
        },
        "ball_field": _wm.BALL_FIELD,
        "monotonic": False,
        "phases_ref": None,
        "completion_gate": GATE_SELF_CLOSE_BAN,
    }


def completion_gate_for(model: Optional[dict]) -> Optional[str]:
    if not model:
        return None
    return model.get("completion_gate")


def state_model_for(data: Optional[dict], kind: str) -> Optional[dict]:
    want = (kind or "").strip()
    if not want:
        return None
    builtin = BUILTIN_STATE_MODELS.get(want)
    if builtin is not None:
        return builtin
    if data is not None:
        import occupation as _occ
        desc = _occ.effective_get_descriptor(data, want)
        if desc is not None:
            return _descriptor_state_model(desc)
    return None


def derive_phase_ball(model: Optional[dict]) -> Optional[dict]:
    if not model:
        return None
    if model.get("state_field") != "status" and model.get("ball_field"):
        return {"phase_field": model["state_field"],
                "ball_field": model["ball_field"]}
    return None


def has_generic_advance_seam(model: Optional[dict]) -> bool:
    if not model:
        return False
    if model.get("shape") == SHAPE_FUNNEL:
        return model.get("funnel_seam") is not None
    return True


def public_state_model(model: Optional[dict]) -> Optional[dict]:
    if not model:
        return None
    return {
        "shape": model["shape"],
        "state_field": model["state_field"],
        "gated_states": sorted(model.get("routed_states") or {}),
        "ball_field": model.get("ball_field"),
        "completion_gate": model.get("completion_gate"),
        "never_terminal": bool(model.get("never_terminal")),
        "generic_advance": has_generic_advance_seam(model),
    }


def _resolve(data: dict, target_id: str) -> tuple:
    import occupation as _occ
    rec = _occ.find_target(data, target_id)
    if rec is None:
        for coll in _occ.claim_target_collections(data):
            rec = next((r for r in (data.get(coll) or [])
                        if isinstance(r, dict) and r.get("id") == target_id), None)
            if rec is not None:
                break
    if rec is None:
        raise TargetStateError(
            f"target not found: {target_id}. Ids are prefixed by class "
            f"(ms- milestone / op- operation / opp- opportunity / acc- account / "
            f"acq- acquisition, plus any descriptor prefix). "
            f"List targets with `beacon status`.")
    kind = _wm.target_kind(target_id) or (rec.get("kind") or "")
    return rec, kind


def set_target_state(data: dict, target_id: str, to_state: str, *,
                     actor: str = "", reason: str = "") -> tuple:
    want = (to_state or "").strip()
    if not want:
        raise TargetStateError("to_state is required")
    rec, kind = _resolve(data, target_id)
    model = state_model_for(data, kind)
    if model is None:
        raise TargetStateError(
            f"no state model for target-class {kind!r} (id {target_id})")

    shape = model["shape"]

    if shape == SHAPE_PHASES:
        return _advance_descriptor(data, kind, target_id, want,
                                   actor=actor, reason=reason)

    if shape == SHAPE_FUNNEL:
        if not has_generic_advance_seam(model):
            verb_hint = (model.get("phase_verb") or "").format(target_id=target_id)
            raise TargetStateError(
                f"{target_id}: {kind} phase は set_target_state の generic funnel "
                f"seam を持ちません。"
                + (verb_hint or "クラス固有の phase 変更 verb で進めてください。"))
        return _advance_funnel(data, target_id, rec, model["state_field"], want)

    state_field = model["state_field"]
    old = rec.get(state_field, "")

    routed = model.get("routed_states") or {}
    if want in routed:
        raise TargetStateError(
            f"{target_id}: {want!r} is a terminal/gated state — "
            f"set_target_state writes only non-terminal transitions. "
            f"Route it through: {routed[want]}")

    advanceable = model.get("advanceable_states") or ()
    if want not in advanceable:
        gated = "; ".join(f"{s} → {v}" for s, v in sorted(routed.items())) or "(none)"
        raise TargetStateError(
            f"unknown non-terminal {kind} state {want!r}. "
            f"Advanceable via set_target_state: {sorted(advanceable)}. "
            f"Gated states (use the named verb): {gated}")

    if model.get("monotonic"):
        import core
        try:
            core.validate_lifecycle_transition(kind, old, want)
        except ValueError as exc:
            raise TargetStateError(str(exc)) from exc

    rec[state_field] = want
    meta = rec.setdefault("meta", {})
    stamp = work_base.now_iso()
    meta[f"{want}_at"] = stamp
    meta[f"{want}_by"] = actor or work_base.current_actor()
    if reason:
        meta[f"{want}_reason"] = reason
    return rec, old, want


def _advance_descriptor(data: dict, kind: str, target_id: str, to_phase: str, *,
                        actor: str, reason: str) -> tuple:
    import target_engine as _te
    import occupation as _occ
    desc = _occ.effective_get_descriptor(data, kind)
    if desc is None:
        raise TargetStateError(f"no descriptor for target-class {kind!r}")
    if _te.is_terminal_phase(desc, to_phase):
        raise TargetStateError(
            f"{target_id}: phase {to_phase!r} is terminal — "
            f"route through `beacon target close --class {kind} {target_id}`")
    return _te.advance_target(data, desc, target_id, to_phase=to_phase,
                              actor=actor, reason=reason)


def _advance_funnel(data: dict, target_id: str, rec: dict, state_field: str,
                    to_phase: str) -> tuple:
    import sales_entities as _se
    old = rec.get(state_field, "")
    if _se.opportunity_phase_is_terminal(data, to_phase):
        raise TargetStateError(
            f"{target_id}: {to_phase!r} is a terminal (決着) phase — "
            f"set_target_state writes only non-terminal transitions. Settle the "
            f"deal via `beacon opportunity phase {target_id} {to_phase}` (the "
            f"funnel's completion gate), not the generic advance path.")
    _se.advance_funnel_phase(data, rec, to_phase)
    return rec, old, to_phase
