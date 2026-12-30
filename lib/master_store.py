from __future__ import annotations

import abc
from typing import Optional, Protocol

import master_identity as mi
import work_base

ENTITY_MASTER_ACCOUNTS = "master_accounts"
ENTITY_MASTER_CONTACTS = "master_contacts"


class MasterPersistence(Protocol):
    def get(self, entity: str, pk: str) -> Optional[dict]: ...

    def put(self, entity: str, pk: str, data: dict) -> None: ...

    def scan(self, entity: str) -> list[dict]: ...


class InMemoryMasterStore:
    def __init__(self) -> None:
        self._data: dict[str, dict[str, dict]] = {}

    def get(self, entity: str, pk: str) -> Optional[dict]:
        row = self._data.get(entity, {}).get(pk)
        return dict(row) if row is not None else None

    def put(self, entity: str, pk: str, data: dict) -> None:
        self._data.setdefault(entity, {})[pk] = dict(data)

    def scan(self, entity: str) -> list[dict]:
        return [dict(v) for v in self._data.get(entity, {}).values()]


class MasterIdentityAdapter(abc.ABC):
    @abc.abstractmethod
    def put_account(self, account: dict, *, now: str = "") -> dict:
        pass

    @abc.abstractmethod
    def get_account(self, master_account_id: str) -> Optional[dict]:
        pass

    @abc.abstractmethod
    def list_accounts(self, org_id: str) -> list[dict]:
        pass

    @abc.abstractmethod
    def put_contact(self, contact: dict, *, now: str = "") -> dict:
        pass

    @abc.abstractmethod
    def get_contact(self, master_contact_id: str) -> Optional[dict]:
        pass

    @abc.abstractmethod
    def list_contacts(self, master_account_id: str) -> list[dict]:
        pass

    @abc.abstractmethod
    def resolve_by_external_ref(self, org_id: str, system: str, ref_id: str) -> Optional[dict]:
        pass


class BeaconDefaultAdapter(MasterIdentityAdapter):
    def __init__(self, persistence: MasterPersistence) -> None:
        self._db = persistence

    def put_account(self, account: dict, *, now: str = "") -> dict:
        record = self._prepare_write(account, kind="account", now=now)
        self._db.put(ENTITY_MASTER_ACCOUNTS, record[mi.MASTER_ACCOUNT_ID_FIELD], record)
        return record

    def get_account(self, master_account_id: str) -> Optional[dict]:
        if not master_account_id:
            return None
        return self._db.get(ENTITY_MASTER_ACCOUNTS, master_account_id)

    def list_accounts(self, org_id: str) -> list[dict]:
        if not org_id:
            return []
        rows = [r for r in self._db.scan(ENTITY_MASTER_ACCOUNTS)
                if mi.master_account_org_id(r) == org_id]
        return _sorted_by_created(rows)

    def resolve_by_external_ref(self, org_id: str, system: str, ref_id: str) -> Optional[dict]:
        if not org_id or not system or not ref_id:
            return None
        for r in self._db.scan(ENTITY_MASTER_ACCOUNTS):
            if mi.master_account_org_id(r) != org_id:
                continue
            ref = mi.master_external_ref(r)
            if ref.get("system") == system and ref.get("ref_id") == ref_id:
                return r
        return None

    def put_contact(self, contact: dict, *, now: str = "") -> dict:
        record = self._prepare_write(contact, kind="contact", now=now)
        self._db.put(ENTITY_MASTER_CONTACTS, record[mi.MASTER_CONTACT_ID_FIELD], record)
        return record

    def get_contact(self, master_contact_id: str) -> Optional[dict]:
        if not master_contact_id:
            return None
        return self._db.get(ENTITY_MASTER_CONTACTS, master_contact_id)

    def list_contacts(self, master_account_id: str) -> list[dict]:
        if not master_account_id:
            return []
        rows = [r for r in self._db.scan(ENTITY_MASTER_CONTACTS)
                if mi.master_contact_parent_id(r) == master_account_id]
        return _sorted_by_created(rows)

    def _prepare_write(self, record: dict, *, kind: str, now: str) -> dict:
        mi.assert_identity_only(record, kind=kind)
        out = dict(record)
        stamp = now or work_base.now_iso()
        id_field = (mi.MASTER_ACCOUNT_ID_FIELD if kind == "account"
                    else mi.MASTER_CONTACT_ID_FIELD)
        entity = (ENTITY_MASTER_ACCOUNTS if kind == "account"
                  else ENTITY_MASTER_CONTACTS)
        existing = self._db.get(entity, out.get(id_field, ""))
        if existing and existing.get("created_at"):
            out["created_at"] = existing["created_at"]
        elif not out.get("created_at"):
            out["created_at"] = stamp
        out["updated_at"] = stamp
        return out


def _sorted_by_created(rows: list[dict]) -> list[dict]:
    return sorted(
        rows,
        key=lambda r: (r.get("created_at", ""), r.get("updated_at", "")),
        reverse=True,
    )
