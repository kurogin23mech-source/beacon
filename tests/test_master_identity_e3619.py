from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import master_identity as mi

NOW = "2026-07-27T00:00:00+00:00"
ORG = "org-p-u1"


def test_mint_ids_have_expected_prefix_and_are_unique():
    a1 = mi.mint_master_account_id()
    a2 = mi.mint_master_account_id()
    c1 = mi.mint_master_contact_id()
    assert mi.is_master_account_id(a1) and a1.startswith("macc-")
    assert mi.is_master_contact_id(c1) and c1.startswith("mcon-")
    assert a1 != a2
    assert not mi.is_master_account_id(c1)
    assert not mi.is_master_contact_id(a1)


def test_new_master_account_minimal_is_identity_only():
    acc = mi.new_master_account("Acme Inc", org_id=ORG, now=NOW)
    assert set(acc.keys()) == mi.MASTER_ACCOUNT_ALLOWED_FIELDS
    assert acc["name"] == "Acme Inc"
    assert acc["org_id"] == ORG
    assert acc["created_at"] == NOW == acc["updated_at"]
    assert mi.is_master_account_id(acc["master_account_id"])
    assert acc["external_ref"] == {"system": "beacon-default", "ref_id": ""}


def test_new_master_account_explicit_id_and_external_ref():
    acc = mi.new_master_account(
        "  Acme  ", org_id=ORG, now=NOW,
        master_account_id="macc-fixed",
        external_ref={"system": "salesforce", "ref_id": "0015000000abc"},
    )
    assert acc["master_account_id"] == "macc-fixed"
    assert acc["name"] == "Acme"
    assert acc["external_ref"] == {"system": "salesforce", "ref_id": "0015000000abc"}


def test_new_master_account_requires_name_and_org():
    with pytest.raises(ValueError):
        mi.new_master_account("", org_id=ORG, now=NOW)
    with pytest.raises(ValueError):
        mi.new_master_account("Acme", org_id="", now=NOW)


def test_new_master_contact_is_identity_only():
    con = mi.new_master_contact(
        "Taro Yamada", org_id=ORG, master_account_id="macc-fixed", now=NOW,
        email="taro@acme.example", phone="03-0000-0000", role="CTO",
    )
    assert set(con.keys()) == mi.MASTER_CONTACT_ALLOWED_FIELDS
    assert con["master_account_id"] == "macc-fixed"
    assert con["email"] == "taro@acme.example"
    assert con["role"] == "CTO"
    assert mi.is_master_contact_id(con["master_contact_id"])


def test_new_master_contact_requires_parent_account():
    with pytest.raises(ValueError):
        mi.new_master_contact("Taro", org_id=ORG, master_account_id="", now=NOW)


def test_assert_identity_only_rejects_work_fields():
    leaky = mi.new_master_account("Acme", org_id=ORG, now=NOW)
    leaky["phase"] = "リード"
    leaky["health"] = "good"
    leaky["contacts"] = []
    with pytest.raises(ValueError) as ei:
        mi.assert_identity_only(leaky, kind="account")
    msg = str(ei.value)
    assert "phase" in msg and "health" in msg
    assert not mi.is_identity_only(leaky, kind="account")


def test_assert_identity_only_accepts_clean_records():
    acc = mi.new_master_account("Acme", org_id=ORG, now=NOW)
    con = mi.new_master_contact("Taro", org_id=ORG, master_account_id="macc-x", now=NOW)
    assert mi.is_identity_only(acc, kind="account")
    assert mi.is_identity_only(con, kind="contact")


def test_assert_identity_only_unknown_kind():
    with pytest.raises(ValueError):
        mi.assert_identity_only({}, kind="deal")


def test_new_external_ref_requires_system():
    assert mi.new_external_ref("beacon-default") == {"system": "beacon-default", "ref_id": ""}
    with pytest.raises(ValueError):
        mi.new_external_ref("")


def test_normalize_external_ref_tolerant():
    assert mi.normalize_external_ref({"system": "hubspot", "ref_id": "42"}) == \
        {"system": "hubspot", "ref_id": "42"}
    assert mi.normalize_external_ref("legacy-id") == \
        {"system": "beacon-default", "ref_id": "legacy-id"}
    assert mi.normalize_external_ref(None) == {"system": "beacon-default", "ref_id": ""}
    assert mi.normalize_external_ref({}) == {"system": "beacon-default", "ref_id": ""}


def test_accessors_are_tolerant():
    acc = mi.new_master_account("Acme", org_id=ORG, now=NOW)
    assert mi.master_account_org_id(acc) == ORG
    assert mi.master_account_name(acc) == "Acme"
    assert mi.master_external_ref(acc) == {"system": "beacon-default", "ref_id": ""}
    con = mi.new_master_contact("Taro", org_id=ORG, master_account_id="macc-x", now=NOW)
    assert mi.master_contact_parent_id(con) == "macc-x"
    assert mi.master_account_org_id({}) == ""
    assert mi.master_account_org_id(None) == ""
