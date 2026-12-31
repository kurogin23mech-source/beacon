from __future__ import annotations

from typing import Optional

import disclosure
import master_identity as mi
import work_model

MASTER_REF_FIELD = "master_ref"

_SYSTEM_KEY = "system"
_ACCOUNT_ID_KEY = "master_account_id"
_CONTACT_ID_KEY = "master_contact_id"

BEACON_DEFAULT_SYSTEM = mi.BEACON_DEFAULT_SYSTEM

PENDING_SYNC_FIELD = "master_sync_pending"


def link_account_to_master(account: dict, master_account_id: str, *,
                           system: str = BEACON_DEFAULT_SYSTEM) -> dict:
    if not master_account_id:
        raise ValueError("master_account_id is required to link an account projection")
    account[MASTER_REF_FIELD] = {
        _SYSTEM_KEY: (system or BEACON_DEFAULT_SYSTEM),
        _ACCOUNT_ID_KEY: master_account_id,
    }
    return account[MASTER_REF_FIELD]


def link_contact_to_master(contact: dict, master_contact_id: str,
                           master_account_id: str, *,
                           system: str = BEACON_DEFAULT_SYSTEM) -> dict:
    if not master_contact_id:
        raise ValueError("master_contact_id is required to link a contact projection")
    contact[MASTER_REF_FIELD] = {
        _SYSTEM_KEY: (system or BEACON_DEFAULT_SYSTEM),
        _CONTACT_ID_KEY: master_contact_id,
        _ACCOUNT_ID_KEY: master_account_id or "",
    }
    return contact[MASTER_REF_FIELD]


def account_master_ref(account: dict) -> Optional[dict]:
    ref = (account or {}).get(MASTER_REF_FIELD)
    return dict(ref) if isinstance(ref, dict) and ref.get(_ACCOUNT_ID_KEY) else None


def contact_master_ref(contact: dict) -> Optional[dict]:
    ref = (contact or {}).get(MASTER_REF_FIELD)
    return dict(ref) if isinstance(ref, dict) and ref.get(_CONTACT_ID_KEY) else None


def is_account_linked(account: dict) -> bool:
    return account_master_ref(account) is not None


def linked_master_account_id(account: dict) -> str:
    ref = account_master_ref(account)
    return ref[_ACCOUNT_ID_KEY] if ref else ""


def project_account_to_master(account: dict, *, org_id: str, now: str,
                              system: str = BEACON_DEFAULT_SYSTEM,
                              master_account_id: str = "") -> dict:
    name = str((account or {}).get("name") or (account or {}).get("label") or "").strip()
    return mi.new_master_account(
        name, org_id=org_id, now=now, master_account_id=master_account_id,
        external_ref=mi.new_external_ref(system, ""),
    )


def project_contact_to_master(contact: dict, *, org_id: str, master_account_id: str,
                              now: str, system: str = BEACON_DEFAULT_SYSTEM,
                              master_contact_id: str = "") -> dict:
    c = contact or {}
    name = str(c.get("name") or "").strip()
    return mi.new_master_contact(
        name, org_id=org_id, master_account_id=master_account_id, now=now,
        email=str(c.get("email") or ""), phone=str(c.get("phone") or ""),
        role=str(c.get("role") or ""), master_contact_id=master_contact_id,
        external_ref=mi.new_external_ref(system, ""),
    )


def projection_account_org(account: dict) -> str:
    return str((account or {}).get(disclosure.OWNER_ORG_FIELD) or "")


def _org_matches(master_org: str, expected_org: str) -> bool:
    return bool(master_org) and bool(expected_org) and master_org == expected_org


def resolve_account_identity(account: dict, adapter=None) -> str:
    if adapter is not None and is_account_linked(account):
        rec = adapter.get_account(linked_master_account_id(account))
        if rec and _org_matches(mi.master_account_org_id(rec),
                                projection_account_org(account)):
            return mi.master_account_name(rec)
    return work_model.target_label(account or {})


def resolve_contact_identity(contact: dict, adapter=None, *, expected_org: str = "") -> dict:
    ref = contact_master_ref(contact)
    if adapter is not None and ref:
        rec = adapter.get_contact(ref[_CONTACT_ID_KEY])
        if rec and _org_matches(mi.master_contact_org_id(rec), expected_org):
            return {k: str(rec.get(k) or "") for k in ("name", "email", "phone", "role")}
    c = contact or {}
    return {k: str(c.get(k) or "") for k in ("name", "email", "phone", "role")}


def account_read_view(account: dict, adapter=None, extra: Optional[dict] = None) -> dict:
    account_org = projection_account_org(account)
    name = resolve_account_identity(account, adapter)
    contacts = [
        {**c, **resolve_contact_identity(c, adapter, expected_org=account_org)}
        for c in ((account or {}).get("contacts") or [])
    ]
    return {**(account or {}), **(extra or {}),
            "name": name, "label": name, "contacts": contacts}


def link_new_account_to_master(account: dict, adapter, *, org_id: str, now: str,
                               system: str = BEACON_DEFAULT_SYSTEM) -> dict:
    owner_org = projection_account_org(account)
    if owner_org and org_id and owner_org != org_id:
        raise ValueError(
            f"same-org linking violation: account owner_org={owner_org!r} != "
            f"link org_id={org_id!r} (ms-111 e-3622)")
    existing = account_master_ref(account)
    if existing:
        rec = adapter.get_account(existing[_ACCOUNT_ID_KEY])
        if rec:
            return rec
    master = project_account_to_master(account, org_id=org_id, now=now, system=system)
    saved = adapter.put_account(master, now=now)
    link_account_to_master(account, saved[mi.MASTER_ACCOUNT_ID_FIELD], system=system)
    return saved


