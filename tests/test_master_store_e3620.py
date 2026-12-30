from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import master_identity as mi
import master_store as ms

ORG_A = "org-p-u1"
ORG_B = "org-t-team9"
T1 = "2026-07-27T01:00:00+00:00"
T2 = "2026-07-27T02:00:00+00:00"


@pytest.fixture
def adapter():
    return ms.BeaconDefaultAdapter(ms.InMemoryMasterStore())


def test_put_get_account_roundtrip(adapter):
    acc = mi.new_master_account("Acme", org_id=ORG_A, now=T1, master_account_id="macc-1")
    saved = adapter.put_account(acc, now=T1)
    assert saved["created_at"] == T1 and saved["updated_at"] == T1
    got = adapter.get_account("macc-1")
    assert got["name"] == "Acme" and got["org_id"] == ORG_A


def test_put_account_update_preserves_created_at_bumps_updated_at(adapter):
    acc = mi.new_master_account("Acme", org_id=ORG_A, now=T1, master_account_id="macc-1")
    adapter.put_account(acc, now=T1)
    acc2 = mi.new_master_account("Acme Corp", org_id=ORG_A, now=T2, master_account_id="macc-1")
    saved = adapter.put_account(acc2, now=T2)
    assert saved["created_at"] == T1
    assert saved["updated_at"] == T2
    assert adapter.get_account("macc-1")["name"] == "Acme Corp"


def test_get_missing_account_returns_none(adapter):
    assert adapter.get_account("macc-nope") is None
    assert adapter.get_account("") is None


def test_list_accounts_scoped_by_org(adapter):
    adapter.put_account(mi.new_master_account("A1", org_id=ORG_A, now=T1, master_account_id="macc-a1"), now=T1)
    adapter.put_account(mi.new_master_account("A2", org_id=ORG_A, now=T2, master_account_id="macc-a2"), now=T2)
    adapter.put_account(mi.new_master_account("B1", org_id=ORG_B, now=T1, master_account_id="macc-b1"), now=T1)
    a_ids = {r["master_account_id"] for r in adapter.list_accounts(ORG_A)}
    assert a_ids == {"macc-a1", "macc-a2"}
    assert {r["master_account_id"] for r in adapter.list_accounts(ORG_B)} == {"macc-b1"}
    assert adapter.list_accounts("") == []
    ordered = adapter.list_accounts(ORG_A)
    assert ordered[0]["master_account_id"] == "macc-a2"


def test_resolve_by_external_ref(adapter):
    acc = mi.new_master_account(
        "Acme", org_id=ORG_A, now=T1, master_account_id="macc-1",
        external_ref={"system": "salesforce", "ref_id": "SF-42"},
    )
    adapter.put_account(acc, now=T1)
    found = adapter.resolve_by_external_ref(ORG_A, "salesforce", "SF-42")
    assert found is not None and found["master_account_id"] == "macc-1"
    assert adapter.resolve_by_external_ref(ORG_A, "hubspot", "SF-42") is None
    assert adapter.resolve_by_external_ref(ORG_A, "salesforce", "SF-99") is None
    assert adapter.resolve_by_external_ref(ORG_B, "salesforce", "SF-42") is None
    assert adapter.resolve_by_external_ref("", "salesforce", "SF-42") is None


def test_resolve_by_external_ref_is_org_scoped_no_cross_org_leak(adapter):
    adapter.put_account(mi.new_master_account(
        "Acme (A)", org_id=ORG_A, now=T1, master_account_id="macc-a",
        external_ref={"system": "salesforce", "ref_id": "SF-42"}), now=T1)
    adapter.put_account(mi.new_master_account(
        "Acme (B)", org_id=ORG_B, now=T1, master_account_id="macc-b",
        external_ref={"system": "salesforce", "ref_id": "SF-42"}), now=T1)
    a = adapter.resolve_by_external_ref(ORG_A, "salesforce", "SF-42")
    b = adapter.resolve_by_external_ref(ORG_B, "salesforce", "SF-42")
    assert a["master_account_id"] == "macc-a"
    assert b["master_account_id"] == "macc-b"
    assert a["org_id"] == ORG_A and b["org_id"] == ORG_B


def test_contact_put_list_by_parent(adapter):
    c1 = mi.new_master_contact("Taro", org_id=ORG_A, master_account_id="macc-1", now=T1,
                               master_contact_id="mcon-1", email="taro@acme.example")
    c2 = mi.new_master_contact("Hanako", org_id=ORG_A, master_account_id="macc-1", now=T2,
                               master_contact_id="mcon-2")
    c3 = mi.new_master_contact("Other", org_id=ORG_A, master_account_id="macc-9", now=T1,
                               master_contact_id="mcon-3")
    for c in (c1, c2, c3):
        adapter.put_contact(c, now=c["created_at"])
    ids = {r["master_contact_id"] for r in adapter.list_contacts("macc-1")}
    assert ids == {"mcon-1", "mcon-2"}
    assert adapter.get_contact("mcon-1")["email"] == "taro@acme.example"
    assert adapter.list_contacts("") == []


def test_put_rejects_work_data(adapter):
    acc = mi.new_master_account("Acme", org_id=ORG_A, now=T1, master_account_id="macc-1")
    acc["phase"] = "リード"
    with pytest.raises(ValueError):
        adapter.put_account(acc, now=T1)
    assert adapter.get_account("macc-1") is None


def test_beacon_default_satisfies_contract():
    assert issubclass(ms.BeaconDefaultAdapter, ms.MasterIdentityAdapter)
    a = ms.BeaconDefaultAdapter(ms.InMemoryMasterStore())
    for name in ("put_account", "get_account", "list_accounts",
                 "put_contact", "get_contact", "list_contacts",
                 "resolve_by_external_ref"):
        assert callable(getattr(a, name))
