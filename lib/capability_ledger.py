from __future__ import annotations

import os
from typing import Optional

import cli_surface
import core

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


SCOPE_LEVELS = {
    "L0": "Beacon プロダクト運用 (admin/dev tooling — 一般機能ではない)",
    "L1": "全職種共通 (職種で具象化しない協奏基盤)",
    "L2": "クラス抽象化層 (target 抽象に触れ職種ごとに具象化されるが規則は職種共通)",
    "L3": "職種固有デフォルト",
    "L4": "プロジェクト個別最適",
}

ORIGINS = {"beacon-default", "client-custom", "individual-via-trailnode"}

_SCOPE_BREADTH = {"L1": 4, "L2": 3, "L3": 2, "L4": 1}

PROFESSION_SHARED_SCOPES = ("L1", "L2")

PROFESSION_CONCRETE_SYMBOLS = {
    "core.save_entry":
        "dev milestone changelog recorder — use occupation.record_target_entry",
    "core.find_target_milestone":
        "dev milestone resolver — record via occupation.record_target_entry",
    "sales_entities.find_opportunity":
        "sales opportunity resolver — resolve the Target via occupation.find_target "
        "(by id; use occupation.resolve_target only for the empty-id 'single active "
        "target' auto-select case). The sales twin of find_target_milestone.",
    "sales_entities.activity_add":
        "sales activity recorder — add the planned work item via "
        "occupation.add_work_item (an opportunity's activities are its work-item arm)",
    "sales_entities.communication_add":
        "sales communication recorder — record the 証跡 via occupation.add_evidence "
        "(the evidence-grain sibling of add_work_item)",
    "sales_entities.nurturing_add":
        "sales nurturing recorder — add the planned work item via "
        "occupation.add_work_item (symmetric with an opportunity's activity)",
}


KNOWN_SYMBOL_REACH: set[tuple[str, str]] = set()


def is_known_symbol_reach(verb: str, symbol: str) -> bool:
    return (verb, symbol) in KNOWN_SYMBOL_REACH


PROFESSION_CONCRETE_COLLECTIONS = {
    "milestones":
        "dev milestone collection — enumerate targets via "
        "occupation.iter_target_records(data), not data['milestones'] directly",
    "opportunities":
        "sales opportunity collection — enumerate via "
        "occupation.iter_target_records(data), not data['opportunities'] directly",
    "accounts":
        "sales account collection — enumerate via "
        "occupation.iter_target_records(data), not data['accounts'] directly",
    "acquisitions":
        "sales acquisition collection — enumerate via "
        "occupation.iter_target_records(data), not data['acquisitions'] directly",
}

KNOWN_COLLECTION_COUPLING = {
    ("session_rescue", "milestones"),
    ("cloud_migrate_from_local", "milestones"),
    ("doctor", "milestones"),
}

