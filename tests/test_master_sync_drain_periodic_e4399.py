from __future__ import annotations

import os
import sys

import pytest

THIS = os.path.dirname(__file__)
sys.path.insert(0, os.path.normpath(os.path.join(THIS, "..", "lib")))

import commands
import master_projection as mp


def _linked_pending_acc(acc_id, master_id, name, pending_name):
    acc = {"id": acc_id, "name": name, "label": name, "contacts": []}
    mp.link_account_to_master(acc, master_id)
    mp.mark_sync_pending(acc, pending_name)
    return acc


@pytest.fixture
def wired(monkeypatch):
    state = {"data": None, "saved": 0, "posted": [], "emit_ok": True}

    def _load():
        return state["data"]

    def _save(data, op=None):
        state["saved"] += 1

    def _post(payload):
        if not state["emit_ok"]:
            return False
        state["posted"].append(payload)
        return True

    monkeypatch.setattr(commands, "load_project", _load)
    monkeypatch.setattr(commands, "save_project", _save)
    monkeypatch.setattr(commands, "_post_master_sync_event", _post)
    return state


def test_drain_runs_without_any_rename_operation(wired, capsys):
    acc = _linked_pending_acc("a1", "macc-1", "Acme Renamed", "Acme Renamed")
    wired["data"] = {"accounts": [acc]}
    assert mp.is_sync_pending(acc) is True

    commands.cmd_master_sync_drain()

    assert len(wired["posted"]) == 1
    assert wired["posted"][0]["master_account_id"] == "macc-1"
    assert wired["posted"][0]["new_name"] == "Acme Renamed"
    assert mp.is_sync_pending(wired["data"]["accounts"][0]) is False
    assert wired["saved"] == 1
    assert "再送" in capsys.readouterr().out


def test_drain_noop_when_no_pending(wired):
    acc = {"id": "a1", "name": "Acme", "label": "Acme", "contacts": []}
    mp.link_account_to_master(acc, "macc-1")
    wired["data"] = {"accounts": [acc]}

    commands.cmd_master_sync_drain()

    assert wired["posted"] == []
    assert wired["saved"] == 0


def test_drain_keeps_pending_when_emit_fails(wired):
    acc = _linked_pending_acc("a1", "macc-1", "Acme Renamed", "Acme Renamed")
    wired["data"] = {"accounts": [acc]}
    wired["emit_ok"] = False

    commands.cmd_master_sync_drain()

    assert wired["posted"] == []
    assert wired["saved"] == 0
    assert mp.is_sync_pending(wired["data"]["accounts"][0]) is True


def test_drain_entrypoint_is_independent_of_rename():
    assert commands.cmd_master_sync_drain is not commands.cmd_account_rename
    assert callable(commands.cmd_master_sync_drain)


def test_drain_command_is_registered_in_dispatch():
    import pathlib
    src = pathlib.Path(commands.__file__).read_text(encoding="utf-8")
    assert '"master_sync_drain": cmd_master_sync_drain' in src
