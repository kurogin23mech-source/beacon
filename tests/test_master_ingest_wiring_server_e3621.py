from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import app as app_module
import routers_projects as rp
import master_projection as mp
import master_store


def _inmem_adapter():
    return master_store.BeaconDefaultAdapter(master_store.InMemoryMasterStore())


def _body(org_declared: bool = False):
    proj = {
        "owner": "u1",
        "accounts": [
            {"id": "acc-1", "name": "Acme Inc", "owner_org_id": "org-p-u1",
             "contacts": [{"id": "c-1", "name": "Taro"}]},
        ],
    }
    if org_declared:
        proj["org_id"] = "org-p-u1"
    return proj


def test_flag_off_is_noop(monkeypatch):
    monkeypatch.delenv("BEACON_MASTER_LINKING_ENABLED", raising=False)
    monkeypatch.setattr(app_module.master_adapter, "get_master_adapter", _inmem_adapter)
    body = _body()
    rp._link_body_accounts_to_master(body)
    assert not mp.is_account_linked(body["accounts"][0])


def test_flag_on_links_accounts_via_ingest(monkeypatch):
    monkeypatch.setenv("BEACON_MASTER_LINKING_ENABLED", "1")
    adapter = _inmem_adapter()
    monkeypatch.setattr(app_module.master_adapter, "get_master_adapter", lambda: adapter)
    body = _body()
    rp._link_body_accounts_to_master(body)
    acc = body["accounts"][0]
    assert mp.is_account_linked(acc)
    assert mp.contact_master_ref(acc["contacts"][0])
    assert adapter.get_account(mp.linked_master_account_id(acc)) is not None


def test_external_crm_binding_is_skipped(monkeypatch):
    monkeypatch.setenv("BEACON_MASTER_LINKING_ENABLED", "1")
    monkeypatch.setattr(app_module.master_adapter, "get_master_adapter", _inmem_adapter)
    body = _body()
    body["master_binding"] = {"system": "salesforce", "org_id": "org-p-u1"}
    rp._link_body_accounts_to_master(body)
    assert not mp.is_account_linked(body["accounts"][0])


def test_owner_less_project_has_no_org_and_is_skipped(monkeypatch):
    monkeypatch.setenv("BEACON_MASTER_LINKING_ENABLED", "1")
    monkeypatch.setattr(app_module.master_adapter, "get_master_adapter", _inmem_adapter)
    body = {"accounts": [{"id": "acc-1", "name": "Acme"}]}
    rp._link_body_accounts_to_master(body)
    assert not mp.is_account_linked(body["accounts"][0])


def test_master_linking_enabled_flag_parsing(monkeypatch):
    for val in ("1", "true", "TRUE", "yes", "on"):
        monkeypatch.setenv("BEACON_MASTER_LINKING_ENABLED", val)
        assert rp._master_linking_enabled() is True
    for val in ("0", "false", "", "off", "no"):
        monkeypatch.setenv("BEACON_MASTER_LINKING_ENABLED", val)
        assert rp._master_linking_enabled() is False
