import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import app


def _capture_fire(monkeypatch, op):
    monkeypatch.setattr(
        app.db, "list_operation_envelopes",
        lambda pid, op_id=None, status=None: [{"envelope": {"stub": True}}],
    )
    captured = {}
    monkeypatch.setattr(
        app.db, "append_bus_event",
        lambda pid, bus_data: captured.setdefault("bus_data", bus_data),
    )
    project = {"id": "p1", "operations": [op], "documents": []}
    result = app._fire_operation("p1", project, op, "2026-07-15T00:00:00Z")
    return result, captured.get("bus_data")


def test_default_operation_targets_operation_execute(monkeypatch):
    op = {"id": "op-1", "status": "open", "meta": {"server_tick": True}}
    result, bus = _capture_fire(monkeypatch, op)
    assert result["fired"] is True
    assert bus["payload"]["execute_skill"] == "beacon-operation-execute"
    assert "/beacon-operation-execute" in bus["payload"]["message"]


def test_reply_watch_operation_targets_reply_watch_skill(monkeypatch):
    op = {"id": "op-2", "status": "open",
          "meta": {"server_tick": True,
                   "execute_skill": "beacon-sales-reply-watch"}}
    result, bus = _capture_fire(monkeypatch, op)
    assert result["fired"] is True
    assert bus["payload"]["execute_skill"] == "beacon-sales-reply-watch"
    assert "/beacon-sales-reply-watch" in bus["payload"]["message"]
    assert "/beacon-operation-execute" not in bus["payload"]["message"]


def test_blank_execute_skill_falls_back_to_default(monkeypatch):
    op = {"id": "op-3", "status": "open",
          "meta": {"server_tick": True, "execute_skill": "  "}}
    result, bus = _capture_fire(monkeypatch, op)
    assert result["fired"] is True
    assert bus["payload"]["execute_skill"] == "beacon-operation-execute"