def link_new_contact_to_master(contact: dict, adapter, *, org_id: str,
                               master_account_id: str, now: str,
                               system: str = BEACON_DEFAULT_SYSTEM) -> dict:
    existing = contact_master_ref(contact)
    if existing:
        rec = adapter.get_contact(existing[_CONTACT_ID_KEY])
        if rec:
            return rec
    master = project_contact_to_master(contact, org_id=org_id,
                                       master_account_id=master_account_id,
                                       now=now, system=system)
    saved = adapter.put_contact(master, now=now)
    link_contact_to_master(contact, saved[mi.MASTER_CONTACT_ID_FIELD],
                           master_account_id, system=system)
    return saved


def link_project_accounts(project_data: dict, adapter, *, org_id: str, now: str,
                          system: str = BEACON_DEFAULT_SYSTEM) -> dict:
    linked_accounts = 0
    linked_contacts = 0
    skipped: list = []
    for acc in ((project_data or {}).get("accounts") or []):
        was_linked = is_account_linked(acc)
        try:
            link_new_account_to_master(acc, adapter, org_id=org_id, now=now, system=system)
        except ValueError as exc:
            skipped.append((str((acc or {}).get("id") or ""), str(exc)))
            continue
        if not is_account_linked(acc):
            continue
        if not was_linked:
            linked_accounts += 1
        master_account_id = linked_master_account_id(acc)
        for contact in ((acc.get("contacts") or [])):
            was_c_linked = bool(contact_master_ref(contact))
            try:
                link_new_contact_to_master(
                    contact, adapter, org_id=org_id,
                    master_account_id=master_account_id, now=now, system=system)
            except ValueError as exc:
                skipped.append((str((contact or {}).get("id") or ""), str(exc)))
                continue
            if not was_c_linked and bool(contact_master_ref(contact)):
                linked_contacts += 1
    return {"linked_accounts": linked_accounts,
            "linked_contacts": linked_contacts,
            "skipped": skipped}


def write_through_account_name(account: dict, adapter, new_name: str, *,
                               now: str) -> Optional[dict]:
    if adapter is None or not is_account_linked(account):
        return None
    name = str(new_name or "").strip()
    if not name:
        raise ValueError("write-through name cannot be empty")
    rec = adapter.get_account(linked_master_account_id(account))
    if not rec:
        return None
    if not _org_matches(mi.master_account_org_id(rec), projection_account_org(account)):
        raise ValueError(
            "cross-org write-through refused: master org != account owner_org "
            "(ms-111 e-3622)")
    return adapter.put_account({**rec, "name": name}, now=now)


def apply_master_name_sync(adapter, *, master_account_id: str, new_name: str,
                           sender_org_ids, now: str):
    name = str(new_name or "").strip()
    if not master_account_id or not name:
        return None, "empty_or_no_id"
    rec = adapter.get_account(master_account_id)
    if not rec:
        return None, "unknown_master"
    master_org = mi.master_account_org_id(rec)
    if not master_org or master_org not in (sender_org_ids or set()):
        return None, "not_authorized"
    return adapter.put_account({**rec, "name": name}, now=now), ""


def master_sync_payload(account: dict, new_name: str) -> Optional[dict]:
    if not is_account_linked(account):
        return None
    name = str(new_name or "").strip()
    if not name:
        return None
    return {
        "kind": "master_sync",
        "entity": "account",
        "master_account_id": linked_master_account_id(account),
        "new_name": name,
        "org_id": projection_account_org(account),
    }


def mark_sync_pending(account: dict, new_name: str) -> None:
    name = str(new_name or "").strip()
    if not name or not is_account_linked(account):
        return
    account[PENDING_SYNC_FIELD] = {
        "new_name": name,
        "master_account_id": linked_master_account_id(account),
    }


def clear_sync_pending(account: dict) -> None:
    if isinstance(account, dict):
        account.pop(PENDING_SYNC_FIELD, None)


def sync_pending_name(account: dict) -> str:
    p = (account or {}).get(PENDING_SYNC_FIELD)
    return str(p.get("new_name") or "").strip() if isinstance(p, dict) else ""


def is_sync_pending(account: dict) -> bool:
    return bool(sync_pending_name(account))


def pending_sync_accounts(project_data) -> list:
    return [acc for acc in ((project_data or {}).get("accounts") or [])
            if is_sync_pending(acc)]


def sync_master_name_into_projection(project_data, master_account_id: str,
                                     new_name: str) -> bool:
    name = str(new_name or "").strip()
    if not name or not master_account_id:
        return False
    for acc in (project_data or {}).get("accounts", []) or []:
        if linked_master_account_id(acc) == master_account_id:
            pending = sync_pending_name(acc)
            if pending and pending != name:
                return False
            if pending and pending == name:
                clear_sync_pending(acc)
                if work_model.target_label(acc) == name:
                    return True
            if work_model.target_label(acc) == name:
                return False
            work_model.set_target_label(acc, name, dual_write=True)
            return True
    return False
