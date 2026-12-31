from __future__ import annotations

import json
import os
import time

try:
    import redis as _redis
except ImportError:
    _redis = None

try:
    from redis.retry import Retry as _Retry
    from redis.backoff import NoBackoff as _NoBackoff

    _NO_RETRY = _Retry(_NoBackoff(), 0)
except Exception:
    _NO_RETRY = None


def _env(*names: str, default: str | None = None) -> str | None:
    for n in names:
        v = os.environ.get(n)
        if v is not None and v != "":
            return v
    return default


_CLIENT = None
_CLIENT_RETRY_COOLDOWN_S = 30
_CLIENT_RETRY_AT = 0.0


def _client():
    global _CLIENT, _CLIENT_RETRY_AT
    if _redis is None:
        return None
    if _CLIENT is not None:
        return _CLIENT
    if time.time() < _CLIENT_RETRY_AT:
        return None
    try:
        _extra = {"retry": _NO_RETRY} if _NO_RETRY else {}
        _CLIENT = _redis.Redis(
            host=_env("BEACON_REDIS_HOST", "REDIS_HOST", default="127.0.0.1"),
            port=int(_env("BEACON_REDIS_PORT", "REDIS_PORT", default="6379")),
            password=_env("BEACON_REDIS_PASSWORD", "REDIS_PASSWORD") or None,
            socket_connect_timeout=1,
            socket_timeout=1,
            decode_responses=True,
            **_extra,
        )
        _CLIENT.ping()
    except Exception:
        _CLIENT = None
        _CLIENT_RETRY_AT = time.time() + _CLIENT_RETRY_COOLDOWN_S
        return None
    return _CLIENT


def available() -> bool:
    return _client() is not None


def incr_fixed_window(ident: str, window_seconds: int) -> int | None:
    r = _client()
    if r is None:
        return None
    try:
        window_id = int(time.time() // window_seconds)
        key = f"rl:{ident}:{window_id}"
        count = r.incr(key)
        if count == 1:
            r.expire(key, window_seconds + 1)
        return int(count)
    except Exception:
        return None


_WS_TTL_SECONDS = 60
_WS_KEY_GRACE = 10
_WS_PUSH_CHANNEL = "beacon:ws:push"


def _ws_conns_key(project_id: str, session_id: str) -> str:
    return f"beacon:ws:conns:{project_id}:{session_id}"


def ws_register(
    project_id: str, session_id: str, conn_id: str, *, ttl: int = _WS_TTL_SECONDS
) -> bool:
    r = _client()
    if r is None:
        return False
    try:
        key = _ws_conns_key(project_id, session_id)
        now = time.time()
        r.zremrangebyscore(key, "-inf", now)
        r.zadd(key, {conn_id: now + ttl})
        r.expire(key, ttl + _WS_KEY_GRACE)
        return True
    except Exception:
        return False


ws_refresh = ws_register


def ws_unregister(project_id: str, session_id: str, conn_id: str) -> bool:
    r = _client()
    if r is None:
        return False
    try:
        r.zrem(_ws_conns_key(project_id, session_id), conn_id)
        return True
    except Exception:
        return False


def ws_session_live(project_id: str, session_id: str) -> bool | None:
    r = _client()
    if r is None:
        return None
    try:
        key = _ws_conns_key(project_id, session_id)
        now = time.time()
        return r.zcount(key, now, "+inf") > 0
    except Exception:
        return None


def publish_ws_push(project_id: str, event_id: str, *, kind: str = "bus_event") -> bool:
    r = _client()
    if r is None:
        return False
    try:
        r.publish(
            _WS_PUSH_CHANNEL,
            json.dumps({"project_id": project_id, "event_id": event_id, "kind": kind}),
        )
        return True
    except Exception:
        return False


def ws_push_subscription():
    r = _client()
    if r is None:
        return None
    try:
        p = r.pubsub(ignore_subscribe_messages=True)
        p.subscribe(_WS_PUSH_CHANNEL)
        return p
    except Exception:
        return None
