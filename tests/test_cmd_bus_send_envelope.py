from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import commands
import cmd_bus


class _StubApiClient:
    def __init__(
        self,
        *,
        issue_error: Exception | None = None,
        issue_payload: dict | None = None,
    ):
        self.issue_calls: list[dict] = []
        self.post_calls: list[dict] = []
        self.issue_error = issue_error
        self.issue_payload = issue_payload

    def issue_bus_envelope(
        self,
        project_id,
        *,
        tier,
        actions_authorized=None,
        scope=None,
        data_class="free",
        conversation_id=None,
        in_reply_to=None,
        chain_depth=0,
        ttl_seconds=3600,
    ):
        self.issue_calls.append({
            "project_id": project_id,
            "tier": tier,
            "actions_authorized": list(actions_authorized or []),
            "data_class": data_class,
        })
        if self.issue_error is not None:
            raise self.issue_error
        return self.issue_payload or {
            "tier": tier,
            "actions_authorized": list(actions_authorized or []),
            "data_class": data_class,
            "signature": "stub-sig",
        }

    def post_bus_event(
        self,
        project_id,
        channel,
        *,
        sender_session_id="",
        payload=None,
        delivery="propose-to-ai",
        envelope=None,
        requested_action=None,
        context="",
        rationale="",
        client_event_id="",
        is_retry=False,
    ):
        self.post_calls.append({
            "project_id": project_id,
            "channel": channel,
            "sender_session_id": sender_session_id,
            "payload": payload or {},
            "delivery": delivery,
            "envelope": envelope,
            "requested_action": requested_action,
            "context": context,
            "rationale": rationale,
        })
        return {
            "event_id": f"e-{len(self.post_calls)}",
            "channel": channel,
            "delivery": delivery,
            "created_at": "2026-06-07T00:00:00.000000Z",
        }


@pytest.fixture
def stub(monkeypatch):
    stub = _StubApiClient()
    monkeypatch.setattr(
        cmd_bus, "_get_api_client",
        lambda: (stub, {"project_id": "proj-1"}),
    )
    return stub


def _clear_bus_env(monkeypatch):
    for key in (
        "BEACON_BUS_CHANNEL", "BEACON_BUS_PAYLOAD", "BEACON_BUS_SENDER",
        "BEACON_BUS_DELIVERY", "BEACON_BUS_IN_REPLY_TO", "BEACON_JSON",
        "BEACON_BUS_RECIPIENT_SESSION", "BEACON_BUS_ACTION",
        "BEACON_BUS_NO_ENVELOPE", "BEACON_BUS_PROJECT_ID",
    ):
        monkeypatch.delenv(key, raising=False)


def test_send_issues_envelope_before_post(monkeypatch, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ops")
    cmd_bus.cmd_bus_send()

    assert len(stub.issue_calls) == 1
    assert len(stub.post_calls) == 1
    issue = stub.issue_calls[0]
    post = stub.post_calls[0]

    assert issue["tier"] == "T1"
    assert issue["actions_authorized"] == []
    assert issue["project_id"] == "proj-1"

    assert post["envelope"] is not None
    assert post["envelope"]["tier"] == "T1"
    assert post["requested_action"] is None


def test_send_with_single_action_propagates_to_envelope_and_request(
    monkeypatch, stub,
):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ops")
    monkeypatch.setenv("BEACON_BUS_ACTION", "status_check")
    cmd_bus.cmd_bus_send()

    assert stub.issue_calls[0]["actions_authorized"] == ["status_check"]
    assert stub.post_calls[0]["requested_action"] == "status_check"


def test_send_with_multiple_actions_grants_all_but_no_single_request(
    monkeypatch, stub,
):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ops")
    monkeypatch.setenv("BEACON_BUS_ACTION", "status_check,refresh_cache")
    cmd_bus.cmd_bus_send()

    assert stub.issue_calls[0]["actions_authorized"] == [
        "status_check", "refresh_cache",
    ]
    assert stub.post_calls[0]["requested_action"] is None


def test_no_envelope_flag_skips_issuance(monkeypatch, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ops")
    monkeypatch.setenv("BEACON_BUS_NO_ENVELOPE", "1")
    monkeypatch.setenv("BEACON_BUS_ACTION", "status_check")
    cmd_bus.cmd_bus_send()

    assert stub.issue_calls == []
    assert len(stub.post_calls) == 1
    assert stub.post_calls[0]["envelope"] is None
    assert stub.post_calls[0]["requested_action"] is None


def test_send_falls_back_on_issue_404(monkeypatch, capsys):
    _clear_bus_env(monkeypatch)
    stub = _StubApiClient(
        issue_error=RuntimeError("API error 404: not found"),
    )
    monkeypatch.setattr(
        cmd_bus, "_get_api_client",
        lambda: (stub, {"project_id": "proj-1"}),
    )
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ops")

    cmd_bus.cmd_bus_send()

    assert len(stub.issue_calls) == 1
    assert len(stub.post_calls) == 1
    assert stub.post_calls[0]["envelope"] is None
    assert stub.post_calls[0]["requested_action"] is None

    err = capsys.readouterr().err
    assert "404" in err
    assert "legacy" in err


def test_send_does_not_swallow_prod_write_guard(monkeypatch):
    import cloud_write_guard
    _clear_bus_env(monkeypatch)
    stub = _StubApiClient(
        issue_error=cloud_write_guard.ProdWriteBlocked("refusing prod bus write"))
    monkeypatch.setattr(
        cmd_bus, "_get_api_client",
        lambda: (stub, {"project_id": "proj-1"}),
    )
    monkeypatch.setattr(cmd_bus, "_bus_budget_consume_one",
                        lambda: (True, {"total": 0, "used": 0, "armed": False}))
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ops")

    with pytest.raises(cloud_write_guard.ProdWriteBlocked):
        cmd_bus.cmd_bus_send()
    assert len(stub.post_calls) == 0


def test_send_falls_back_on_issue_400(monkeypatch, capsys):
    _clear_bus_env(monkeypatch)
    stub = _StubApiClient(
        issue_error=RuntimeError(
            "API error 400: action wildcards forbidden"
        ),
    )
    monkeypatch.setattr(
        cmd_bus, "_get_api_client",
        lambda: (stub, {"project_id": "proj-1"}),
    )
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ops")

    cmd_bus.cmd_bus_send()

    assert len(stub.post_calls) == 1
    assert stub.post_calls[0]["envelope"] is None
    err = capsys.readouterr().err
    assert "400" in err
    assert "legacy" in err


def test_send_falls_back_on_issue_transport_error(monkeypatch, capsys):
    _clear_bus_env(monkeypatch)
    stub = _StubApiClient(
        issue_error=ConnectionError("Cannot connect to API"),
    )
    monkeypatch.setattr(
        cmd_bus, "_get_api_client",
        lambda: (stub, {"project_id": "proj-1"}),
    )
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ops")

    cmd_bus.cmd_bus_send()

    assert len(stub.post_calls) == 1
    assert stub.post_calls[0]["envelope"] is None
    err = capsys.readouterr().err
    assert "legacy" in err


def test_send_payload_does_not_change_tier(monkeypatch, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ops")
    monkeypatch.setenv("BEACON_BUS_PAYLOAD", json.dumps({"ping": "ok"}))
    cmd_bus.cmd_bus_send()

    assert stub.issue_calls[0]["tier"] == "T1"
