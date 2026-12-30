from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import commands
import cmd_bus


@pytest.fixture
def project_dir(tmp_path, monkeypatch):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir(parents=True)
    (beacon_dir / "project.json").write_text(
        json.dumps({"name": "test", "milestones": []}))
    monkeypatch.setenv(
        "BEACON_PROJECT_FILE",
        str(beacon_dir / "project.json"),
    )
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _clear_bus_env(monkeypatch):
    for k in ("BEACON_BUS_BUDGET_N", "BEACON_BUS_CHANNEL",
              "BEACON_BUS_PAYLOAD", "BEACON_BUS_SENDER",
              "BEACON_BUS_DELIVERY", "BEACON_JSON",
              "BEACON_BUS_IN_REPLY_TO", "BEACON_BUS_MANUAL"):
        monkeypatch.delenv(k, raising=False)


def test_grant_writes_budget_file_with_expected_schema(project_dir,
                                                         monkeypatch, capsys):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "5")
    cmd_bus.cmd_bus_budget_grant()
    path = project_dir / ".beacon" / "bus-budget.json"
    assert path.exists()
    data = json.loads(path.read_text())
    assert data["total"] == 5
    assert data["used"] == 0
    assert data["granted_at"].endswith("Z")
    assert data["channels"] == []


def test_grant_rejects_non_integer(project_dir, monkeypatch, capsys):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "five")
    with pytest.raises(SystemExit) as exc:
        cmd_bus.cmd_bus_budget_grant()
    assert exc.value.code == 1


def test_grant_rejects_zero_or_negative(project_dir, monkeypatch, capsys):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "0")
    with pytest.raises(SystemExit):
        cmd_bus.cmd_bus_budget_grant()


def test_show_when_not_granted(project_dir, monkeypatch, capsys):
    _clear_bus_env(monkeypatch)
    cmd_bus.cmd_bus_budget_show()
    out = capsys.readouterr().out
    assert "not granted" in out
    assert "autonomous mode disabled" in out


def test_show_when_armed(project_dir, monkeypatch, capsys):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "3")
    cmd_bus.cmd_bus_budget_grant()
    capsys.readouterr()
    cmd_bus.cmd_bus_budget_show()
    out = capsys.readouterr().out
    assert "0/3 used" in out
    assert "3 remaining" in out
    assert "armed" in out


def test_clear_removes_budget_file(project_dir, monkeypatch, capsys):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "5")
    cmd_bus.cmd_bus_budget_grant()
    capsys.readouterr()
    path = project_dir / ".beacon" / "bus-budget.json"
    assert path.exists()
    cmd_bus.cmd_bus_budget_clear()
    assert not path.exists()


def test_clear_when_no_budget_is_idempotent(project_dir, monkeypatch, capsys):
    _clear_bus_env(monkeypatch)
    cmd_bus.cmd_bus_budget_clear()
    capsys.readouterr()


def test_consume_allows_when_no_budget_file(project_dir, monkeypatch, capsys):
    _clear_bus_env(monkeypatch)
    allowed, state = cmd_bus._bus_budget_consume_one()
    assert allowed is True
    assert state.get("armed") is False


def test_consume_decrements_when_armed(project_dir, monkeypatch, capsys):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "3")
    cmd_bus.cmd_bus_budget_grant()
    capsys.readouterr()
    allowed, state = cmd_bus._bus_budget_consume_one()
    assert allowed is True
    assert state["used"] == 1
    allowed, state = cmd_bus._bus_budget_consume_one()
    assert state["used"] == 2


def test_consume_refuses_when_exhausted(project_dir, monkeypatch, capsys):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "2")
    cmd_bus.cmd_bus_budget_grant()
    capsys.readouterr()
    assert cmd_bus._bus_budget_consume_one()[0] is True
    assert cmd_bus._bus_budget_consume_one()[0] is True
    allowed, state = cmd_bus._bus_budget_consume_one()
    assert allowed is False
    assert state["used"] == 2


def test_consume_treats_corrupted_file_as_no_budget(project_dir, monkeypatch,
                                                     capsys):
    _clear_bus_env(monkeypatch)
    path = project_dir / ".beacon" / "bus-budget.json"
    path.write_text("{this is not json")
    allowed, state = cmd_bus._bus_budget_consume_one()
    assert allowed is True
    assert state.get("armed") is False