REVIEWED_LEGITIMATE_COLLECTION_READS = {
    ("target_list", "milestones"):
        "target-transition-approval entries live only in milestones (dev) and "
        "operations (cross-profession): requires_spine_approval() is False for "
        "sales opportunities (existing judge path), so no sales target holds "
        "them. As of ms-142 e-5156 iter_target_records DOES cover operations "
        "(TARGET_COLLECTIONS gained 'operations'), but it also walks sales "
        "opportunities which never hold these approvals, so target_list's direct "
        "milestones+operations read stays exact — NOT profession coupling. "
        "Remediating it to the abstraction is possible now but out of the T1 "
        "scope (which did not fold operation into the shared work-item CRUD).",
    ("session_fork", "milestones"):
        "fork is a git-worktree operation (creates .worktrees/<ms-id>-fork-…, a "
        "branch, fork.json target_ms_id) — only a dev milestone is forkable; a "
        "sales Opportunity has no git worktree. Reading milestones is exact, not "
        "coupling. Independent AX review 2026-08-03 corrected an initial "
        "over-eager remediation of this site.",
    ("milestone_graph", "milestones"):
        "reads wave_info['milestones'] — the list of milestone ids in a dependency "
        "graph WAVE (produced by core's graph builder), not project['milestones']. "
        "A local graph-structure field that happens to share the key name; the "
        "checker's string match cannot tell them apart. Not profession coupling.",
    ("retro_prepare", "milestones"):
        "reads dep.get('milestones') — a DEPLOYMENT record's own field listing "
        "which milestones that deploy shipped, not project['milestones']. The real "
        "milestone aggregation (for ms in …) was remediated to "
        "occupation.target_records; this deployment-field read is exact, not "
        "coupling.",
    ("trigger_check", "milestones"):
        "ms-164 e-6115: the milestones reads remaining under this verb are both "
        "EXACT by the data model: (1) _count_untriaged_active — the untriaged "
        "sentinel is a dev-only machine flag (opportunities/operations never carry "
        "it; the trigger output is ms_count/task_count-shaped), so counting it "
        "belongs to milestones; (2) _cleanup_spec_needed_triggers — spec-needed-"
        "<ms-id> triggers are milestone-keyed by design. Routing either through the "
        "target abstraction would walk sales targets that never hold this data — "
        "the wrong abstraction, same shape as target_list / session_fork. (The "
        "former review-due cleanup coupling under this verb was genericised "
        "separately; it no longer reads milestones directly.)",
    ("trigger_tick", "milestones"):
        "ms-164 e-6115: same two milestone-exact reads as (trigger_check, "
        "milestones) — tick shares the _count_untriaged_active / "
        "_cleanup_spec_needed_triggers helpers, both exact by the data model as "
        "explained there. The one genuine coupling (review-due cleanup, which "
        "missed descriptor-class targets) was genericised separately, so no "
        "profession coupling remains under this verb.",
    ("acquisition_list", "acquisitions"):
        "ms-142 e-5250 (思想レビュー P2c): acquisitions is the SOLE home of "
        "acquisition (顧客獲得ターゲット) records and rides a separate persistence "
        "path — it is NOT in TARGET_COLLECTIONS, so occupation.iter_target_records "
        "(which walks milestones/opportunities/operations) would NOT return them. "
        "Reading data['acquisitions'] to LIST acquisitions is therefore exact, not "
        "profession coupling — the target abstraction is the wrong one, the same "
        "shape as target_list / session_fork above. Human-confirmed reviewed-correct "
        "(was mis-filed as ownerless debt).",
}


def is_known_collection_coupling(verb: str, collection: str) -> bool:
    return (verb, collection) in KNOWN_COLLECTION_COUPLING


def is_reviewed_legitimate_read(verb: str, collection: str) -> bool:
    return (verb, collection) in REVIEWED_LEGITIMATE_COLLECTION_READS


PROFESSION_CONCRETE_ARMS = {
    "entries":
        "dev milestone work-item/changelog arm — enumerate a Target's work items "
        "and evidence via occupation.profession_manifest(data) work_item_arm / "
        "evidence_arms, not tgt['entries'] directly",
    "activities":
        "sales opportunity work-item arm — enumerate via profession_manifest "
        "work_item_arm, not tgt['activities'] directly",
    "communications":
        "sales evidence arm — enumerate via profession_manifest evidence_arms, "
        "not tgt['communications'] directly",
    "nurturings":
        "sales account work-item arm — enumerate via profession_manifest "
        "work_item_arm, not tgt['nurturings'] directly",
}

KNOWN_ARM_REACH = {
    ("session_log", "entries"),
    ("phantom_done_evidence", "entries"),
    ("cmd_trigger", "entries"),
    ("retro_query", "entries"),
}


def is_known_arm_reach(site: str, arm: str) -> bool:
    return (site, arm) in KNOWN_ARM_REACH


REVIEWED_LEGITIMATE_ARM_READS: dict = {}


def is_reviewed_legitimate_arm_read(site: str, arm: str) -> bool:
    return (site, arm) in REVIEWED_LEGITIMATE_ARM_READS


SHARED_CROSS_CLASS_STATES = frozenset({"todo", "in_progress", "done", "cancelled"})

DEV_NARROWING_STATE_VOCAB = frozenset(core.VALID_STATUSES) - SHARED_CROSS_CLASS_STATES

KNOWN_ITERATOR_NARROWING: frozenset = frozenset()


def is_known_iterator_narrowing(site: str, token: str) -> bool:
    return (site, token) in KNOWN_ITERATOR_NARROWING


REVIEWED_LEGITIMATE_ITERATOR_NARROWING: dict = {}


def is_reviewed_legitimate_iterator_narrowing(site: str, token: str) -> bool:
    return (site, token) in REVIEWED_LEGITIMATE_ITERATOR_NARROWING


