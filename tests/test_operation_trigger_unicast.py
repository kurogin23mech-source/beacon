from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import commands


@pytest.fixture
def project_with_op(tmp_path, monkeypatch):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir(parents=True)
    project = {
        "name": "test",
        "milestones": [],
        "operations": [
            {
                "id": "op-1",
                "title": "Test Op",
                "status": "open",
                "log_source": "test_log",
                "schedule": {"frequency": "weekdays",
                             "days": ["mon", "tue", "wed", "thu", "fri"]},
                "entries": [],
                "meta": {
                    "claimer_session_id": "sv-claimer-123",
                    "open_by": "sv-opener-456",
                },
            },
        ],
    }
    (beacon_dir / "project.json").write_text(
        json.dumps(project, ensure_ascii=False, indent=2))
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(beacon_dir / "project.json"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BEACON_OPERATION_TRIGGER_BROADCAST", raising=False)
    return tmp_path


def _set_op_meta(project_dir, **fields):
    pf = project_dir / ".beacon" / "project.json"
    data = json.loads(pf.read_text())
    op = data["operations"][0]
    op["meta"] = {**op.get("meta", {}), **fields}
    pf.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def test_resolver_prefers_claimer_over_owner(project_with_op):
    sid = commands._resolve_operation_trigger_recipient("op-1")
    assert sid == "sv-claimer-123"


def test_resolver_falls_back_to_open_by_when_no_claim(project_with_op):
    _set_op_meta(project_with_op, claimer_session_id="")
    sid = commands._resolve_operation_trigger_recipient("op-1")
    assert sid == "sv-opener-456"


def test_resolver_returns_empty_when_neither_set(project_with_op):
    _set_op_meta(project_with_op, claimer_session_id="", open_by="")
    sid = commands._resolve_operation_trigger_recipient("op-1")
    assert sid == ""


def test_resolver_honours_broadcast_env_flag(project_with_op, monkeypatch):
    monkeypatch.setenv("BEACON_OPERATION_TRIGGER_BROADCAST", "1")
    sid = commands._resolve_operation_trigger_recipient("op-1")
    assert sid == ""


def test_resolver_returns_empty_for_unknown_op(project_with_op):
    sid = commands._resolve_operation_trigger_recipient("op-nonexistent")
    assert sid == ""


def test_resolver_strips_whitespace(project_with_op):
    _set_op_meta(project_with_op, claimer_session_id="   ", open_by="sv-x")
    sid = commands._resolve_operation_trigger_recipient("op-1")
    assert sid == "sv-x"
