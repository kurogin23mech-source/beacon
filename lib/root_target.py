from __future__ import annotations

import occupation
import work_model


ROOT_TARGET_KIND = "root"

ROOT_STATUS_TODO = work_model.TODO_STATUS
ROOT_STATUS_ACTIVE = "active"

ROOT_NARRATIVE_KEYS = ("objective", "summary")

ROOT_TARGET_ARMS = {
    "kind": ROOT_TARGET_KIND,
    "phase_ball": None,
    "state_model": None,
    "work_item_arm": {
        "arm": None,
        "item_type": "target",
        "via": "occupation.iter_target_records",
    },
    "evidence_arms": [],
    "decision": {
        "kind": "completion_approval",
        "via": "child_completion",
    },
    "deliverable": {
        "kind": "achievement",
    },
}


def root_target_arms(data: dict | None = None) -> dict:
    return {
        "kind": ROOT_TARGET_ARMS["kind"],
        "phase_ball": ROOT_TARGET_ARMS["phase_ball"],
        "state_model": ROOT_TARGET_ARMS["state_model"],
        "work_item_arm": dict(ROOT_TARGET_ARMS["work_item_arm"]),
        "evidence_arms": list(ROOT_TARGET_ARMS["evidence_arms"]),
        "decision": dict(ROOT_TARGET_ARMS["decision"]),
        "deliverable": dict(ROOT_TARGET_ARMS["deliverable"]),
    }


def _root_status(total_children: int) -> str:
    if total_children == 0:
        return ROOT_STATUS_TODO
    return ROOT_STATUS_ACTIVE


def root_narrative(data: dict) -> dict:
    return {k: data.get(k, "") for k in ROOT_NARRATIVE_KEYS}


def synthesized_projection(data: dict) -> dict:
    rows = occupation.project_targets(data)
    done = sum(1 for r in rows if work_model.is_done(r))
    open_count = sum(1 for r in rows if work_model.is_open(r))
    return {
        "targets": rows,
        "counts": {
            "total": len(rows),
            "done": done,
            "open": open_count,
        },
        "deliverables": occupation.project_deliverables(data),
    }


def child_target_ids(data: dict) -> set:
    return {r.get("id") for r in occupation.project_targets(data) if r.get("id")}


def doc_rolls_up_to_root(meta: dict, child_ids: set | None = None,
                         *, data: dict | None = None) -> bool:
    t = work_model.doc_target(meta)
    if t == "" or t == ROOT_TARGET_KIND:
        return True
    if child_ids is None:
        if data is None:
            raise ValueError(
                "doc_rolls_up_to_root needs child_ids or data to resolve the "
                "root's descendant Targets; passing neither would silently drop "
                "every child-Target doc from the rollup.")
        child_ids = child_target_ids(data)
    return t in child_ids


def project_as_root_target(data: dict) -> dict:
    projection = synthesized_projection(data)
    counts = projection["counts"]
    return {
        "id": ROOT_TARGET_KIND,
        "label": data.get("name", ""),
        "status": _root_status(counts["total"]),
        "kind": ROOT_TARGET_KIND,
        "work_items_total": counts["total"],
        "work_items_done": counts["done"],
        "work_items_open": counts["open"],
        "profession": occupation.resolve_profession(data),
        "arms": root_target_arms(data),
        "projection": projection,
        "narrative": root_narrative(data),
    }


def set_root_label(data: dict, new_label: str) -> None:
    data["name"] = new_label


def set_root_archived(data: dict, archived: bool) -> None:
    data["archived"] = bool(archived)