def classify_narrowing(site: str, token: str) -> tuple:
    if is_reviewed_legitimate_iterator_narrowing(site, token):
        return "reviewed_correct", REVIEWED_LEGITIMATE_ITERATOR_NARROWING[(site, token)]
    if is_known_iterator_narrowing(site, token):
        return "pending_debt", None
    return "new_violation", None


REMEDIATION_TO_MANIFEST = (
    "route the enumeration/record through the occupation abstraction "
    "(occupation.profession_manifest / find_target / record_target_entry) instead "
    "of the profession concrete; the stale-entry test forces the allowlist row's "
    "deletion once abstracted, so the ratchet cannot rot into a lie."
)

RATCHET_FAMILIES: dict = {
    "collection": {
        "denylist": lambda: PROFESSION_CONCRETE_COLLECTIONS,
        "allowlist_debt": lambda: KNOWN_COLLECTION_COUPLING,
        "allowlist_reviewed": lambda: REVIEWED_LEGITIMATE_COLLECTION_READS,
    },
    "symbol": {
        "denylist": lambda: PROFESSION_CONCRETE_SYMBOLS,
        "allowlist_debt": lambda: KNOWN_SYMBOL_REACH,
        "allowlist_reviewed": None,
    },
    "arm": {
        "denylist": lambda: PROFESSION_CONCRETE_ARMS,
        "allowlist_debt": lambda: KNOWN_ARM_REACH,
        "allowlist_reviewed": lambda: REVIEWED_LEGITIMATE_ARM_READS,
    },
}


def classify_reach(family: str, key: tuple) -> tuple:
    if family not in RATCHET_FAMILIES:
        raise ValueError(
            f"unknown ratchet family {family!r}; valid: {sorted(RATCHET_FAMILIES)}")
    fam = RATCHET_FAMILIES[family]
    token = key[-1]
    reviewed = fam["allowlist_reviewed"]
    if reviewed is not None and key in reviewed():
        return "reviewed_correct", reviewed()[key]
    if key in fam["allowlist_debt"]():
        return "pending_debt", fam["denylist"]()[token]
    return "new_violation", fam["denylist"]()[token]


COMPLETION_DIMENSIONS = {
    "deliverable": {
        "mode": "declaration-driven",
        "advice": "deliverable (生み出した価値) is declared per target-class via the "
                  "target_state 'deliverable' slot; the completion capture "
                  "(deliverable_capture.capture_target_completion) must fire from a "
                  "class-generic completion seam so a class that declares one is captured "
                  "— do NOT confine the firing to the milestone-done seams.",
    },
    "decision": {
        "mode": "builtin-producer",
        "advice": "the 完遂 decision (目的達成 verdict) must be written for EVERY terminable "
                  "target-class's completion (a completion IS a decision). For a NEW class "
                  "terminal, call target_completion.on_target_completion — it writes BOTH the "
                  "deliverable capture and the completion decision in one call; wiring the raw "
                  "decision_event_from_completion_verdict / _record_completion_verdict_decision "
                  "directly would satisfy the decision check but SILENTLY drop deliverable "
                  "capture. Those raw tokens are the underlying producers on_target_completion "
                  "delegates to (and the pre-existing milestone/server seams still use them "
                  "directly) — do NOT confine the decision to the dev spine.",
    },
}

COMPLETION_PRODUCER_CALLS = {
    "deliverable": frozenset({"capture_target_completion", "on_target_completion"}),
    "decision": frozenset({"decision_event_from_completion_verdict",
                           "_record_completion_verdict_decision",
                           "on_target_completion"}),
}

COMPLETION_TERMINAL_HANDLERS = {
    "milestone": ("cmd_milestone_done", "done_milestone"),
    "operation": ("cmd_operation_close",),
    "opportunity": ("cmd_opportunity_judge", "cmd_opportunity_phase"),
    "acquisition": ("cmd_acquisition_status",),
}
DESCRIPTOR_TERMINAL_SENTINEL = "*descriptor*"
DESCRIPTOR_TERMINAL_HANDLERS = ("cmd_target_close",)

SHARED_SPINE_TERMINAL_HANDLERS = ("cmd_target_approve",)

