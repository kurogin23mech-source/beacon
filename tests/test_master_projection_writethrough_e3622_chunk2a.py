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
T2 = "2026-07-27T02:00:00+00:00"


@pytest.fixture
def adapter():
    return ms.BeaconDefaultAdapter(ms.InMemoryMasterStore())


def _linked_account(adapter, *, org=ORG_A, name="Acme"):
    data = {"accounts": []}
    sales_entities.account_add(data, name, owner_org_id=org, created_at=T1,
                               master_adapter=adapter)
    return data["accounts"][-1]


def test_write_through_updates_master_name_same_org(adapter):
    acc = _linked_account(adapter, org=ORG_A, name="Acme")
    updated = mp.write_through_account_name(acc, adapter, "Acme Inc.", now=T2)
    assert updated is not None and updated["name"] == "Acme Inc."
    rec = adapter.get_account(mp.linked_master_account_id(acc))
    assert rec["name"] == "Acme Inc."


def test_write_through_is_master_wins_visible_via_resolve(adapter):
    acc = _linked_account(adapter, org=ORG_A, name="Acme")
    mp.write_through_account_name(acc, adapter, "Renamed Co.", now=T2)
    acc["name"] = "Acme"
    assert mp.resolve_account_identity(acc, adapter) == "Renamed Co."


def test_write_through_unlinked_returns_none(adapter):
    acc = {"id": "acc-x", "name": "Acme", "label": "Acme",
           disclosure.OWNER_ORG_FIELD: ORG_A, "contacts": []}
    assert mp.write_through_account_name(acc, adapter, "New", now=T2) is None


def test_write_through_no_adapter_returns_none():
    acc = {"id": "acc-x", "name": "Acme"}
    assert mp.write_through_account_name(acc, None, "New", now=T2) is None


def test_write_through_cross_org_is_refused(adapter):
    m_b = mi.new_master_account("B-name", org_id=ORG_B, now=T1, master_account_id="macc-b")
    adapter.put_account(m_b, now=T1)
    acc = {"id": "acc-1", "name": "Acme-A", "label": "Acme-A",
           disclosure.OWNER_ORG_FIELD: ORG_A, "contacts": []}
    mp.link_account_to_master(acc, "macc-b")
    with pytest.raises(ValueError, match="cross-org write-through refused"):
        mp.write_through_account_name(acc, adapter, "Hijack", now=T2)
    assert adapter.get_account("macc-b")["name"] == "B-name"


def test_write_through_empty_name_is_refused(adapter):
    acc = _linked_account(adapter, org=ORG_A, name="Acme")
    with pytest.raises(ValueError, match="cannot be empty"):
        mp.write_through_account_name(acc, adapter, "   ", now=T2)


def test_write_through_preserves_created_at(adapter):
    acc = _linked_account(adapter, org=ORG_A, name="Acme")
    before = adapter.get_account(mp.linked_master_account_id(acc))
    updated = mp.write_through_account_name(acc, adapter, "Acme Inc.", now=T2)
    assert updated["created_at"] == before["created_at"]
    assert updated["updated_at"] == T2


def test_apply_master_name_sync_member_updates(adapter):
    acc = _linked_account(adapter, org=ORG_A, name="Acme")
    mid = mp.linked_master_account_id(acc)
    out, reason = mp.apply_master_name_sync(adapter, master_account_id=mid,
                                            new_name="Acme Inc.",
                                            sender_org_ids={ORG_A}, now=T2)
    assert reason == "" and out["name"] == "Acme Inc."
    assert adapter.get_account(mid)["name"] == "Acme Inc."


def test_apply_master_name_sync_non_member_is_rejected(adapter):
    m_a = mi.new_master_account("A-name", org_id=ORG_A, now=T1, master_account_id="macc-a")
    adapter.put_account(m_a, now=T1)
    out, reason = mp.apply_master_name_sync(adapter, master_account_id="macc-a",
                                            new_name="Hijack", sender_org_ids={ORG_B}, now=T2)
    assert out is None and reason == "not_authorized"
    assert adapter.get_account("macc-a")["name"] == "A-name"


def test_apply_master_name_sync_multi_org_member_updates(adapter):
    acc = _linked_account(adapter, org=ORG_A, name="Acme")
    mid = mp.linked_master_account_id(acc)
    out, reason = mp.apply_master_name_sync(adapter, master_account_id=mid,
                                            new_name="Acme Inc.",
                                            sender_org_ids={ORG_B, ORG_A}, now=T2)
    assert reason == "" and out["name"] == "Acme Inc."


def test_apply_master_name_sync_unknown_id_or_empty_drops(adapter):
    assert mp.apply_master_name_sync(adapter, master_account_id="nope", new_name="X",
                                     sender_org_ids={ORG_A}, now=T2) == (None, "unknown_master")
    assert mp.apply_master_name_sync(adapter, master_account_id="", new_name="X",
                                     sender_org_ids={ORG_A}, now=T2) == (None, "empty_or_no_id")
    acc = _linked_account(adapter, org=ORG_A, name="Acme")
    mid = mp.linked_master_account_id(acc)
    assert mp.apply_master_name_sync(adapter, master_account_id=mid, new_name="  ",
                                     sender_org_ids={ORG_A}, now=T2) == (None, "empty_or_no_id")


def test_master_sync_payload_from_linked_account(adapter):
    acc = _linked_account(adapter, org=ORG_A, name="Acme")
    payload = mp.master_sync_payload(acc, "Acme Inc.")
    assert payload["kind"] == "master_sync" and payload["entity"] == "account"
    assert payload["master_account_id"] == mp.linked_master_account_id(acc)
    assert payload["new_name"] == "Acme Inc." and payload["org_id"] == ORG_A


def test_master_sync_payload_unlinked_or_empty_is_none(adapter):
    assert mp.master_sync_payload({"id": "a", "name": "X"}, "New") is None
    acc = _linked_account(adapter, org=ORG_A, name="Acme")
    assert mp.master_sync_payload(acc, "   ") is None


def test_payload_roundtrips_through_apply(adapter):
    acc = _linked_account(adapter, org=ORG_A, name="Acme")
    payload = mp.master_sync_payload(acc, "Roundtrip Co.")
    out, reason = mp.apply_master_name_sync(
        adapter, master_account_id=payload["master_account_id"],
        new_name=payload["new_name"], sender_org_ids={ORG_A}, now=T2)
    assert reason == "" and out["name"] == "Roundtrip Co."
