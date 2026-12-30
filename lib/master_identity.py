from __future__ import annotations

import secrets
from typing import Optional

_MASTER_ACCOUNT_PREFIX = "macc-"
_MASTER_CONTACT_PREFIX = "mcon-"

BEACON_DEFAULT_SYSTEM = "beacon-default"

MASTER_ACCOUNT_ID_FIELD = "master_account_id"
MASTER_CONTACT_ID_FIELD = "master_contact_id"
ORG_ID_FIELD = "org_id"
EXTERNAL_REF_FIELD = "external_ref"

MASTER_ACCOUNT_ALLOWED_FIELDS = frozenset({
    MASTER_ACCOUNT_ID_FIELD,
    ORG_ID_FIELD,
    "name",
    EXTERNAL_REF_FIELD,
    "created_at",
    "updated_at",
})
MASTER_CONTACT_ALLOWED_FIELDS = frozenset({
    MASTER_CONTACT_ID_FIELD,
    MASTER_ACCOUNT_ID_FIELD,
    ORG_ID_FIELD,
    "name",
    "email",
    "phone",
    "role",
    EXTERNAL_REF_FIELD,
    "created_at",
    "updated_at",
})


def mint_master_account_id() -> str:
    return f"{_MASTER_ACCOUNT_PREFIX}{secrets.token_hex(6)}"


def mint_master_contact_id() -> str:
    return f"{_MASTER_CONTACT_PREFIX}{secrets.token_hex(6)}"


def is_master_account_id(value: str) -> bool:
    return isinstance(value, str) and value.startswith(_MASTER_ACCOUNT_PREFIX)


def is_master_contact_id(value: str) -> bool:
    return isinstance(value, str) and value.startswith(_MASTER_CONTACT_PREFIX)


def new_external_ref(system: str = BEACON_DEFAULT_SYSTEM, ref_id: str = "") -> dict:
    if not system or not system.strip():
        raise ValueError("external_ref.system is required")
    return {"system": system.strip(), "ref_id": (ref_id or "").strip()}


def normalize_external_ref(value: object) -> dict:
    if isinstance(value, dict):
        system = str(value.get("system") or BEACON_DEFAULT_SYSTEM).strip()
        ref_id = str(value.get("ref_id") or "").strip()
        return {"system": system or BEACON_DEFAULT_SYSTEM, "ref_id": ref_id}
    if isinstance(value, str) and value.strip():
        return {"system": BEACON_DEFAULT_SYSTEM, "ref_id": value.strip()}
    return {"system": BEACON_DEFAULT_SYSTEM, "ref_id": ""}


def new_master_account(
    name: str,
    *,
    org_id: str,
    now: str,
    external_ref: Optional[dict] = None,
    master_account_id: str = "",
) -> dict:
    if not name or not name.strip():
        raise ValueError("master account name is required")
    if not org_id or not org_id.strip():
        raise ValueError("org_id is required to bind a master account (SPEC §8)")
    ref = normalize_external_ref(external_ref) if external_ref is not None \
        else new_external_ref(BEACON_DEFAULT_SYSTEM, "")
    record = {
        MASTER_ACCOUNT_ID_FIELD: master_account_id or mint_master_account_id(),
        ORG_ID_FIELD: org_id.strip(),
        "name": name.strip(),
        EXTERNAL_REF_FIELD: ref,
        "created_at": now,
        "updated_at": now,
    }
    assert_identity_only(record, kind="account")
    return record


def new_master_contact(
    name: str,
    *,
    org_id: str,
    master_account_id: str,
    now: str,
    email: str = "",
    phone: str = "",
    role: str = "",
    external_ref: Optional[dict] = None,
    master_contact_id: str = "",
) -> dict:
    if not name or not name.strip():
        raise ValueError("master contact name is required")
    if not org_id or not org_id.strip():
        raise ValueError("org_id is required to bind a master contact (SPEC §8)")
    if not master_account_id or not master_account_id.strip():
        raise ValueError("master_account_id (parent company) is required for a contact")
    ref = normalize_external_ref(external_ref) if external_ref is not None \
        else new_external_ref(BEACON_DEFAULT_SYSTEM, "")
    record = {
        MASTER_CONTACT_ID_FIELD: master_contact_id or mint_master_contact_id(),
        MASTER_ACCOUNT_ID_FIELD: master_account_id.strip(),
        ORG_ID_FIELD: org_id.strip(),
        "name": name.strip(),
        "email": (email or "").strip(),
        "phone": (phone or "").strip(),
        "role": (role or "").strip(),
        EXTERNAL_REF_FIELD: ref,
        "created_at": now,
        "updated_at": now,
    }
    assert_identity_only(record, kind="contact")
    return record


def assert_identity_only(record: dict, *, kind: str) -> dict:
    if kind == "account":
        allowed = MASTER_ACCOUNT_ALLOWED_FIELDS
    elif kind == "contact":
        allowed = MASTER_CONTACT_ALLOWED_FIELDS
    else:
        raise ValueError(f"unknown master identity kind '{kind}' (account or contact)")
    extra = set(record.keys()) - set(allowed)
    if extra:
        raise ValueError(
            f"master {kind} must be identity-only; got work/unknown fields "
            f"{sorted(extra)} (SPEC §3 薄いマスター). Keep work data in the projection."
        )
    return record


def is_identity_only(record: dict, *, kind: str) -> bool:
    try:
        assert_identity_only(record, kind=kind)
        return True
    except ValueError:
        return False


def master_account_org_id(record: dict) -> str:
    return str((record or {}).get(ORG_ID_FIELD) or "")


def master_account_name(record: dict) -> str:
    return str((record or {}).get("name") or "")


def master_external_ref(record: dict) -> dict:
    return normalize_external_ref((record or {}).get(EXTERNAL_REF_FIELD))


def master_contact_parent_id(record: dict) -> str:
    return str((record or {}).get(MASTER_ACCOUNT_ID_FIELD) or "")


def master_contact_org_id(record: dict) -> str:
    return str((record or {}).get(ORG_ID_FIELD) or "")
