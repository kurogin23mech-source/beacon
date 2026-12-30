from __future__ import annotations

from typing import Iterable, Optional

CYCLES: tuple[str, ...] = ("push", "deploy", "retro", "operation", "release")


def _push_active(project: dict, _documents: Optional[list] = None) -> bool:
    return len(project.get("pushes", []) or []) > 0


def _deploy_active(project: dict, _documents: Optional[list] = None) -> bool:
    if len(project.get("deployments", []) or []) > 0:
        return True
    return len(project.get("deploys", []) or []) > 0


def _retro_active(project: dict, documents: Optional[list] = None) -> bool:
    docs = documents
    if docs is None:
        docs = project.get("documents") or []
    for d in docs:
        if d.get("scope") == "retro":
            return True
    return False


def _operation_active(project: dict, _documents: Optional[list] = None) -> bool:
    for op in project.get("operations", []) or []:
        if op.get("status") == "open":
            return True
    return False


def _release_active(project: dict, documents: Optional[list] = None) -> bool:
    if project.get("version_rules"):
        return True
    if len(project.get("releases", []) or []) > 0:
        return True
    docs = documents if documents is not None else (project.get("documents") or [])
    for d in docs:
        if d.get("scope") != "core":
            continue
        if d.get("doc_id") == "version-rules" or d.get("slug") == "version-rules":
            return True
    return False


_PREDICATES = {
    "push": _push_active,
    "deploy": _deploy_active,
    "retro": _retro_active,
    "operation": _operation_active,
    "release": _release_active,
}


def _last_iso_date(entries: Iterable[dict], date_keys: tuple[str, ...]) -> Optional[str]:
    best: Optional[str] = None
    for e in entries:
        for k in date_keys:
            v = e.get(k)
            if isinstance(v, str) and v:
                if best is None or v > best:
                    best = v
                break
    return best


def _push_last(project: dict, _documents: Optional[list] = None) -> Optional[str]:
    return _last_iso_date(
        project.get("pushes", []) or [],
        ("pushed_at", "created_at", "date"),
    )


def _deploy_last(project: dict, _documents: Optional[list] = None) -> Optional[str]:
    return _last_iso_date(
        project.get("deployments", []) or project.get("deploys", []) or [],
        ("deployed_at", "created_at", "date"),
    )


def _retro_last(project: dict, documents: Optional[list] = None) -> Optional[str]:
    docs = documents if documents is not None else (project.get("documents") or [])
    return _last_iso_date(
        [d for d in docs if d.get("scope") == "retro"],
        ("updated_at", "created_at"),
    )


def _operation_last(project: dict, _documents: Optional[list] = None) -> Optional[str]:
    best: Optional[str] = None
    for op in project.get("operations", []) or []:
        if op.get("status") != "open":
            continue
        for e in op.get("entries", []) or []:
            if e.get("type") == "run_record":
                v = e.get("date") or e.get("created_at")
                if isinstance(v, str) and v:
                    if best is None or v > best:
                        best = v
        v = op.get("opened_at")
        if isinstance(v, str) and v:
            if best is None or v > best:
                best = v
    return best


def _release_last(project: dict, documents: Optional[list] = None) -> Optional[str]:
    rel_last = _last_iso_date(
        project.get("releases", []) or [],
        ("released_at", "created_at", "date"),
    )
    if rel_last is not None:
        return rel_last
    return _push_last(project)


_LAST_DATE = {
    "push": _push_last,
    "deploy": _deploy_last,
    "retro": _retro_last,
    "operation": _operation_last,
    "release": _release_last,
}


def is_cycle_active(
    project: dict,
    cycle: str,
    documents: Optional[list] = None,
) -> bool:
    if cycle not in _PREDICATES:
        raise ValueError(
            f"Unknown cycle: {cycle!r}. Expected one of {CYCLES}."
        )
    return _PREDICATES[cycle](project, documents)


def list_active_cycles(
    project: dict,
    documents: Optional[list] = None,
) -> list[str]:
    return [c for c in CYCLES if _PREDICATES[c](project, documents)]


def list_inactive_cycles(
    project: dict,
    documents: Optional[list] = None,
) -> list[str]:
    return [c for c in CYCLES if not _PREDICATES[c](project, documents)]


def cycle_last_action_date(
    project: dict,
    cycle: str,
    documents: Optional[list] = None,
) -> Optional[str]:
    if cycle not in _LAST_DATE:
        raise ValueError(
            f"Unknown cycle: {cycle!r}. Expected one of {CYCLES}."
        )
    return _LAST_DATE[cycle](project, documents)


def cycle_status_snapshot(
    project: dict,
    documents: Optional[list] = None,
) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for c in CYCLES:
        out[c] = {
            "active": _PREDICATES[c](project, documents),
            "last_action_date": _LAST_DATE[c](project, documents),
        }
    return out
