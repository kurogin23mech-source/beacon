from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

import core
import sales_entities as se


def test_acquisition_statuses_match_transition_table():
    assert set(se.ACQUISITION_STATUSES) == set(core.LIFECYCLE_TRANSITIONS["acquisition"])


@pytest.mark.parametrize("kind,frm,to", [
    ("operation", "todo", "in_progress"),
    ("operation", "todo", "open"),
    ("operation", "in_progress", "open"),
    ("operation", "open", "closed"),
    ("acquisition", "todo", "in_progress"),
    ("acquisition", "todo", "done"),
    ("acquisition", "in_progress", "done"),
])
def test_legal_forward_transitions_pass(kind, frm, to):
    core.validate_lifecycle_transition(kind, frm, to)


@pytest.mark.parametrize("kind,frm,to", [
    ("operation", "closed", "open"),
    ("operation", "open", "todo"),
    ("acquisition", "done", "todo"),
    ("acquisition", "in_progress", "todo"),
])
def test_illegal_transitions_raise_with_recovery_hint(kind, frm, to):
    with pytest.raises(ValueError) as ei:
        core.validate_lifecycle_transition(kind, frm, to)
    msg = str(ei.value)
    assert "illegal" in msg and kind in msg
    assert "purge" in msg


def test_same_state_is_a_noop():
    core.validate_lifecycle_transition("operation", "open", "open")


def test_opportunity_is_unguarded_by_design():
    core.validate_lifecycle_transition("opportunity", "anything", "whatever")


def test_operation_set_status_blocks_reopen():
    data = {"operations": [{"id": "op-1", "title": "x", "status": "closed",
                            "meta": {}}]}
    with pytest.raises(ValueError) as ei:
        core.operation_set_status(data, "op-1", "open")
    assert "illegal operation transition" in str(ei.value)


def test_operation_set_status_allows_legal_forward():
    data = {"operations": [{"id": "op-1", "title": "x", "status": "todo",
                            "meta": {}}]}
    core.operation_set_status(data, "op-1", "open")
    assert data["operations"][0]["status"] == "open"


def test_operation_close_routes_through_the_guard(monkeypatch):
    calls = []
    real = core.validate_lifecycle_transition

    def spy(kind, frm, to):
        calls.append((kind, frm, to))
        return real(kind, frm, to)

    monkeypatch.setattr(core, "validate_lifecycle_transition", spy)
    data = {"operations": [{"id": "op-1", "title": "x", "status": "open",
                            "meta": {}}]}
    core.operation_close(data, "op-1")
    assert ("operation", "open", "closed") in calls
    assert data["operations"][0]["status"] == "closed"


def test_operation_close_already_closed_rejects():
    data = {"operations": [{"id": "op-1", "title": "x", "status": "closed",
                            "meta": {}}]}
    with pytest.raises(ValueError):
        core.operation_close(data, "op-1")