COMPLETION_TERMINAL_PRIMITIVES = {
    "milestone": frozenset({"milestone_done"}),
    "operation": frozenset({"operation_close"}),
    "opportunity": frozenset({"terminal_transition", "jump_transition"}),
    "acquisition": frozenset({"acquisition_set_status"}),
    DESCRIPTOR_TERMINAL_SENTINEL: frozenset({"close_target"}),
}

SHARED_SPINE_TERMINAL_PRIMITIVES: frozenset = frozenset({"_apply_transition"})

KNOWN_UNREGISTERED_TERMINAL: frozenset = frozenset()


def is_known_unregistered_terminal(cls: str, fn: str) -> bool:
    return (cls, fn) in KNOWN_UNREGISTERED_TERMINAL


def classify_unregistered_terminal(cls: str, fn: str) -> tuple:
    advice = (
        f"'{fn}' は {cls} の terminal 状態を書く primitive を呼んでいるが "
        f"COMPLETION_TERMINAL_HANDLERS['{cls}'] に載っていない。台帳に無い経路は完遂被覆の"
        f"検査対象にならないので、そこだけ完遂 (deliverable + 目的達成 decision) を発火せずに"
        f"素通りできてしまう。この関数を台帳に足し、その本体から "
        f"target_completion.on_target_completion を DIRECT に呼ぶこと。terminal へ到達しない"
        f"経路なら primitive の宣言 (COMPLETION_TERMINAL_PRIMITIVES) 側が広すぎる。")
    if is_known_unregistered_terminal(cls, fn):
        return "pending_debt", advice
    return "new_violation", advice


def terminal_handlers_for(cls: str, *, gate_is_spine: bool = False) -> tuple:
    if cls == DESCRIPTOR_TERMINAL_SENTINEL:
        handlers = tuple(DESCRIPTOR_TERMINAL_HANDLERS)
    else:
        handlers = tuple(COMPLETION_TERMINAL_HANDLERS.get(cls, ()))
    if gate_is_spine:
        handlers = handlers + tuple(SHARED_SPINE_TERMINAL_HANDLERS)
    return handlers


KNOWN_COMPLETION_SEAM_GAP: frozenset = frozenset()


def is_known_completion_seam_gap(cls: str, dimension: str) -> bool:
    return (cls, dimension) in KNOWN_COMPLETION_SEAM_GAP


def classify_completion_seam(cls: str, dimension: str) -> tuple:
    advice = COMPLETION_DIMENSIONS.get(dimension, {}).get("advice", "")
    if is_known_completion_seam_gap(cls, dimension):
        return "pending_debt", advice
    return "new_violation", advice


DECISION_CAPTURE_PRODUCERS = {
    "task-done": frozenset({"decision_event_from_task_done",
                            "_stage_task_done_decision",
                            "_stage_operation_task_done_decision"}),
    "completion-verdict": frozenset({"decision_event_from_completion_verdict",
                                     "_record_completion_verdict_decision"}),
    "scope-approval": frozenset({"decision_event_from_scope_approval"}),
    "dm-send": frozenset({"decision_event_from_dm_send", "maybe_dm_send_record"}),
    "review-adjudication": frozenset({"_record_review_decision",
                                      "_record_review_adjudication_decision"}),
    "log-backstop": frozenset({"cmd_decision_record"}),
    "implementation-reason": frozenset({"cmd_decision_record"}),
    "gate-judgement": frozenset({"stage_gate_judgement_decision"}),
    "disposition": frozenset({"_record_disposition_decision"}),
    "pr-intent": frozenset({"build_pr_intent_decision"}),
}

DECISION_CAPTURE_ALTERNATE_PRODUCERS: dict = {
}


DECISION_CAPTURE_IDIOM_RULE = (
    "2 経路以上が同じ状態に到達するなら decision_outbox (A)、1 経路なら handler 直書き (B)")


def decision_capture_requires_all(kind: str) -> bool:
    return kind not in DECISION_CAPTURE_ALTERNATE_PRODUCERS


DECISION_CAPTURE_DERIVED_KINDS: frozenset = frozenset({"pr-intent"})

DECISION_CAPTURE_BOUNDARY: frozenset = frozenset()

DECISION_CAPTURE_ADHOC_KINDS: frozenset = frozenset({"triage"})

KNOWN_DECISION_CAPTURE_GAP: frozenset = frozenset()


