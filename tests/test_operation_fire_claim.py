from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import commands
import cmd_trigger


@pytest.fixture
def project_with_open_op(tmp_path, monkeypatch):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir(parents=True)
    project = {
        "name": "test",
        "milestones": [],
        "operations": [
            {
                "id": "op-1",
                "title": "Daily Op",
                "status": "open",
                "log_source": "test_log",
                "schedule": {
                    "frequency": "daily",
                    "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
                },
                "entries": [],
                "meta": {},
            },
        ],
    }
    (beacon_dir / "project.json").write_text(
        json.dumps(project, ensure_ascii=False, indent=2))
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(beacon_dir / "project.json"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BEACON_OPERATION_TRIGGER_BROADCAST", raising=False)
    return tmp_path


def test_local_mode_returns_true(project_with_open_op):
    assert commands._claim_operation_fire_for_bus_push("op-1") is True


def test_cloud_mode_claimed_true(project_with_open_op, monkeypatch):
    _stub_cloud_config(project_with_open_op)
    _stub_api_client(monkeypatch, response={"claimed": True,
                                            "claimed_by": "sv-me",
                                            "claimed_at": "2026-06-24T00:00:00Z"})
    assert commands._claim_operation_fire_for_bus_push("op-1") is True


def test_cloud_mode_claimed_false(project_with_open_op, monkeypatch):
    _stub_cloud_config(project_with_open_op)
    _stub_api_client(monkeypatch,
                     response={"claimed": False,
                               "claimed_by": "sv-other",
                               "claimed_at": "2026-06-24T00:00:00Z"})
    assert commands._claim_operation_fire_for_bus_push("op-1") is False


def test_cloud_mode_network_failure_returns_true(project_with_open_op,
                                                 monkeypatch):
    _stub_cloud_config(project_with_open_op)

    def raising_post(*_args, **_kwargs):
        raise RuntimeError("simulated network failure")

    _stub_api_client(monkeypatch, post_override=raising_post)
    assert commands._claim_operation_fire_for_bus_push("op-1") is True


def test_cloud_mode_missing_credentials_returns_true(project_with_open_op,
                                                    monkeypatch):
    _stub_cloud_config(project_with_open_op)
    monkeypatch.setitem(sys.modules, "auth", _FakeAuth(missing_creds=True))
    assert commands._claim_operation_fire_for_bus_push("op-1") is True


def test_rate_limited_429_returns_false_and_skips_push(project_with_open_op,
                                                       monkeypatch):
    _stub_cloud_config(project_with_open_op)

    def raising_post(*_args, **_kwargs):
        raise RuntimeError("API error 429: Rate exceeded.")

    _stub_api_client(monkeypatch, post_override=raising_post)
    assert commands._claim_operation_fire_for_bus_push("op-1") is False


def test_circuit_open_returns_false(project_with_open_op, monkeypatch):
    _stub_cloud_config(project_with_open_op)

    def raising_post(*_args, **_kwargs):
        raise RuntimeError(
            "API circuit open (recent 429 storm); cooling down for 42.0s."
        )

    _stub_api_client(monkeypatch, post_override=raising_post)
    assert commands._claim_operation_fire_for_bus_push("op-1") is False


def test_generic_network_failure_still_fails_open(project_with_open_op,
                                                   monkeypatch):
    _stub_cloud_config(project_with_open_op)

    def raising_post(*_args, **_kwargs):
        raise ConnectionError("Cannot connect to API (dns unavailable)")

    _stub_api_client(monkeypatch, post_override=raising_post)
    assert commands._claim_operation_fire_for_bus_push("op-1") is True


def test_malformed_response_still_fails_open(project_with_open_op,
                                              monkeypatch):
    _stub_cloud_config(project_with_open_op)

    def raising_post(*_args, **_kwargs):
        raise AttributeError("'str' object has no attribute 'get'")

    _stub_api_client(monkeypatch, post_override=raising_post)
    assert commands._claim_operation_fire_for_bus_push("op-1") is True


def test_auto_fire_skips_bus_push_when_claim_lost(project_with_open_op,
                                                  monkeypatch):
    monkeypatch.setattr(commands, "_claim_operation_fire_for_bus_push",
                        lambda _op_id: False)
    push_calls: list[tuple] = []
    monkeypatch.setattr(commands, "_push_operation_trigger_to_bus",
                        lambda *args, **kw: push_calls.append((args, kw)))

    monkeypatch.setattr(cmd_trigger, "_claim_operation_fire_for_bus_push", commands._claim_operation_fire_for_bus_push)
    monkeypatch.setattr(cmd_trigger, "_push_operation_trigger_to_bus", commands._push_operation_trigger_to_bus)
    commands._auto_fire_operation_triggers()

    assert push_calls == [], (
        "bus push must be suppressed when cloud claim is lost; "
        f"saw {len(push_calls)} push call(s)"
    )
    trig_path = (project_with_open_op / ".beacon" / "triggers"
                 / "operation_check_op-1.json")
    assert trig_path.exists(), (
        "local trigger file must still be written even when bus push is "
        "skipped — `beacon trigger check` output is a per-cwd concern"
    )


def test_auto_fire_pushes_bus_when_claim_won(project_with_open_op,
                                             monkeypatch):
    monkeypatch.setattr(commands, "_claim_operation_fire_for_bus_push",
                        lambda _op_id: True)
    push_calls: list[tuple] = []
    monkeypatch.setattr(commands, "_push_operation_trigger_to_bus",
                        lambda *args, **kw: push_calls.append((args, kw)))

    monkeypatch.setattr(cmd_trigger, "_claim_operation_fire_for_bus_push", commands._claim_operation_fire_for_bus_push)
    monkeypatch.setattr(cmd_trigger, "_push_operation_trigger_to_bus", commands._push_operation_trigger_to_bus)
    commands._auto_fire_operation_triggers()

    assert len(push_calls) == 1, (
        f"expected 1 bus push, saw {len(push_calls)}"
    )
    assert push_calls[0][0][0] == "op-1"


def _stub_cloud_config(project_dir):
    cloud_path = project_dir / ".beacon" / "cloud.json"
    cloud_path.write_text(json.dumps({"project_id": "test-project-123"}))


def _stub_api_client(monkeypatch, *, response=None, post_override=None):
    class _StubClient:
        def __init__(self, *_args, **_kwargs):
            pass

        def claim_operation_fire(self, project_id, op_id, session_id=""):
            if post_override is not None:
                return post_override(project_id, op_id, session_id)
            return dict(response or {})

    fake_api = type(sys)("api_client")
    fake_api.ApiClient = _StubClient
    monkeypatch.setitem(sys.modules, "api_client", fake_api)

    monkeypatch.setitem(sys.modules, "auth", _FakeAuth())

    monkeypatch.setattr(commands, "_resolve_active_api_url",
                        lambda: "https://test")
    monkeypatch.setattr(commands, "_extract_token", lambda _creds: "token-stub",
                        raising=False)


class _FakeAuth:
    def __init__(self, missing_creds: bool = False):
        self._missing = missing_creds

    def load_credentials(self):
        if self._missing:
            return None
        return {"token": "stub"}
