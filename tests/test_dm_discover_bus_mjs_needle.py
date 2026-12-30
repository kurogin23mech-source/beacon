from __future__ import annotations

import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "beacon_cli", "skills_helpers")
)

import dm_discover


def _proc(stdout: str = "", returncode: int = 0) -> SimpleNamespace:
    return SimpleNamespace(stdout=stdout, returncode=returncode, stderr="")


def test_needles_tuple_includes_both_old_and_new(monkeypatch):
    assert dm_discover._BUS_MJS_NEEDLES == ("beacon-bus:", "channel/bus.mjs")


def test_new_needle_finds_modern_bus_mjs(monkeypatch):
    def fake_run(args, **kwargs):
        if args[:3] == ["pgrep", "-f", "beacon-bus:"]:
            return _proc(stdout="12345\n")
        if args[:3] == ["pgrep", "-f", "channel/bus.mjs"]:
            return _proc(stdout="")
        if args[:3] == ["lsof", "-p", "12345"]:
            return _proc(stdout=(
                "node 12345 user cwd DIR 1,2 0 1 /Users/me/tools/beacon\n"
            ))
        return _proc(returncode=1)
    monkeypatch.setattr(dm_discover.subprocess, "run", fake_run)

    result = dm_discover.list_bus_bridge_processes()

    assert result == [("12345", "/Users/me/tools/beacon")]


def test_legacy_needle_still_finds_old_bus_mjs(monkeypatch):
    def fake_run(args, **kwargs):
        if args[:3] == ["pgrep", "-f", "beacon-bus:"]:
            return _proc(stdout="")
        if args[:3] == ["pgrep", "-f", "channel/bus.mjs"]:
            return _proc(stdout="99999\n")
        if args[:3] == ["lsof", "-p", "99999"]:
            return _proc(stdout=(
                "node 99999 user cwd DIR 1,2 0 1 /Users/me/legacy-proj\n"
            ))
        return _proc(returncode=1)
    monkeypatch.setattr(dm_discover.subprocess, "run", fake_run)

    result = dm_discover.list_bus_bridge_processes()

    assert result == [("99999", "/Users/me/legacy-proj")]


def test_pid_matched_by_both_needles_is_deduped(monkeypatch):
    def fake_run(args, **kwargs):
        if args[:3] == ["pgrep", "-f", "beacon-bus:"]:
            return _proc(stdout="42\n")
        if args[:3] == ["pgrep", "-f", "channel/bus.mjs"]:
            return _proc(stdout="42\n")
        if args[:3] == ["lsof", "-p", "42"]:
            return _proc(stdout=(
                "node 42 user cwd DIR 1,2 0 1 /Users/me/dup-proj\n"
            ))
        return _proc(returncode=1)
    monkeypatch.setattr(dm_discover.subprocess, "run", fake_run)

    result = dm_discover.list_bus_bridge_processes()

    assert result == [("42", "/Users/me/dup-proj")]


def test_both_needles_find_distinct_pids(monkeypatch):
    def fake_run(args, **kwargs):
        if args[:3] == ["pgrep", "-f", "beacon-bus:"]:
            return _proc(stdout="111\n")
        if args[:3] == ["pgrep", "-f", "channel/bus.mjs"]:
            return _proc(stdout="222\n")
        if args[:3] == ["lsof", "-p", "111"]:
            return _proc(stdout=(
                "node 111 user cwd DIR 1,2 0 1 /Users/me/new-proj\n"
            ))
        if args[:3] == ["lsof", "-p", "222"]:
            return _proc(stdout=(
                "node 222 user cwd DIR 1,2 0 1 /Users/me/old-proj\n"
            ))
        return _proc(returncode=1)
    monkeypatch.setattr(dm_discover.subprocess, "run", fake_run)

    result = dm_discover.list_bus_bridge_processes()

    assert ("111", "/Users/me/new-proj") in result
    assert ("222", "/Users/me/old-proj") in result
    assert len(result) == 2


def test_one_needle_pgrep_failing_does_not_block_other(monkeypatch):
    import subprocess as _sub

    def fake_run(args, **kwargs):
        if args[:3] == ["pgrep", "-f", "beacon-bus:"]:
            raise _sub.TimeoutExpired(cmd="pgrep", timeout=5)
        if args[:3] == ["pgrep", "-f", "channel/bus.mjs"]:
            return _proc(stdout="500\n")
        if args[:3] == ["lsof", "-p", "500"]:
            return _proc(stdout=(
                "node 500 user cwd DIR 1,2 0 1 /Users/me/survived\n"
            ))
        return _proc(returncode=1)
    monkeypatch.setattr(dm_discover.subprocess, "run", fake_run)

    result = dm_discover.list_bus_bridge_processes()

    assert result == [("500", "/Users/me/survived")]


def test_no_bridges_anywhere_returns_empty(monkeypatch):
    def fake_run(args, **kwargs):
        if args[:1] == ["pgrep"]:
            return _proc(stdout="")
        return _proc(returncode=1)
    monkeypatch.setattr(dm_discover.subprocess, "run", fake_run)

    assert dm_discover.list_bus_bridge_processes() == []


def test_pgrep_binary_absent_returns_empty(monkeypatch):
    def fake_run(args, **kwargs):
        raise FileNotFoundError("no pgrep")
    monkeypatch.setattr(dm_discover.subprocess, "run", fake_run)

    assert dm_discover.list_bus_bridge_processes() == []
