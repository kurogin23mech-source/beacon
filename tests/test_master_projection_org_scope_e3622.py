from __future__ import annotations

import os
import sys

import pytest

THIS = os.path.dirname(__file__)
sys.path.insert(0, os.path.normpath(os.path.join(THIS, "..", "lib")))

import disclosure
import master_identity as mi
import master_projection as mp
import master_store as ms
import sales_entities

ORG_A = "org-p-a"
ORG_B = "org-p-b"
T1 = "2026-07-27T01:00:00+00:00"


@pytest.fixture
def adapter():
    return ms.BeaconDefaultAdapter(ms.InMemoryMasterStore())


def _linked_account(adapter, *, org):
    data = {"accounts": []}
    sales_entities.account_add(data, "Acme", owner_org_id=org, created_at=T1,
                               master_adapter=adapter)
    return data["accounts"][-1]


def test_same_org_link_returns_master_name(adapter):
    acc = _linked_account(adapter, org=ORG_A)
    rec = adapter.get_account(mp.linked_master_account_id(acc))
    rec["name"] = "Acme Inc."
    adapter.put_account(rec, now=T1)
    acc["name"] = "Acme"
    assert mp.resolve_account_identity(acc, adapter) == "Acme Inc."


def test_cross_org_master_is_not_leaked_falls_back_to_projection(adapter):
    m_b = mi.new_master_account("SECRET-B", org_id=ORG_B, now=T1, master_account_id="macc-b")
    adapter.put_account(m_b, now=T1)
    acc = {"id": "acc-1", "name": "Acme-A", "label": "Acme-A",
           disclosure.OWNER_ORG_FIELD: ORG_A, "contacts": []}
    mp.link_account_to_master(acc, "macc-b")
    assert mp.resolve_account_identity(acc, adapter) == "Acme-A"


def test_projection_without_owner_org_falls_back_even_if_linked(adapter):
    m = mi.new_master_account("MasterName", org_id=ORG_A, now=T1, master_account_id="macc-x")
    adapter.put_account(m, now=T1)
    acc = {"id": "acc-2", "name": "ProjName", "label": "ProjName", "contacts": []}
    mp.link_account_to_master(acc, "macc-x")
    assert mp.resolve_account_identity(acc, adapter) == "ProjName"


def test_contact_same_org_returns_master(adapter):
    data = {"accounts": []}
    sales_entities.account_add(data, "Acme", owner_org_id=ORG_A, created_at=T1,
                               master_adapter=adapter)
    acc = data["accounts"][-1]
    c = sales_entities.contact_add(data, acc["id"], "Bob", role="CTO",
                                   master_adapter=adapter, now=T1)
    ident = mp.resolve_contact_identity(c, adapter, expected_org=ORG_A)
    assert ident["name"] == "Bob" and ident["role"] == "CTO"


def test_contact_cross_org_falls_back(adapter):
    m_c = mi.new_master_contact("SECRET-C", org_id=ORG_B, master_account_id="macc-b",
                                now=T1, master_contact_id="mct-b")
    adapter.put_contact(m_c, now=T1)
    contact = {"name": "Proj-Bob", "role": "eng", "email": "", "phone": ""}
    mp.link_contact_to_master(contact, "mct-b", "macc-b")
    ident = mp.resolve_contact_identity(contact, adapter, expected_org=ORG_A)
    assert ident["name"] == "Proj-Bob"


def test_contact_empty_expected_org_falls_back(adapter):
    m_c = mi.new_master_contact("MasterBob", org_id=ORG_A, master_account_id="macc-a",
                                now=T1, master_contact_id="mct-a")
    adapter.put_contact(m_c, now=T1)
    contact = {"name": "ProjBob", "role": "", "email": "", "phone": ""}
    mp.link_contact_to_master(contact, "mct-a", "macc-a")
    assert mp.resolve_contact_identity(contact, adapter, expected_org="")["name"] == "ProjBob"


def test_account_read_view_threads_org_to_contacts(adapter):
    m_c = mi.new_master_contact("SECRET-C", org_id=ORG_B, master_account_id="macc-b",
                                now=T1, master_contact_id="mct-b")
    adapter.put_contact(m_c, now=T1)
    contact = {"name": "Proj-Bob", "role": "", "email": "", "phone": ""}
    mp.link_contact_to_master(contact, "mct-b", "macc-b")
    acc = {"id": "acc-1", "name": "Acme", "label": "Acme",
           disclosure.OWNER_ORG_FIELD: ORG_A, "contacts": [contact]}
    view = mp.account_read_view(acc, adapter)
    assert view["contacts"][0]["name"] == "Proj-Bob"


def test_link_new_account_rejects_cross_org(adapter):
    acc = {"id": "acc-1", "name": "Acme", "label": "Acme",
           disclosure.OWNER_ORG_FIELD: ORG_A, "contacts": []}
    with pytest.raises(ValueError, match="same-org linking violation"):
        mp.link_new_account_to_master(acc, adapter, org_id=ORG_B, now=T1)


def test_link_new_account_allows_when_owner_org_unset(adapter):
    acc = {"id": "acc-2", "name": "Acme", "label": "Acme", "contacts": []}
    saved = mp.link_new_account_to_master(acc, adapter, org_id=ORG_A, now=T1)
    assert saved is not None and mp.is_account_linked(acc)
