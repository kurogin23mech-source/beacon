from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import master_identity as mi
import master_projection as mp
import master_store as ms

ORG = "org-p-u1"
NOW = "2026-07-27T00:00:00+00:00"


@pytest.fixture
def adapter():
    return ms.BeaconDefaultAdapter(ms.InMemoryMasterStore())


def test_link_account_is_additive():
    acc = {"id": "acc-1", "name": "Acme", "phase": "リード", "contacts": []}
    mp.link_account_to_master(acc, "macc-1")
    assert acc["name"] == "Acme" and acc["phase"] == "リード" and acc["contacts"] == []
    assert mp.is_account_linked(acc)
    assert mp.linked_master_account_id(acc) == "macc-1"
    assert acc["master_ref"] == {"system": "beacon-default", "master_account_id": "macc-1"}


def test_unlinked_account_reads_none():
    assert mp.account_master_ref({"id": "acc-1", "name": "Acme"}) is None
    assert not mp.is_account_linked({"name": "Acme"})
    assert mp.linked_master_account_id({"name": "Acme"}) == ""


def test_link_account_requires_master_id():
    with pytest.raises(ValueError):
        mp.link_account_to_master({"name": "Acme"}, "")


def test_link_contact_carries_parent_and_system():
    c = {"name": "Taro", "email": "t@acme.example"}
    mp.link_contact_to_master(c, "mcon-1", "macc-1", system="salesforce")
    ref = mp.contact_master_ref(c)
    assert ref["master_contact_id"] == "mcon-1"
    assert ref["master_account_id"] == "macc-1"
    assert ref["system"] == "salesforce"
    assert c["email"] == "t@acme.example"


def test_project_account_drops_work_data():
    acc = {"id": "acc-1", "name": "Acme", "phase": "成約顧客", "health": "good",
           "contacts": [{"name": "x"}], "assignee": "u9"}
    master = mp.project_account_to_master(acc, org_id=ORG, now=NOW,
                                          master_account_id="macc-1")
    assert mi.is_identity_only(master, kind="account")
    assert master["name"] == "Acme"
    assert master["org_id"] == ORG
    assert "phase" not in master and "contacts" not in master


def test_project_account_uses_label_fallback():
    acc = {"id": "acc-1", "label": "Acme Corp"}
    master = mp.project_account_to_master(acc, org_id=ORG, now=NOW, master_account_id="macc-1")
    assert master["name"] == "Acme Corp"


def test_project_contact_maps_identity_attrs():
    c = {"name": "Taro", "email": "t@acme.example", "phone": "03", "role": "CTO"}
    master = mp.project_contact_to_master(c, org_id=ORG, master_account_id="macc-1",
                                          now=NOW, master_contact_id="mcon-1")
    assert mi.is_identity_only(master, kind="contact")
    assert master["email"] == "t@acme.example" and master["role"] == "CTO"
    assert master["master_account_id"] == "macc-1" and master["org_id"] == ORG


def test_project_account_to_master_is_pure():
    acc = {"id": "acc-1", "name": "Acme", "phase": "リード"}
    mp.project_account_to_master(acc, org_id=ORG, now=NOW, master_account_id="macc-1")
    assert "master_ref" not in acc and acc["phase"] == "リード"


def test_resolve_account_identity_reads_master_when_linked(adapter):
    acc = {"id": "acc-1", "name": "旧名 (投影)", "label": "旧名 (投影)", "phase": "リード",
           "owner_org_id": ORG}
    mp.link_new_account_to_master(acc, adapter, org_id=ORG, now=NOW)
    mid = mp.linked_master_account_id(acc)
    adapter.put_account({**adapter.get_account(mid), "name": "新名 (master)"}, now=NOW)
    assert acc["name"] == "旧名 (投影)"
    assert mp.resolve_account_identity(acc, adapter) == "新名 (master)"


def test_resolve_account_identity_falls_back_when_unlinked(adapter):
    acc = {"id": "acc-1", "name": "Acme", "label": "Acme"}
    assert mp.resolve_account_identity(acc, adapter) == "Acme"
    assert mp.resolve_account_identity(acc, None) == "Acme"
    assert mp.resolve_account_identity({"name": "N", "label": "L"}, None) == "L"


def test_link_new_account_is_idempotent(adapter):
    acc = {"id": "acc-1", "name": "Acme"}
    a = mp.link_new_account_to_master(acc, adapter, org_id=ORG, now=NOW)
    b = mp.link_new_account_to_master(acc, adapter, org_id=ORG, now=NOW)
    assert a["master_account_id"] == b["master_account_id"]
    assert len(adapter.list_accounts(ORG)) == 1


def test_link_new_contact_and_resolve(adapter):
    acc = {"id": "acc-1", "name": "Acme"}
    master_acc = mp.link_new_account_to_master(acc, adapter, org_id=ORG, now=NOW)
    c = {"name": "Taro", "email": "t@acme.example", "role": "CTO", "phone": "03"}
    mp.link_new_contact_to_master(c, adapter, org_id=ORG,
                                  master_account_id=master_acc["master_account_id"], now=NOW)
    ident = mp.resolve_contact_identity(c, adapter)
    assert ident == {"name": "Taro", "email": "t@acme.example", "phone": "03", "role": "CTO"}
    assert mp.resolve_contact_identity({"name": "X"}, adapter)["name"] == "X"