def is_known_decision_capture_gap(kind: str) -> bool:
    return kind in KNOWN_DECISION_CAPTURE_GAP


def classify_decision_capture(kind: str) -> tuple:
    advice = (f"decision kind '{kind}' has no wired producer — a judgment seam that "
              f"produces no decision is a silent non-function (write なし = 監査不能). "
              f"Wire a producer that builds/records this kind and call it from the seam, "
              f"or (if this names a conversational-only judgment with no code seam) add it "
              f"to capability_ledger.DECISION_CAPTURE_BOUNDARY to declare the boundary.")
    if is_known_decision_capture_gap(kind):
        return "pending_debt", advice
    return "new_violation", advice


_NOUN_SCOPE = {
    "auth": "L1", "bus": "L1", "channel": "L1", "cloud": "L1", "cycle": "L1",
    "disclose": "L1", "undisclose": "L1", "dm": "L1", "help": "L1",
    "incident": "L1", "init": "L1", "member": "L1", "note": "L1",
    "onboarding": "L1", "operation": "L1", "org": "L1", "resume": "L1",
    "run": "L1", "search": "L1", "session": "L1", "sessions": "L1",
    "machine": "L1",
    "stop": "L1", "trigger": "L1",
    "tool": "L1",
    "doctor": "L1", "update": "L1", "project": "L1",
    "skill": "L1", "migrate": "L1", "reset": "L1",
    "master": "L1",
    "morning": "L1",
    "profile": "L1",
    "attention": "L1",
    "claim": "L2", "doc": "L2", "review": "L2", "status": "L2",
    "summary": "L2", "target": "L2",
    "view": "L2",
    "recap": "L2",
    "deliverable": "L2",
    "deadline": "L2",
    "decision": "L2",
    "milestone": "L2", "task": "L2", "log": "L2", "save": "L2", "sync": "L2",
    "retro": "L2", "entry": "L2", "stuck": "L2",
    "opportunity": "L2", "activity": "L2", "communication": "L2",
    "acquisition": "L2", "phase": "L2",
    "push": "L3", "deploy": "L3", "pr": "L3", "issue": "L3",
    "rollback": "L3",
    "scenario": "L3",
    "account": "L3", "meeting": "L3", "nurturing": "L3",
    "sales": "L3", "contact": "L3", "dossier": "L3", "watch": "L3",
}

_VERB_SCOPE_OVERRIDE: dict = {
    "opportunity_contract_add": "L3",
    "opportunity_contract_sign": "L3",
    "opportunity_contract_list": "L3",
    "opportunity_contract_cancel": "L3",
}


def _noun_from_key(cap_key: str) -> str:
    return (cap_key or "").strip().split("_", 1)[0]


def scope_of(cap_key: str) -> str:
    key = (cap_key or "").strip()
    if key in _VERB_SCOPE_OVERRIDE:
        return _VERB_SCOPE_OVERRIDE[key]
    return _NOUN_SCOPE.get(_noun_from_key(key), "")


def origin_of(cap_key: str) -> str:
    return "beacon-default"


PROFESSIONS = {"dev", "sales", "backoffice"}

_L3_NOUN_PROFESSION = {
    "push": "dev", "deploy": "dev", "pr": "dev",
    "issue": "dev", "rollback": "dev",
    "scenario": "dev",
    "account": "sales", "meeting": "sales", "nurturing": "sales",
    "sales": "sales", "contact": "sales", "dossier": "sales", "watch": "sales",
}

_L4_VERB_PROJECT: dict = {}

_VERB_OWNER_OVERRIDE: dict = {
    "opportunity_contract_add": "sales",
    "opportunity_contract_sign": "sales",
    "opportunity_contract_list": "sales",
    "opportunity_contract_cancel": "sales",
}


def owner_of(cap_key: str) -> str:
    scope = scope_of(cap_key)
    key = (cap_key or "").strip()
    if scope == "L3":
        if key in _VERB_OWNER_OVERRIDE:
            return _VERB_OWNER_OVERRIDE[key]
        return _L3_NOUN_PROFESSION.get(_noun_from_key(cap_key), "")
    if scope == "L4":
        return _L4_VERB_PROJECT.get(key, "")
    return ""


def owner_required(scope: str) -> bool:
    return scope in ("L3", "L4")


