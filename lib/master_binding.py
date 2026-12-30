from __future__ import annotations

import master_identity as mi
import org as org_mod

WIRED_TO_PRODUCTION = True

MASTER_BINDING_FIELD = "master_binding"
_SYSTEM_KEY = "system"
_ORG_ID_KEY = "org_id"

BEACON_DEFAULT_SYSTEM = mi.BEACON_DEFAULT_SYSTEM


def default_master_binding(project: dict) -> dict:
    return {
        _SYSTEM_KEY: BEACON_DEFAULT_SYSTEM,
        _ORG_ID_KEY: org_mod.project_org_id(project),
    }


def normalize_master_binding(value: object, project: dict) -> dict:
    base = default_master_binding(project)
    if not isinstance(value, dict):
        return base
    system = str(value.get(_SYSTEM_KEY) or base[_SYSTEM_KEY]).strip() or base[_SYSTEM_KEY]
    org_id = str(value.get(_ORG_ID_KEY) or base[_ORG_ID_KEY]).strip()
    return {_SYSTEM_KEY: system, _ORG_ID_KEY: org_id}


def resolve_master_binding(project: dict) -> dict:
    return normalize_master_binding((project or {}).get(MASTER_BINDING_FIELD), project or {})


def ensure_master_binding(project: dict) -> dict:
    resolved = resolve_master_binding(project)
    project[MASTER_BINDING_FIELD] = resolved
    return resolved


def set_master_binding(project: dict, *, system: str = "", org_id: str = "") -> dict:
    current = resolve_master_binding(project)
    new = {
        _SYSTEM_KEY: (system or "").strip() or current[_SYSTEM_KEY],
        _ORG_ID_KEY: (org_id or "").strip() or current[_ORG_ID_KEY],
    }
    if not new[_SYSTEM_KEY]:
        raise ValueError("master_binding.system cannot be empty")
    project[MASTER_BINDING_FIELD] = new
    return new


def is_beacon_default(project: dict) -> bool:
    return resolve_master_binding(project)[_SYSTEM_KEY] == BEACON_DEFAULT_SYSTEM


def master_binding_system(project: dict) -> str:
    return resolve_master_binding(project)[_SYSTEM_KEY]


def master_binding_org_id(project: dict) -> str:
    return resolve_master_binding(project)[_ORG_ID_KEY]