class _StubClient:
    def __init__(self):
        self.calls = []

    def post_bus_event(self, project_id, channel, *, sender_session_id="",
                       payload=None, delivery="propose-to-ai",
                       envelope=None, requested_action=None,
                       context="", rationale="", client_event_id="", is_retry=False):
        self.calls.append({
            "channel": channel, "sender": sender_session_id,
            "payload": payload or {}, "delivery": delivery,
            "envelope": envelope, "requested_action": requested_action,
            "context": context, "rationale": rationale,
        })
        return {
            "event_id": f"e-{len(self.calls)}",
            "channel": channel, "sender_session_id": sender_session_id,
            "payload": payload or {}, "delivery": delivery,
            "created_at": "2026-06-07T01:50:00.000000Z",
        }

    def issue_bus_envelope(self, project_id, *, tier, actions_authorized=None,
                            scope=None, data_class="free",
                            conversation_id=None, in_reply_to=None,
                            chain_depth=0, ttl_seconds=3600):
        return {
            "tier": tier,
            "actions_authorized": list(actions_authorized or []),
            "data_class": data_class,
            "signature": "stub-sig",
        }


@pytest.fixture
def stub_client(monkeypatch):
    stub = _StubClient()
    monkeypatch.setattr(
        cmd_bus, "_get_api_client",
        lambda: (stub, {"project_id": "proj-1"}),
    )
    return stub


def test_manual_send_without_in_reply_to_bypasses_gate(project_dir, monkeypatch,
                                                        capsys, stub_client):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ch")
    cmd_bus.cmd_bus_send()
    out = capsys.readouterr().out
    assert "Sent:" in out
    assert "budget" not in out
    assert len(stub_client.calls) == 1


def test_reply_refused_when_no_budget_granted(project_dir, monkeypatch, capsys,
                                                stub_client):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ch")
    monkeypatch.setenv("BEACON_BUS_IN_REPLY_TO", "e-original")
    with pytest.raises(SystemExit) as exc:
        cmd_bus.cmd_bus_send()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "no auto-reply budget is granted" in err
    assert "human approval" in err
    assert len(stub_client.calls) == 0


def test_reply_succeeds_after_budget_grant(project_dir, monkeypatch, capsys,
                                             stub_client):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "3")
    cmd_bus.cmd_bus_budget_grant()
    capsys.readouterr()
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ch")
    monkeypatch.setenv("BEACON_BUS_IN_REPLY_TO", "e-original")
    cmd_bus.cmd_bus_send()
    out = capsys.readouterr().out
    assert "Sent:" in out
    assert "budget: 1/3" in out
    assert "2 remaining" in out
    assert len(stub_client.calls) == 1
    assert stub_client.calls[0]["payload"]["in_reply_to"] == "e-original"


def test_reply_refused_when_budget_exhausted(project_dir, monkeypatch, capsys,
                                               stub_client):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "2")
    cmd_bus.cmd_bus_budget_grant()
    capsys.readouterr()
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ch")
    monkeypatch.setenv("BEACON_BUS_IN_REPLY_TO", "e-original")
    cmd_bus.cmd_bus_send()
    cmd_bus.cmd_bus_send()
    capsys.readouterr()
    with pytest.raises(SystemExit) as exc:
        cmd_bus.cmd_bus_send()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "exhausted" in err
    assert "2/2" in err
    assert len(stub_client.calls) == 2


def test_manual_send_still_works_even_with_budget_exhausted(project_dir,
                                                              monkeypatch, capsys,
                                                              stub_client):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "1")
    cmd_bus.cmd_bus_budget_grant()
    capsys.readouterr()
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ch")
    monkeypatch.setenv("BEACON_BUS_IN_REPLY_TO", "e-x")
    cmd_bus.cmd_bus_send()
    capsys.readouterr()
    monkeypatch.delenv("BEACON_BUS_IN_REPLY_TO", raising=False)
    with pytest.raises(SystemExit) as exc:
        cmd_bus.cmd_bus_send()
    assert exc.value.code == 1
    assert "budget exhausted" in capsys.readouterr().err
    assert len(stub_client.calls) == 1, "gated bare send must not reach the client"
    monkeypatch.setenv("BEACON_BUS_MANUAL", "1")
    cmd_bus.cmd_bus_send()
    out = capsys.readouterr().out
    assert "Sent:" in out
    assert len(stub_client.calls) == 2


