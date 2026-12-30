from __future__ import annotations

from typing import Iterable

PROJECT_LINKS_FIELD = "project_links"

OWNER_ORG_FIELD = "owner_org_id"


def resource_project_links(resource: dict) -> set[str]:
    if not resource:
        return set()
    return set(resource.get(PROJECT_LINKS_FIELD) or ())


def can_disclose(resource: dict, effective_scope: Iterable[str]) -> bool:
    links = resource_project_links(resource)
    if not links:
        return False
    return bool(links & set(effective_scope or ()))


def filter_disclosable(resources: Iterable[dict], effective_scope: Iterable[str]) -> list[dict]:
    eff = set(effective_scope or ())
    return [r for r in resources if can_disclose(r, eff)]


def link_resource_to_project(resource: dict, project_id: str) -> bool:
    if not project_id:
        raise ValueError("project_id is required to link a resource")
    links = resource.setdefault(PROJECT_LINKS_FIELD, [])
    if project_id in links:
        return False
    links.append(project_id)
    return True


def unlink_resource_from_project(resource: dict, project_id: str) -> bool:
    links = resource.get(PROJECT_LINKS_FIELD) or []
    if project_id not in links:
        return False
    resource[PROJECT_LINKS_FIELD] = [p for p in links if p != project_id]
    return True


def compose_inter_agent_disclosure(
    resources: Iterable[dict],
    requester_effective_scope: Iterable[str],
    *,
    sensitivity_gate=None,
) -> list[dict]:
    visible = filter_disclosable(resources, requester_effective_scope)
    if sensitivity_gate is None:
        return visible
    return [r for r in visible if sensitivity_gate(r)]