def is_profession_shared(scope: str) -> bool:
    return scope in PROFESSION_SHARED_SCOPES


def may_depend(from_scope: str, on_scope: str) -> bool:
    if from_scope == "L0":
        return on_scope in _SCOPE_BREADTH or on_scope == "L0"
    if on_scope == "L0":
        return False
    a, b = _SCOPE_BREADTH.get(from_scope), _SCOPE_BREADTH.get(on_scope)
    if a is None or b is None:
        return False
    return b >= a


def enumerate_live_verbs(commands_path: str = "") -> set:
    return cli_surface.enumerate_cli_verbs(commands_path)


def reconcile(live: Optional[set] = None) -> dict:
    live = enumerate_live_verbs() if live is None else live
    unclassified = sorted(v for v in live if not scope_of(v))
    by_scope: dict = {k: 0 for k in SCOPE_LEVELS}
    for v in live:
        s = scope_of(v)
        if s:
            by_scope[s] = by_scope.get(s, 0) + 1
    return {"unclassified": unclassified, "by_scope": by_scope}


def shipped_l0_verbs(live: Optional[set] = None) -> list:
    live = enumerate_live_verbs() if live is None else live
    return sorted(v for v in live if scope_of(v) == "L0")


def shipped_l0_skills(skills: Optional[list] = None,
                      skills_dir: str = "") -> list:
    names = enumerate_skills(skills_dir) if skills is None else skills
    return sorted(s for s in names if skill_scope_of(s) == "L0")


def reconcile_ownership(live: Optional[set] = None) -> dict:
    live = enumerate_live_verbs() if live is None else live
    unowned = sorted(v for v in live
                     if owner_required(scope_of(v)) and not owner_of(v))
    by_owner: dict = {p: 0 for p in PROFESSIONS}
    by_owner["(shared)"] = 0
    by_owner["(unowned)"] = 0
    for v in live:
        if owner_required(scope_of(v)):
            key = owner_of(v) or "(unowned)"
        else:
            key = "(shared)"
        by_owner[key] = by_owner.get(key, 0) + 1
    return {"unowned": unowned, "by_owner": by_owner}


def summary() -> dict:
    rec = reconcile()
    return {
        "total": sum(rec["by_scope"].values()) + len(rec["unclassified"]),
        "by_scope": rec["by_scope"],
        "unclassified": len(rec["unclassified"]),
    }


_SKILL_PREFIX_SCOPE = (
    ("beacon-sales-", "L3"),
    ("beacon-operation-", "L1"),
    ("beacon-session-", "L1"),
    ("beacon-dm-", "L1"),
    ("beacon-review", "L2"),
    ("_beacon-", "L1"),
)

_SKILL_SCOPE = {
    "beacon-archaeology": "L2", "beacon-bus-armed": "L1", "beacon-cloud": "L1",
    "beacon-deploy": "L3", "beacon-dispatch": "L1",
    "beacon-drift-check": "L1",
    "beacon-scenario-gen": "L3",
    "beacon-incident-report": "L1", "beacon-init": "L1", "beacon-log": "L3",
    "beacon-map": "L2", "beacon-member": "L1", "beacon-note": "L1",
    "beacon-onboard": "L1", "beacon-pr-create": "L3", "beacon-push": "L3",
    "beacon-retro": "L2", "beacon-retrospect": "L2", "beacon-roadmap": "L2",
    "beacon-recap": "L2",
    "beacon-spec": "L2", "beacon-task": "L3", "beacon-vision": "L2",
    "ax-review": "L3", "philosophy-review": "L3", "maintainability-review": "L3",
    "review": "L3",
    "beacon-scope-classify": "L4",
}


def skill_scope_of(skill_name: str) -> str:
    name = (skill_name or "").strip()
    if name in _SKILL_SCOPE:
        return _SKILL_SCOPE[name]
    best, best_len = "", -1
    for prefix, scope in _SKILL_PREFIX_SCOPE:
        if name.startswith(prefix) and len(prefix) > best_len:
            best, best_len = scope, len(prefix)
    return best


_SKILL_OWNER_PREFIX = (("beacon-sales-", "sales"),)
_SKILL_OWNER = {
    "beacon-deploy": "dev", "beacon-log": "dev", "beacon-pr-create": "dev",
    "beacon-push": "dev", "beacon-task": "dev", "beacon-scenario-gen": "dev",
    "ax-review": "dev", "philosophy-review": "dev", "maintainability-review": "dev",
    "review": "dev",
}

