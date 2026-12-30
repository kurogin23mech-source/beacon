from __future__ import annotations

import os
import sys

import pytest

THIS = os.path.dirname(__file__)
sys.path.insert(0, os.path.normpath(os.path.join(THIS, "..", "lib")))

import master_projection as mp


def _linked_acc(acc_id, master_id, name):
    acc = {"id": acc_id, "name": name, "label": name, "contacts": []}
    mp.link_account_to_master(acc, master_id)
    return acc


def test_mark_and_clear_pending():
    acc = _linked_acc("a1", "macc-1", "Acme")
    assert mp.is_sync_pending(acc) is False
    mp.mark_sync_pending(acc, "Acme Inc.")
    assert mp.is_sync_pending(acc) is True
    assert mp.sync_pending_name(acc) == "Acme Inc."
    mp.clear_sync_pending(acc)
    assert mp.is_sync_pending(acc) is False
    assert mp.sync_pending_name(acc) == ""


def test_mark_pending_unlinked_is_noop():
    acc = {"id": "a1", "name": "Acme", "label": "Acme"}
    mp.mark_sync_pending(acc, "New")
    assert mp.is_sync_pending(acc) is False


def test_mark_pending_empty_name_is_noop():
    acc = _linked_acc("a1", "macc-1", "Acme")
    mp.mark_sync_pending(acc, "   ")
    assert mp.is_sync_pending(acc) is False


def test_pending_sync_accounts_lists_only_pending():
    a1 = _linked_acc("a1", "macc-1", "Acme")
    a2 = _linked_acc("a2", "macc-2", "Beta")
    mp.mark_sync_pending(a1, "Acme Inc.")
    data = {"accounts": [a1, a2]}
    pend = mp.pending_sync_accounts(data)
    assert [a["id"] for a in pend] == ["a1"]


def test_lost_edit_reproduced_without_marker():
    acc = _linked_acc("a1", "macc-1", "Acme")
    acc["name"] = acc["label"] = "Acme Renamed"
    data = {"accounts": [acc]}
    changed = mp.sync_master_name_into_projection(data, "macc-1", "Acme")
    assert changed is True
    assert data["accounts"][0]["name"] == "Acme"


def test_lost_edit_path_is_closed_by_pending_marker():
    acc = _linked_acc("a1", "macc-1", "Acme")
    acc["name"] = acc["label"] = "Acme Renamed"
    mp.mark_sync_pending(acc, "Acme Renamed")
    data = {"accounts": [acc]}
    changed = mp.sync_master_name_into_projection(data, "macc-1", "Acme")
    assert changed is False
    assert data["accounts"][0]["name"] == "Acme Renamed"
    assert mp.is_sync_pending(data["accounts"][0]) is True


def test_pending_cleared_when_own_edit_finally_lands():
    acc = _linked_acc("a1", "macc-1", "Acme")
    acc["name"] = acc["label"] = "Acme Renamed"
    mp.mark_sync_pending(acc, "Acme Renamed")
    data = {"accounts": [acc]}
    changed = mp.sync_master_name_into_projection(data, "macc-1", "Acme Renamed")
    assert changed is True
    assert data["accounts"][0]["name"] == "Acme Renamed"
    assert mp.is_sync_pending(data["accounts"][0]) is False


def test_pending_blocks_only_referencing_account():
    a1 = _linked_acc("a1", "macc-1", "Acme")
    a1["name"] = a1["label"] = "Acme Renamed"
    mp.mark_sync_pending(a1, "Acme Renamed")
    a2 = _linked_acc("a2", "macc-2", "Beta")
    data = {"accounts": [a1, a2]}
    assert mp.sync_master_name_into_projection(data, "macc-2", "Beta Corp.") is True
    assert data["accounts"][1]["name"] == "Beta Corp."
    assert mp.sync_master_name_into_projection(data, "macc-1", "Acme") is False
    assert data["accounts"][0]["name"] == "Acme Renamed"
