from __future__ import annotations

import os
import sys

import pytest

THIS = os.path.dirname(__file__)
sys.path.insert(0, os.path.normpath(os.path.join(THIS, "..", "lib")))

import master_projection as mp
import master_store as ms
import sales_entities

ORG = "org-p-u1"
T1 = "2026-07-27T01:00:00+00:00"


@pytest.fixture
def adapter():
    return ms.BeaconDefaultAdapter(ms.InMemoryMasterStore())


def _project(org_id=ORG):
    return {"accounts": []}


def test_account_add_without_adapter_is_inert(adapter):
    data = _project()
    acc_id = sales_entities.account_add(data, "Acme", owner_org_id=ORG, created_at=T1)
    acc = data["accounts"][-1]
    assert acc["id"] == acc_id
    assert mp.MASTER_REF_FIELD not in acc
    assert not mp.is_account_linked(acc)


def test_account_add_with_adapter_links_to_master(adapter):
    data = _project()
    sales_entities.account_add(data, "Acme", owner_org_id=ORG, created_at=T1,
                               master_adapter=adapter)
    acc = data["accounts"][-1]
    assert mp.is_account_linked(acc)
    macc_id = mp.linked_master_account_id(acc)
    rec = adapter.get_account(macc_id)
    assert rec is not None and rec["name"] == "Acme"
    assert [r["master_account_id"] for r in adapter.list_accounts(ORG)] == [macc_id]


def test_account_add_with_adapter_is_idempotent_on_link(adapter):
    data = _project()
    sales_entities.account_add(data, "Acme", owner_org_id=ORG, created_at=T1,
                               master_adapter=adapter)
    acc = data["accounts"][-1]
    first = mp.linked_master_account_id(acc)
    mp.link_new_account_to_master(acc, adapter, org_id=ORG, now=T1)
    assert mp.linked_master_account_id(acc) == first
    assert len(adapter.list_accounts(ORG)) == 1


def test_contact_add_without_adapter_is_inert(adapter):
    data = _project()
    sales_entities.account_add(data, "Acme", owner_org_id=ORG, created_at=T1)
    acc_id = data["accounts"][-1]["id"]
    c = sales_entities.contact_add(data, acc_id, "Bob", role="CTO")
    assert mp.MASTER_REF_FIELD not in c


def test_contact_add_with_adapter_links_under_parent(adapter):
    data = _project()
    sales_entities.account_add(data, "Acme", owner_org_id=ORG, created_at=T1,
                               master_adapter=adapter)
    acc = data["accounts"][-1]
    parent_master = mp.linked_master_account_id(acc)
    c = sales_entities.contact_add(data, acc["id"], "Bob", role="CTO",
                                   email="bob@acme.example",
                                   master_adapter=adapter, now=T1)
    ref = mp.contact_master_ref(c)
    assert ref is not None
    rec = adapter.get_contact(ref["master_contact_id"])
    assert rec["name"] == "Bob" and rec["role"] == "CTO"
    assert [r["master_contact_id"] for r in adapter.list_contacts(parent_master)] == \
        [ref["master_contact_id"]]


def test_resolve_account_identity_fallback_when_no_adapter():
    acc = {"name": "Acme", "label": "Acme"}
    assert mp.resolve_account_identity(acc, None) == "Acme"


def test_resolve_account_identity_master_is_authoritative_when_linked(adapter):
    data = _project()
    sales_entities.account_add(data, "Acme", owner_org_id=ORG, created_at=T1,
                               master_adapter=adapter)
    acc = data["accounts"][-1]
    macc_id = mp.linked_master_account_id(acc)
    rec = adapter.get_account(macc_id)
    rec["name"] = "Acme Inc."
    adapter.put_account(rec, now=T1)
    acc["name"] = "Acme"
    assert mp.resolve_account_identity(acc, adapter) == "Acme Inc."
    assert mp.resolve_account_identity(acc, None) == "Acme"


def test_account_read_view_unlinked_preserves_shape_and_values():
    acc = {"id": "acc-1", "name": "Acme", "label": "Acme", "phase": "リード",
           "contacts": [{"name": "Bob", "role": "CTO", "email": "b@x", "phone": ""}],
           "project_links": []}
    view = mp.account_read_view(acc, None, {"home_project_id": "P2",
                                            "home_project_name": "営業"})
    assert view["id"] == "acc-1" and view["phase"] == "リード"
    assert view["name"] == "Acme" and view["label"] == "Acme"
    assert view["contacts"][0]["name"] == "Bob"
    assert view["contacts"][0]["role"] == "CTO"
    assert view["home_project_id"] == "P2" and view["home_project_name"] == "営業"


def test_account_read_view_extra_cannot_override_resolved_identity():
    acc = {"id": "acc-1", "name": "Acme", "label": "Acme", "contacts": []}
    view = mp.account_read_view(acc, None, {"name": "SPOOF", "label": "SPOOF",
                                            "contacts": [{"name": "ghost"}],
                                            "home_project_id": "P2"})
    assert view["name"] == "Acme" and view["label"] == "Acme"
    assert view["contacts"] == []
    assert view["home_project_id"] == "P2"


def test_account_read_view_linked_routes_identity_through_master(adapter):
    data = _project()
    sales_entities.account_add(data, "Acme", owner_org_id=ORG, created_at=T1,
                               master_adapter=adapter)
    acc = data["accounts"][-1]
    sales_entities.contact_add(data, acc["id"], "Bob", role="CTO",
                               master_adapter=adapter, now=T1)
    rec = adapter.get_account(mp.linked_master_account_id(acc))
    rec["name"] = "Acme Inc."
    adapter.put_account(rec, now=T1)
    acc["name"] = "Acme"
    view = mp.account_read_view(acc, adapter)
    assert view["name"] == "Acme Inc." and view["label"] == "Acme Inc."
    assert view["id"] == acc["id"]
    assert view["contacts"][0]["name"] == "Bob"