_SKILL_PROJECT = {
    "beacon-scope-classify": "beacon",
}


def skill_owner_of(skill_name: str) -> str:
    name = (skill_name or "").strip()
    scope = skill_scope_of(name)
    if scope == "L4":
        return _SKILL_PROJECT.get(name, "")
    if scope != "L3":
        return ""
    if name in _SKILL_OWNER:
        return _SKILL_OWNER[name]
    for prefix, owner in _SKILL_OWNER_PREFIX:
        if name.startswith(prefix):
            return owner
    return ""


def enumerate_skills(skills_dir: str = "") -> list:
    d = skills_dir or os.path.join(_REPO, "skills")
    if not os.path.isdir(d):
        return []
    names = set()
    for f in os.listdir(d):
        full = os.path.join(d, f)
        if f.endswith(".md") and os.path.isfile(full):
            names.add(f[:-3])
        elif os.path.isdir(full) and os.path.isfile(os.path.join(full, "SKILL.md")):
            names.add(f)
    return sorted(names)


def reconcile_skills(skills_dir: str = "") -> dict:
    skills = enumerate_skills(skills_dir)
    unclassified = sorted(s for s in skills if not skill_scope_of(s))
    by_scope: dict = {k: 0 for k in SCOPE_LEVELS}
    for s in skills:
        sc = skill_scope_of(s)
        if sc:
            by_scope[sc] = by_scope.get(sc, 0) + 1
    return {"unclassified": unclassified, "by_scope": by_scope}


def reconcile_skills_ownership(skills_dir: str = "") -> dict:
    skills = enumerate_skills(skills_dir)
    unowned = sorted(s for s in skills
                     if owner_required(skill_scope_of(s)) and not skill_owner_of(s))
    by_owner: dict = {p: 0 for p in PROFESSIONS}
    by_owner["(shared)"] = 0
    by_owner["(unowned)"] = 0
    for s in skills:
        if owner_required(skill_scope_of(s)):
            key = skill_owner_of(s) or "(unowned)"
        else:
            key = "(shared)"
        by_owner[key] = by_owner.get(key, 0) + 1
    return {"unowned": unowned, "by_owner": by_owner}


def _profession_token(name: str) -> str:
    tokens = set((name or "").replace("_", "-").split("-"))
    for p in sorted(PROFESSIONS):
        if p in tokens:
            return p
    return ""


def _scope_edit_sites(kind: str, capability: str, noun: str, scope: str) -> list:
    value = scope or "<L0|L1|L2|L3|L4>"
    if kind == "skill":
        return [{
            "file": "lib/capability_ledger.py",
            "dict": "_SKILL_SCOPE",
            "key": capability,
            "value_hint": value,
            "note": ("or add a longest-wins rule to _SKILL_PREFIX_SCOPE if this "
                     "introduces a family (e.g. ('beacon-<prof>-', 'L3')). "
                     "If L3, ALSO set the owner: _SKILL_OWNER[name] or a "
                     "_SKILL_OWNER_PREFIX tuple; if L4, ALSO set "
                     "_SKILL_PROJECT[name]=<project-id>."),
        }]
    return [{
        "file": "lib/capability_ledger.py",
        "dict": "_NOUN_SCOPE",
        "key": noun,
        "value_hint": value,
        "note": ("classifies EVERY verb under this noun. A per-verb exception "
                 "goes in _VERB_SCOPE_OVERRIDE instead. If L3, ALSO add "
                 "_L3_NOUN_PROFESSION[noun]=<profession>; if L4, "
                 "_L4_VERB_PROJECT[verb]=<project>."),
    }]


