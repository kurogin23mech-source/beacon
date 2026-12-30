from __future__ import annotations

from typing import Iterable, Optional

AGENT_CLIENT = "client"
AGENT_BACKEND = "backend"
VALID_AGENT_KINDS = {AGENT_CLIENT, AGENT_BACKEND}


def make_principal(
    user_id: str,
    org_id: str = "",
    *,
    agent_kind: str = AGENT_CLIENT,
    declared_scope: Optional[Iterable[str]] = None,
    focus: Optional[str] = None,
) -> dict:
    if agent_kind not in VALID_AGENT_KINDS:
        raise ValueError(
            f"invalid agent_kind: {agent_kind!r} (valid: {sorted(VALID_AGENT_KINDS)})"
        )
    return {
        "user_id": user_id,
        "org_id": org_id,
        "agent_kind": agent_kind,
        "declared_scope": list(declared_scope) if declared_scope is not None else None,
        "focus": focus,
    }


def client_effective_scope(
    principal: dict,
    participation: Iterable[str],
) -> set[str]:
    eff = set(participation or ())
    declared = principal.get("declared_scope")
    if declared is not None:
        eff &= set(declared)
    focus = principal.get("focus")
    if focus is not None:
        eff &= {focus}
    return eff


def backend_effective_scope(
    service_grant: Iterable[str],
    work_unit_scope: Iterable[str],
    originating_scope: Iterable[str],
) -> set[str]:
    return set(service_grant or ()) & set(work_unit_scope or ()) & set(originating_scope or ())


def effective_scope(
    principal: dict,
    *,
    participation: Optional[Iterable[str]] = None,
    service_grant: Optional[Iterable[str]] = None,
    work_unit_scope: Optional[Iterable[str]] = None,
    originating_scope: Optional[Iterable[str]] = None,
) -> set[str]:
    if principal.get("agent_kind") == AGENT_BACKEND:
        return backend_effective_scope(
            service_grant or (), work_unit_scope or (), originating_scope or ()
        )
    return client_effective_scope(principal, participation or ())


def can_access_project(effective: Iterable[str], project_id: str) -> bool:
    return bool(project_id) and project_id in set(effective or ())


def make_service_identity(
    service_id: str,
    service_grant: Iterable[str],
    *,
    org_id: str = "",
) -> dict:
    if not service_id:
        raise ValueError("service_id must be non-empty")
    return {
        "service_id": service_id,
        "service_grant": sorted(set(service_grant or ())),
        "org_id": org_id,
    }


def _require_service_identity(service_identity: dict) -> dict:
    if (
        not isinstance(service_identity, dict)
        or not service_identity.get("service_id")
        or "service_grant" not in service_identity
    ):
        raise ValueError("service_identity must be built via make_service_identity")
    return service_identity


def backend_principal(
    service_identity: dict,
    *,
    work_unit_scope: Iterable[str],
    delegating_user_id: str = "",
    focus: Optional[str] = None,
) -> dict:
    _require_service_identity(service_identity)
    p = make_principal(
        delegating_user_id,
        service_identity.get("org_id", ""),
        agent_kind=AGENT_BACKEND,
        declared_scope=work_unit_scope,
        focus=focus,
    )
    p["service_id"] = service_identity["service_id"]
    return p


def backend_work_unit_effective_scope(
    service_identity: dict,
    work_unit_scope: Iterable[str],
    originating_scope: Iterable[str],
) -> set[str]:
    _require_service_identity(service_identity)
    return backend_effective_scope(
        service_identity["service_grant"],
        work_unit_scope,
        originating_scope,
    )
