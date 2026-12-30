from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import master_binding as mb
import master_projection as mp
import master_store


def _adapter():
    return master_store.BeaconDefaultAdapter(master_store.InMemoryMasterStore())


def _project(org_id: str = "org-p-u1"):
    return {
        "owner": "u1",
        "accounts": [
            {
                "id": "acc-1",
                "name": "Acme Inc",
                "owner_org_id": org_id,
                "phase": "lead",
                "contacts": [
                    {"id": "c-1", "name": "Taro", "email": "taro@acme.example",
                     "role": "CTO"},
                ],
            },
        ],
    }


def test_link_project_accounts_links_account_and_contact():
    adapter = _adapter()
    proj = _project()
    org_id = mb.master_binding_org_id(proj)
    assert org_id == "org-p-u1"

    result = mp.link_project_accounts(proj, adapter, org_id=org_id, now="2026-07-28T00:00:00Z")

    assert result["linked_accounts"] == 1
    assert result["linked_contacts"] == 1
    assert result["skipped"] == []

    acc = proj["accounts"][0]
    contact = acc["contacts"][0]
    assert mp.is_account_linked(acc)
    assert mp.contact_master_ref(contact)
    master_acc_id = mp.linked_master_account_id(acc)
    assert adapter.get_account(master_acc_id) is not None
    assert mp.resolve_account_identity(acc, adapter) == "Acme Inc"


def test_link_project_accounts_is_idempotent():
    adapter = _adapter()
    proj = _project()
    org_id = mb.master_binding_org_id(proj)

    first = mp.link_project_accounts(proj, adapter, org_id=org_id, now="2026-07-28T00:00:00Z")
    master_acc_id = mp.linked_master_account_id(proj["accounts"][0])

    second = mp.link_project_accounts(proj, adapter, org_id=org_id, now="2026-07-28T01:00:00Z")

    assert first["linked_accounts"] == 1 and second["linked_accounts"] == 0
    assert second["linked_contacts"] == 0
    assert mp.linked_master_account_id(proj["accounts"][0]) == master_acc_id


def test_link_project_accounts_skips_cross_org_account():
    adapter = _adapter()
    proj = _project(org_id="org-p-u1")
    proj["accounts"].append({
        "id": "acc-2", "name": "Beta LLC", "owner_org_id": "org-p-u1", "contacts": [],
    })
    proj["accounts"][0]["owner_org_id"] = "org-OTHER"

    result = mp.link_project_accounts(proj, adapter, org_id="org-p-u1",
                                      now="2026-07-28T00:00:00Z")

    assert result["linked_accounts"] == 1
    assert any(entry[0] == "acc-1" for entry in result["skipped"])
    assert not mp.is_account_linked(proj["accounts"][0])
    assert mp.is_account_linked(proj["accounts"][1])


def test_external_crm_binding_is_out_of_scope():
    proj = _project()
    mb.set_master_binding(proj, system="salesforce")
    binding = mb.resolve_master_binding(proj)
    assert binding["system"] == "salesforce"
    assert not mb.is_beacon_default(proj)


def test_link_project_accounts_empty_is_noop():
    adapter = _adapter()
    result = mp.link_project_accounts({"accounts": []}, adapter,
                                      org_id="org-p-u1", now="2026-07-28T00:00:00Z")
    assert result == {"linked_accounts": 0, "linked_contacts": 0, "skipped": []}
