from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import api_client


def _client_capturing(posts):
    c = api_client.ApiClient.__new__(api_client.ApiClient)

    def _post(path, body=None, *a, **k):
        posts.append(dict(body or {}))
        return {"event_id": "e-stub", "client_event_id": (body or {}).get("client_event_id")}

    c.post = _post
    return c


def test_is_retry_seeds_body():
    posts: list[dict] = []
    c = _client_capturing(posts)
    c.post_bus_event("p", "dm", payload={"text": "hi"},
                     client_event_id="ce-key", is_retry=True)
    assert posts[-1]["client_event_id"] == "ce-key"
    assert posts[-1]["is_retry"] is True


def test_first_send_has_key_but_no_retry_flag():
    posts: list[dict] = []
    c = _client_capturing(posts)
    c.post_bus_event("p", "dm", payload={"text": "hi"})
    assert posts[-1]["client_event_id"].startswith("ce-")
    assert "is_retry" not in posts[-1]


def test_ambiguous_failure_retries_same_key_with_is_retry():
    posts: list[dict] = []
    c = api_client.ApiClient.__new__(api_client.ApiClient)
    calls = {"n": 0}

    def _post(path, body=None, *a, **k):
        posts.append(dict(body or {}))
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("ambiguous transport drop")
        return {"event_id": "e-stub"}

    c.post = _post
    import time as _t
    orig_sleep = _t.sleep
    _t.sleep = lambda *_a, **_k: None
    try:
        c.post_bus_event("p", "dm", payload={"text": "hi"}, max_retries=2)
    finally:
        _t.sleep = orig_sleep
    assert len(posts) == 2, "ambiguous failure should retry once"
    assert posts[0]["client_event_id"] == posts[1]["client_event_id"]
    assert "is_retry" not in posts[0]
    assert posts[1]["is_retry"] is True


def test_definite_server_error_is_not_retried():
    posts: list[dict] = []
    c = api_client.ApiClient.__new__(api_client.ApiClient)

    def _post(path, body=None, *a, **k):
        posts.append(dict(body or {}))
        raise RuntimeError("403: forbidden")

    c.post = _post
    with pytest.raises(RuntimeError):
        c.post_bus_event("p", "dm", payload={"text": "hi"})
    assert len(posts) == 1, "a definite server response must not be resent"


def test_stub_signature_is_subset_of_real_post_bus_event():
    import inspect
    import importlib.util
    real = set(inspect.signature(
        api_client.ApiClient.post_bus_event).parameters.keys())
    spec = importlib.util.spec_from_file_location(
        "_tbc", os.path.join(os.path.dirname(__file__), "test_bus_cli.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    stub_params = set(inspect.signature(
        mod._StubApiClient.post_bus_event).parameters.keys())
    missing = stub_params - real
    assert not missing, (
        f"stub post_bus_event has params the real one lacks: {missing} — "
        "the stub has drifted from api_client.ApiClient.post_bus_event."
    )
    assert {"client_event_id", "is_retry"} <= stub_params
