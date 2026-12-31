from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands
import master_projection as mp


def _linked_data(name="Acme"):
    acc = {"id": "a1", "name": name, "label": name, "contacts": []}
    mp.link_account_to_master(acc, "macc-1")
    return {"accounts": [acc]}


def test_emit_failure_marks_pending(monkeypatch):
    monkeypatch.setattr(commands, "_post_master_sync_event", lambda payload: False)
    data = _linked_data("Acme")
    data["accounts"][0]["name"] = data["accounts"][0]["label"] = "Acme Inc."
    delivered, changed = commands._emit_master_sync_account_rename(data, "a1", "Acme Inc.")
    assert delivered is False and changed is True
    assert mp.sync_pending_name(data["accounts"][0]) == "Acme Inc."


def test_emit_success_clears_pending(monkeypatch):
    monkeypatch.setattr(commands, "_post_master_sync_event", lambda payload: True)
    data = _linked_data("Acme Inc.")
    mp.mark_sync_pending(data["accounts"][0], "Acme Inc.")
    delivered, changed = commands._emit_master_sync_account_rename(data, "a1", "Acme Inc.")
    assert delivered is True and changed is True
    assert mp.is_sync_pending(data["accounts"][0]) is False


def test_emit_unlinked_is_noop(monkeypatch):
    monkeypatch.setattr(commands, "_post_master_sync_event", lambda payload: False)
    data = {"accounts": [{"id": "a1", "name": "Acme", "label": "Acme"}]}
    delivered, changed = commands._emit_master_sync_account_rename(data, "a1", "New")
    assert delivered is False and changed is False


def test_drain_resends_pending(monkeypatch):
    calls = []

    def _post(payload):
        calls.append(payload["new_name"])
        return True

    monkeypatch.setattr(commands, "_post_master_sync_event", _post)
    data = _linked_data("Acme Inc.")
    mp.mark_sync_pending(data["accounts"][0], "Acme Inc.")
    changed = commands._drain_master_sync_outbox(data)
    assert changed is True
    assert calls == ["Acme Inc."]
    assert mp.is_sync_pending(data["accounts"][0]) is False


def test_drain_keeps_pending_on_failure(monkeypatch):
    monkeypatch.setattr(commands, "_post_master_sync_event", lambda payload: False)
    data = _linked_data("Acme Inc.")
    mp.mark_sync_pending(data["accounts"][0], "Acme Inc.")
    changed = commands._drain_master_sync_outbox(data)
    assert changed is False
    assert mp.is_sync_pending(data["accounts"][0]) is True


def test_drain_noop_when_nothing_pending(monkeypatch):
    called = []
    monkeypatch.setattr(commands, "_post_master_sync_event",
                        lambda payload: called.append(1) or True)
    data = _linked_data("Acme")
    assert commands._drain_master_sync_outbox(data) is False
    assert called == []
