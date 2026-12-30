from __future__ import annotations

import json
import os
import sys
from typing import List

import pytest


_REPO_ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(_REPO_ROOT, "server"))
sys.path.insert(0, os.path.join(_REPO_ROOT, "lib"))


PID = "proj-x"
EVT_A = "evt-aaaaaaaa"
EVT_B = "evt-bbbbbbbb"
USER_RECEIVER = "user-bob"
USER_SENDER = "user-alice"


def _make_stub_client_capture(rows):
    sys.modules.pop("api_client", None)
    import api_client as ac

    client = ac.ApiClient("https://example.test", token="stub-tok")
    calls = []

    def fake_request(method, path, body=None):
        calls.append((method, path, body))
        return rows

    client._request = fake_request
    return client, calls


def test_list_dm_approval_history_hits_canonical_endpoint():
    client, calls = _make_stub_client_capture(rows=[])
    out = client.list_dm_approval_history(PID, limit=50)

    assert out == []
    assert calls == [
        ("GET", f"/api/projects/{PID}/dm/approval/history?limit=50", None),
    ]


def test_list_dm_approval_history_forwards_custom_limit():
    client, calls = _make_stub_client_capture(rows=[])
    client.list_dm_approval_history(PID, limit=200)

    assert calls == [
        ("GET", f"/api/projects/{PID}/dm/approval/history?limit=200", None),
    ]


def test_list_dm_approval_history_url_escapes_project_id():
    client, calls = _make_stub_client_capture(rows=[])
    client.list_dm_approval_history("proj/with spaces&", limit=10)

    assert len(calls) == 1
    method, path, _ = calls[0]
    assert method == "GET"
    assert "/api/projects/proj%2Fwith%20spaces%26/dm/approval/history?limit=10" == path


class _StubApiClient:
    def __init__(self, rows=None, raise_msg=None):
        self.calls: List[tuple] = []
        self._rows = rows or []
        self._raise_msg = raise_msg

    def list_dm_approval_history(self, project_id, *, limit=50):
        self.calls.append((project_id, limit))
        if self._raise_msg:
            raise RuntimeError(self._raise_msg)
        return self._rows


@pytest.fixture
def stub_commands(monkeypatch):
    sys.modules.pop("commands", None)
    import commands as cm

    monkeypatch.setattr(cm, "_resolve_bus_project_id", lambda config: PID)

    state = {"client": None}

    def fake_get_api_client():
        return state["client"], {"project_id": PID}

    monkeypatch.setattr(cm, "_get_api_client", fake_get_api_client)
    yield cm, state
    sys.modules.pop("commands", None)


def _set_log_env(monkeypatch, *, project_id="", limit="", json_mode="",
                 project_override=""):
    monkeypatch.setenv("BEACON_DM_LOG_PROJECT_ID", project_id)
    monkeypatch.setenv("BEACON_DM_LOG_LIMIT", limit)
    monkeypatch.setenv("BEACON_JSON", json_mode)
    monkeypatch.setenv("BEACON_BUS_PROJECT_ID", project_override)


def _approved_row(*, event_id=EVT_A, decision_by=USER_RECEIVER,
                  approval_status="approved",
                  decision_at="2026-06-17T10:00:00.000000Z"):
    return {
        "event_id": event_id,
        "approval_status": approval_status,
        "decision_by": decision_by,
        "decision_at": decision_at,
        "sender_user_id": USER_SENDER,
        "receiver_user_id": USER_RECEIVER,
        "created_at": "2026-06-17T09:00:00.000000Z",
    }


def test_cli_renders_six_column_table_for_rows(monkeypatch, stub_commands, capsys):
    cm, state = stub_commands
    rows = [
        _approved_row(event_id=EVT_A, approval_status="approved"),
        _approved_row(event_id=EVT_B, approval_status="denied",
                      decision_at="2026-06-17T11:00:00.000000Z"),
    ]
    state["client"] = _StubApiClient(rows=rows)
    _set_log_env(monkeypatch)

    cm.cmd_dm_log()

    out = capsys.readouterr().out
    assert "event_id" in out
    assert "sender" in out
    assert "receiver" in out
    assert "status" in out
    assert "decision_at" in out
    assert "decision_by" in out
    assert EVT_A in out
    assert EVT_B in out
    assert "approved" in out
    assert "denied" in out
    assert USER_SENDER in out
    assert USER_RECEIVER in out
    assert "2 row(s)" in out
    assert state["client"].calls == [(PID, 50)]


def test_cli_json_mode_emits_raw_rows(monkeypatch, stub_commands, capsys):
    cm, state = stub_commands
    rows = [_approved_row(), _approved_row(event_id=EVT_B,
                                            approval_status="denied")]
    state["client"] = _StubApiClient(rows=rows)
    _set_log_env(monkeypatch, json_mode="1")

    cm.cmd_dm_log()

    out = capsys.readouterr().out.strip()
    decoded = json.loads(out)
    assert decoded == rows


def test_cli_json_mode_emits_empty_array_when_no_rows(
    monkeypatch, stub_commands, capsys
):
    cm, state = stub_commands
    state["client"] = _StubApiClient(rows=[])
    _set_log_env(monkeypatch, json_mode="1")

    cm.cmd_dm_log()

    out = capsys.readouterr().out.strip()
    assert json.loads(out) == []


def test_cli_empty_history_prints_localized_empty_state(
    monkeypatch, stub_commands, capsys
):
    cm, state = stub_commands
    state["client"] = _StubApiClient(rows=[])
    _set_log_env(monkeypatch)

    cm.cmd_dm_log()

    out = capsys.readouterr().out
    assert "承認履歴はまだありません" in out
    assert "event_id" not in out


def test_cli_surfaces_403_as_clean_error(monkeypatch, stub_commands, capsys):
    cm, state = stub_commands
    state["client"] = _StubApiClient(
        raise_msg="API error 403: not a member of project",
    )
    _set_log_env(monkeypatch)

    with pytest.raises(SystemExit) as exc:
        cm.cmd_dm_log()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "membership-gated" in err or "not a member" in err
    assert "Traceback" not in err


def test_cli_surfaces_404_as_clean_error(monkeypatch, stub_commands, capsys):
    cm, state = stub_commands
    state["client"] = _StubApiClient(
        raise_msg="API error 404: project not found",
    )
    _set_log_env(monkeypatch)

    with pytest.raises(SystemExit) as exc:
        cm.cmd_dm_log()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "not found" in err
    assert "Traceback" not in err


def test_cli_forwards_custom_limit_to_api_client(
    monkeypatch, stub_commands, capsys
):
    cm, state = stub_commands
    state["client"] = _StubApiClient(rows=[])
    _set_log_env(monkeypatch, limit="150")

    cm.cmd_dm_log()

    assert state["client"].calls == [(PID, 150)]


def test_cli_bad_limit_exits_with_usage(monkeypatch, stub_commands, capsys):
    cm, state = stub_commands
    state["client"] = _StubApiClient(rows=[])
    _set_log_env(monkeypatch, limit="not-an-int")

    with pytest.raises(SystemExit) as exc:
        cm.cmd_dm_log()
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "--limit must be an integer" in err
    assert state["client"].calls == []


def test_cli_zero_or_negative_limit_falls_back_to_default(
    monkeypatch, stub_commands, capsys
):
    cm, state = stub_commands
    state["client"] = _StubApiClient(rows=[])
    _set_log_env(monkeypatch, limit="0")

    cm.cmd_dm_log()

    assert state["client"].calls == [(PID, 50)]