def test_armed_bare_send_is_gated_without_in_reply_to(project_dir, monkeypatch,
                                                      capsys, stub_client):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "3")
    cmd_bus.cmd_bus_budget_grant()
    capsys.readouterr()
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ch")
    cmd_bus.cmd_bus_send()
    assert "Sent:" in capsys.readouterr().out
    budget = json.loads(
        (project_dir / ".beacon" / "bus-budget.json").read_text())
    assert budget["used"] == 1, "armed bare send must consume a budget slot"


def test_armed_manual_override_bypasses_gate(project_dir, monkeypatch, capsys,
                                              stub_client):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "2")
    cmd_bus.cmd_bus_budget_grant()
    capsys.readouterr()
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ch")
    monkeypatch.setenv("BEACON_BUS_MANUAL", "1")
    cmd_bus.cmd_bus_send()
    capsys.readouterr()
    budget = json.loads(
        (project_dir / ".beacon" / "bus-budget.json").read_text())
    assert budget["used"] == 0, "--manual override must not consume budget"
    assert stub_client.calls, "manual send must reach the client"
    assert stub_client.calls[-1]["payload"].get("manual_override") is True


def test_reply_json_mode_includes_budget_state(project_dir, monkeypatch, capsys,
                                                 stub_client):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "5")
    cmd_bus.cmd_bus_budget_grant()
    capsys.readouterr()
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ch")
    monkeypatch.setenv("BEACON_BUS_IN_REPLY_TO", "e-original")
    monkeypatch.setenv("BEACON_JSON", "1")
    cmd_bus.cmd_bus_send()
    out = capsys.readouterr().out.strip()
    parsed = json.loads(out)
    assert parsed["channel"] == "ch"
    assert parsed["_budget"]["remaining"] == 4
    assert parsed["_budget"]["used"] == 1
    assert parsed["_budget"]["total"] == 5


def test_grant_refused_under_operation_auto_execute(project_dir, monkeypatch,
                                                      capsys):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_OPERATION_AUTO_EXECUTE", "1")
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "5")
    with pytest.raises(SystemExit) as exc:
        cmd_bus.cmd_bus_budget_grant()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "T1-only" in err
    assert "structural禁止帯" in err or "AI self-escalation" in err
    path = project_dir / ".beacon" / "bus-budget.json"
    assert not path.exists()


def test_grant_refused_when_operation_envelope_id_set(project_dir, monkeypatch,
                                                       capsys):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_OPERATION_ENVELOPE_ID", "env-test-123")
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "5")
    with pytest.raises(SystemExit) as exc:
        cmd_bus.cmd_bus_budget_grant()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "T1-only" in err


def test_grant_allowed_when_no_operation_context(project_dir, monkeypatch,
                                                   capsys):
    _clear_bus_env(monkeypatch)
    monkeypatch.delenv("BEACON_OPERATION_AUTO_EXECUTE", raising=False)
    monkeypatch.delenv("BEACON_OPERATION_ENVELOPE_ID", raising=False)
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "5")
    cmd_bus.cmd_bus_budget_grant()
    path = project_dir / ".beacon" / "bus-budget.json"
    assert path.exists()
    data = json.loads(path.read_text())
    assert data["total"] == 5


def test_reply_refunds_budget_when_cloud_call_fails(project_dir, monkeypatch,
                                                    capsys):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_BUDGET_N", "3")
    cmd_bus.cmd_bus_budget_grant()
    capsys.readouterr()

    class _Boom:
        def post_bus_event(self, *a, **kw):
            raise RuntimeError("cloud is down")

        def issue_bus_envelope(self, *a, **kw):
            raise RuntimeError("cloud is down")

    monkeypatch.setattr(cmd_bus, "_get_api_client",
                        lambda: (_Boom(), {"project_id": "p"}))
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ch")
    monkeypatch.setenv("BEACON_BUS_IN_REPLY_TO", "e-x")
    with pytest.raises(RuntimeError):
        cmd_bus.cmd_bus_send()
    budget = json.loads(
        (project_dir / ".beacon" / "bus-budget.json").read_text())
    assert budget["used"] == 0, "a failed send must refund the consumed slot"