def _owner_edit_sites(kind: str, capability: str, noun: str, scope: str) -> list:
    if scope == "L4":
        if kind == "skill":
            return [{"file": "lib/capability_ledger.py", "dict": "_SKILL_PROJECT",
                     "key": capability, "value_hint": "<project-id>",
                     "note": "L4 skill belongs to exactly one project."}]
        return [{"file": "lib/capability_ledger.py", "dict": "_L4_VERB_PROJECT",
                 "key": capability, "value_hint": "<project-id>",
                 "note": "L4 verb belongs to exactly one project."}]
    if kind == "skill":
        return [{"file": "lib/capability_ledger.py", "dict": "_SKILL_OWNER",
                 "key": capability, "value_hint": "<profession>",
                 "note": ("or a _SKILL_OWNER_PREFIX tuple if this is a new "
                          "profession family (e.g. ('beacon-<prof>-', '<prof>')).")}]
    return [{"file": "lib/capability_ledger.py", "dict": "_L3_NOUN_PROFESSION",
             "key": noun, "value_hint": "<profession>",
             "note": "add the profession to PROFESSIONS first if it is new."}]


def propose(live: Optional[set] = None, skills_dir: str = "") -> dict:
    live = enumerate_live_verbs() if live is None else live
    verb_scope_gaps = reconcile(live)["unclassified"]
    verb_owner_gaps = reconcile_ownership(live)["unowned"]
    skill_scope_gaps = reconcile_skills(skills_dir)["unclassified"]
    skill_owner_gaps = reconcile_skills_ownership(skills_dir)["unowned"]

    proposals = []

    for verb in verb_scope_gaps:
        noun = _noun_from_key(verb)
        prof = _profession_token(verb)
        proposals.append({
            "capability": verb, "kind": "verb", "gap": "scope", "noun": noun,
            "known_scope": "",
            "proposed_scope": "L3" if prof else "",
            "proposed_owner": prof,
            "confidence": "high" if prof else "low",
            "rationale": (
                f"noun '{noun}' names profession '{prof}' → L3/{prof} default."
                if prof else
                f"new noun '{noun}' — no scope signal from the name. Decide "
                f"against the menu: is it product-ops (L0), shared substrate (L1), "
                f"a target-abstraction rule (L2), a profession default (L3), or "
                f"one project's (L4)? Reading the handler settles it."),
            "edits": _scope_edit_sites("verb", verb, noun, "L3" if prof else ""),
        })

    for verb in verb_owner_gaps:
        noun = _noun_from_key(verb)
        scope = scope_of(verb)
        prof = _profession_token(verb)
        proposals.append({
            "capability": verb, "kind": "verb", "gap": "owner", "noun": noun,
            "known_scope": scope,
            "proposed_scope": scope,
            "proposed_owner": prof,
            "confidence": "high" if prof else "low",
            "rationale": (
                f"{scope} verb needs an owner; name names '{prof}'."
                if prof else
                f"{scope} capability requires an owner "
                f"({'profession' if scope == 'L3' else 'project'}) — pick from the "
                f"menu; the noun gives no signal."),
            "edits": _owner_edit_sites("verb", verb, noun, scope),
        })

    for skill in skill_scope_gaps:
        prof = _profession_token(skill)
        proposals.append({
            "capability": skill, "kind": "skill", "gap": "scope", "noun": "",
            "known_scope": "",
            "proposed_scope": "L3" if prof else "",
            "proposed_owner": prof,
            "confidence": "high" if prof else "low",
            "rationale": (
                f"skill name contains profession token '{prof}' → L3/{prof}."
                if prof else
                "no profession token — likely L1 (coordination substrate) or L2 "
                "(operates on the shared Target abstraction); decide by what CLI "
                "verbs it drives."),
            "edits": _scope_edit_sites("skill", skill, "", "L3" if prof else ""),
        })

    for skill in skill_owner_gaps:
        scope = skill_scope_of(skill)
        prof = _profession_token(skill)
        proposals.append({
            "capability": skill, "kind": "skill", "gap": "owner", "noun": "",
            "known_scope": scope,
            "proposed_scope": scope,
            "proposed_owner": prof,
            "confidence": "high" if prof else "low",
            "rationale": (
                f"{scope} skill needs an owner; name names '{prof}'."
                if prof else
                f"{scope} skill requires an owner "
                f"({'profession' if scope == 'L3' else 'project'}); no name signal."),
            "edits": _owner_edit_sites("skill", skill, "", scope),
        })

    return {
        "ok": not proposals,
        "gap_count": len(proposals),
        "proposals": proposals,
        "scope_menu": dict(SCOPE_LEVELS),
        "owner_menu": sorted(PROFESSIONS),
        "scanned": {"verbs": len(live),
                    "skills": len(enumerate_skills(skills_dir))},
    }
