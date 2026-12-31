from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import redis_client


class _FakeRedis:
    def __init__(self):
        self.zsets: dict[str, dict[str, float]] = {}
        self.expires: dict[str, int] = {}
        self.published: list[tuple[str, str]] = []

    def zadd(self, key, mapping):
        z = self.zsets.setdefault(key, {})
        z.update(mapping)

    def zrem(self, key, member):
        z = self.zsets.get(key)
        if z is not None:
            z.pop(member, None)

    def zremrangebyscore(self, key, min_, max_):
        z = self.zsets.get(key)
        if z is None:
            return 0

        def _bound(v, default):
            if v == "+inf":
                return float("inf")
            if v == "-inf":
                return float("-inf")
            return float(v)

        lo = _bound(min_, float("-inf"))
        hi = _bound(max_, float("inf"))
        removed = [m for m, s in z.items() if lo <= s <= hi]
        for m in removed:
            z.pop(m, None)
        return len(removed)

    def zcount(self, key, min_, max_):
        z = self.zsets.get(key, {})

        def _bound(v, default):
            if v == "+inf":
                return float("inf")
            if v == "-inf":
                return float("-inf")
            return float(v)

        lo = _bound(min_, float("-inf"))
        hi = _bound(max_, float("inf"))
        return sum(1 for score in z.values() if lo <= score <= hi)

    def expire(self, key, ttl):
        self.expires[key] = ttl

    def publish(self, channel, message):
        self.published.append((channel, message))

    def pubsub(self, ignore_subscribe_messages=False):
        return _FakePubSub()


class _FakePubSub:
    def __init__(self):
        self.subscribed: list[str] = []

    def subscribe(self, channel):
        self.subscribed.append(channel)


@pytest.fixture
def fake(monkeypatch):
    fr = _FakeRedis()
    monkeypatch.setattr(redis_client, "_client", lambda: fr)
    return fr


@pytest.fixture
def redis_down(monkeypatch):
    monkeypatch.setattr(redis_client, "_client", lambda: None)


def test_register_makes_session_live(fake):
    assert redis_client.ws_register("proj", "sess-A", "conn-1") is True
    assert redis_client.ws_session_live("proj", "sess-A") is True


def test_unregister_makes_session_not_live(fake):
    redis_client.ws_register("proj", "sess-A", "conn-1")
    assert redis_client.ws_unregister("proj", "sess-A", "conn-1") is True
    assert redis_client.ws_session_live("proj", "sess-A") is False


def test_unknown_session_is_not_live(fake):
    assert redis_client.ws_session_live("proj", "never-seen") is False


def test_multiple_connections_one_disconnect_stays_live(fake):
    redis_client.ws_register("proj", "sess-A", "conn-1")
    redis_client.ws_register("proj", "sess-A", "conn-2")
    redis_client.ws_unregister("proj", "sess-A", "conn-1")
    assert redis_client.ws_session_live("proj", "sess-A") is True


def test_expired_connection_is_not_live(fake, monkeypatch):
    redis_client.ws_register("proj", "sess-A", "conn-stale", ttl=0)
    import time as _t

    real_time = _t.time()
    monkeypatch.setattr(redis_client.time, "time", lambda: real_time + 5)
    assert redis_client.ws_session_live("proj", "sess-A") is False


def test_refresh_extends_liveness(fake, monkeypatch):
    import time as _t

    base = _t.time()
    monkeypatch.setattr(redis_client.time, "time", lambda: base)
    redis_client.ws_register("proj", "sess-A", "conn-1", ttl=60)
    monkeypatch.setattr(redis_client.time, "time", lambda: base + 30)
    assert redis_client.ws_session_live("proj", "sess-A") is True
    assert redis_client.ws_refresh("proj", "sess-A", "conn-1", ttl=60) is True
    monkeypatch.setattr(redis_client.time, "time", lambda: base + 80)
    assert redis_client.ws_session_live("proj", "sess-A") is True


def test_register_prunes_expired_members(fake, monkeypatch):
    import time as _t

    base = _t.time()
    monkeypatch.setattr(redis_client.time, "time", lambda: base)
    redis_client.ws_register("proj", "sess-A", "c-stale", ttl=1)
    key = redis_client._ws_conns_key("proj", "sess-A")
    monkeypatch.setattr(redis_client.time, "time", lambda: base + 10)
    redis_client.ws_register("proj", "sess-A", "c-fresh", ttl=60)
    assert set(fake.zsets[key].keys()) == {"c-fresh"}


def test_key_gets_ttl_bound(fake):
    redis_client.ws_register("proj", "sess-A", "conn-1", ttl=60)
    key = redis_client._ws_conns_key("proj", "sess-A")
    assert fake.expires[key] == 60 + redis_client._WS_KEY_GRACE


def test_publish_ws_push_emits_signal_only(fake):
    assert redis_client.publish_ws_push("proj", "evt-123") is True
    assert len(fake.published) == 1
    channel, message = fake.published[0]
    assert channel == redis_client._WS_PUSH_CHANNEL
    import json

    payload = json.loads(message)
    assert payload == {"project_id": "proj", "event_id": "evt-123", "kind": "bus_event"}
    assert "payload" not in payload and "sender_session_id" not in payload


def test_push_subscription_subscribes_channel(fake):
    sub = redis_client.ws_push_subscription()
    assert sub is not None
    assert redis_client._WS_PUSH_CHANNEL in sub.subscribed


def test_fail_open_when_redis_down(redis_down):
    assert redis_client.ws_register("proj", "sess-A", "conn-1") is False
    assert redis_client.ws_refresh("proj", "sess-A", "conn-1") is False
    assert redis_client.ws_unregister("proj", "sess-A", "conn-1") is False
    assert redis_client.ws_session_live("proj", "sess-A") is None
    assert redis_client.publish_ws_push("proj", "evt-1") is False
    assert redis_client.ws_push_subscription() is None
