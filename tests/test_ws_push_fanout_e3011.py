from __future__ import annotations

import asyncio
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ["BEACON_OPERATIONS_BACKEND"] = "mock"

import app as app_module


def test_fanout_always_delivers_local_and_publishes(monkeypatch):
    pub, delivered = [], []
    monkeypatch.setattr(
        app_module.redis_client, "publish_ws_push",
        lambda pid, eid, **kw: pub.append((pid, eid)) or True,
    )

    async def _fake_local(pid, eid):
        delivered.append((pid, eid))

    monkeypatch.setattr(app_module, "_deliver_bus_signal_local", _fake_local)
    asyncio.run(app_module._fanout_bus_event("p1", {"event_id": "e1"}))
    assert delivered == [("p1", "e1")]
    assert pub == [("p1", "e1")]


def test_fanout_local_delivery_survives_redis_down(monkeypatch):
    delivered = []
    monkeypatch.setattr(
        app_module.redis_client, "publish_ws_push", lambda pid, eid, **kw: False
    )

    async def _fake_local(pid, eid):
        delivered.append((pid, eid))

    monkeypatch.setattr(app_module, "_deliver_bus_signal_local", _fake_local)
    asyncio.run(app_module._fanout_bus_event("p1", {"event_id": "e2"}))
    assert delivered == [("p1", "e2")]


def test_dispatch_delivers_message_to_local_clients(monkeypatch):
    monkeypatch.setattr(app_module, "_event_loop", object())
    monkeypatch.setattr(app_module, "_ws_connections", {"p1": {object()}})
    scheduled = []

    def _fake_schedule(coro, loop):
        scheduled.append(coro)

    monkeypatch.setattr(app_module.asyncio, "run_coroutine_threadsafe", _fake_schedule)

    msg = {"type": "message",
           "data": json.dumps({"project_id": "p1", "event_id": "e9"})}
    assert app_module._dispatch_ws_push_message(msg) is True
    assert len(scheduled) == 1
    scheduled[0].close()


def test_dispatch_skips_when_no_local_connection(monkeypatch):
    monkeypatch.setattr(app_module, "_event_loop", object())
    monkeypatch.setattr(app_module, "_ws_connections", {"p1": {object()}})
    scheduled = []
    monkeypatch.setattr(
        app_module.asyncio, "run_coroutine_threadsafe",
        lambda coro, loop: scheduled.append(coro),
    )
    msg = {"type": "message",
           "data": json.dumps({"project_id": "p-other", "event_id": "e9"})}
    assert app_module._dispatch_ws_push_message(msg) is False
    assert scheduled == []


def test_dispatch_ignores_non_message_and_bad_json(monkeypatch):
    monkeypatch.setattr(app_module, "_event_loop", object())
    monkeypatch.setattr(app_module, "_ws_connections", {"p1": {object()}})
    monkeypatch.setattr(
        app_module.asyncio, "run_coroutine_threadsafe",
        lambda coro, loop: None,
    )
    assert app_module._dispatch_ws_push_message({"type": "subscribe"}) is False
    assert app_module._dispatch_ws_push_message(
        {"type": "message", "data": "{not json"}) is False


def test_subscriber_returns_quietly_when_redis_py_absent(monkeypatch):
    monkeypatch.setattr(app_module.redis_client, "_redis", None)
    app_module._run_ws_push_subscriber()
