from __future__ import annotations

import io
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import commands
import commands_shared
import cmd_bus


class _StubApiClient:
    def __init__(self):
        self.events: list[dict] = []
        self.cursors: dict[str, str] = {}
        self.delay_calls = 0
        self._call_counter = 0

    def post_bus_event(self, project_id, channel, *, sender_session_id="",
                       payload=None, delivery="propose-to-ai",
                       envelope=None, requested_action=None,
                       context="", rationale="",
                       client_event_id="", is_retry=False):
        ev = {
            "event_id": f"e-{len(self.events) + 1}",
            "channel": channel,
            "sender_session_id": sender_session_id,
            "payload": payload or {},
            "delivery": delivery,
            "envelope": envelope,
            "requested_action": requested_action,
            "context": context,
            "rationale": rationale,
            "client_event_id": client_event_id,
            "is_retry": is_retry,
            "created_at": f"2026-06-07T00:00:0{len(self.events)}.000000Z",
        }
        self.events.append(ev)
        return ev

    def issue_bus_envelope(self, project_id, *, tier, actions_authorized=None,
                            scope=None, data_class="free",
                            conversation_id=None, in_reply_to=None,
                            chain_depth=0, ttl_seconds=3600):
        return {
            "tier": tier,
            "actions_authorized": list(actions_authorized or []),
            "scope": scope,
            "data_class": data_class,
            "conversation_id": conversation_id,
            "in_reply_to": in_reply_to,
            "chain_depth": chain_depth,
            "signature": "stub-sig",
        }

    def list_unread_bus_events(self, project_id, recipient_id, *,
                                channel="", limit=100):
        self._call_counter += 1
        if self._call_counter <= self.delay_calls:
            return []
        cursor = self.cursors.get(recipient_id, "")
        out = []
        for ev in self.events:
            if cursor and ev["created_at"] <= cursor:
                continue
            if channel and ev["channel"] != channel:
                continue
            out.append(ev)
        return out

    def advance_bus_cursor(self, project_id, recipient_id, last_seen_at):
        existing = self.cursors.get(recipient_id, "")
        if not existing or last_seen_at > existing:
            self.cursors[recipient_id] = last_seen_at
        return {"last_seen_at": self.cursors[recipient_id]}

    def get_bus_event(self, project_id, event_id):
        for ev in self.events:
            if ev["event_id"] == event_id:
                return ev
        raise Exception(f"GET .../bus/{event_id} -> 404: not found")

    def stamp_receipt(self, event_id, *, stage, by, ts):
        for ev in self.events:
            if ev["event_id"] == event_id:
                ev[f"{stage}_at"] = ts
                ev[f"{stage}_by"] = by
                return


@pytest.fixture
def stub(monkeypatch, capsys):
    stub = _StubApiClient()
    _client = lambda: (stub, {"project_id": "proj-1"})
    monkeypatch.setattr(cmd_bus, "_get_api_client", _client)
    monkeypatch.setattr(commands, "_get_api_client", _client)
    monkeypatch.setattr(commands_shared, "_get_api_client", _client)
    monkeypatch.setenv("BEACON_BUS_INTERVAL", "0.25")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT", "R1")
    return stub


def _clear_bus_env(monkeypatch):
    for key in ("BEACON_BUS_CHANNEL", "BEACON_BUS_PAYLOAD", "BEACON_BUS_SENDER",
                "BEACON_BUS_DELIVERY", "BEACON_BUS_ONCE", "BEACON_BUS_AUTO_ACK",
                "BEACON_BUS_TIMEOUT", "BEACON_BUS_LAST_SEEN_AT", "BEACON_JSON",
                "BEACON_BUS_RECIPIENT_SESSION", "BEACON_BUS_IN_REPLY_TO",
                "BEACON_BUS_CONTEXT", "BEACON_BUS_RATIONALE",
                "BEACON_BUS_EVENT_ID", "BEACON_BUS_ACK_EVENT_ID",
                "BEACON_BUS_CLIENT_EVENT_ID", "BEACON_BUS_IS_RETRY",
                "BEACON_BUS_ALLOW_DUPLICATE", "BEACON_BUS_DEDUP_WINDOW_SEC"):
        monkeypatch.delenv(key, raising=False)


def test_bus_send_requires_channel(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        cmd_bus.cmd_bus_send()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "channel" in err


def test_bus_send_minimum_args(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "session-dm")
    cmd_bus.cmd_bus_send()
    assert len(stub.events) == 1
    assert stub.events[0]["channel"] == "session-dm"
    assert stub.events[0]["delivery"] == "propose-to-ai"
    out = capsys.readouterr().out
    assert "Sent:" in out


def test_bus_send_payload_json_object_only(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "x")
    monkeypatch.setenv("BEACON_BUS_PAYLOAD", "[1, 2]")
    with pytest.raises(SystemExit):
        cmd_bus.cmd_bus_send()


def test_bus_send_payload_invalid_json_exits(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "x")
    monkeypatch.setenv("BEACON_BUS_PAYLOAD", "{not json")
    with pytest.raises(SystemExit):
        cmd_bus.cmd_bus_send()


def test_bus_send_delivery_forwarded(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "ops")
    monkeypatch.setenv("BEACON_BUS_DELIVERY", "notify-user-only")
    cmd_bus.cmd_bus_send()
    assert stub.events[-1]["delivery"] == "notify-user-only"


def test_bus_send_json_mode(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "x")
    monkeypatch.setenv("BEACON_JSON", "1")
    cmd_bus.cmd_bus_send()
    out = capsys.readouterr().out.strip()
    parsed = json.loads(out)
    assert parsed["channel"] == "x"
    assert parsed["notes"] == []


def test_bus_send_context_and_rationale_forwarded(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target")
    monkeypatch.setenv("BEACON_BUS_CONTEXT", "listener が 60s で死ぬ")
    monkeypatch.setenv("BEACON_BUS_RATIONALE", "相談が速い")
    cmd_bus.cmd_bus_send()
    assert stub.events[-1]["context"] == "listener が 60s で死ぬ"
    assert stub.events[-1]["rationale"] == "相談が速い"


def test_bus_send_dm_initiate_without_context_warns(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target")
    cmd_bus.cmd_bus_send()
    err = capsys.readouterr().err
    assert "--context" in err


def test_bus_send_dm_reply_without_context_does_not_warn(monkeypatch, capsys,
                                                         stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target")
    monkeypatch.setenv("BEACON_BUS_IN_REPLY_TO", "evt-parent")
    monkeypatch.setattr(cmd_bus, "_read_bus_budget",
                        lambda: {"armed": True, "total": 10, "used": 1})
    monkeypatch.setattr(cmd_bus, "_bus_budget_consume_one",
                        lambda: (True, {"armed": True, "total": 10, "used": 1}))
    cmd_bus.cmd_bus_send()
    err = capsys.readouterr().err
    assert "この相談で" not in err and "--context \"" not in err


def test_bus_send_json_stdout_pure_despite_advisory(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target")
    monkeypatch.setenv("BEACON_JSON", "1")
    cmd_bus.cmd_bus_send()
    captured = capsys.readouterr()
    parsed = json.loads(captured.out.strip())
    assert parsed["channel"] == "dm"
    assert any("--context" in n for n in parsed.get("notes", []))
    assert "--context" not in captured.err


def test_bus_send_dm_duplicate_within_window_is_idempotent_replay(
        monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target")
    monkeypatch.setenv("BEACON_BUS_PAYLOAD", '{"text":"hello"}')
    monkeypatch.setenv("BEACON_JSON", "1")
    cmd_bus.cmd_bus_send()
    first = json.loads(capsys.readouterr().out.strip())
    assert len(stub.events) == 1
    cmd_bus.cmd_bus_send()
    second = json.loads(capsys.readouterr().out.strip())
    assert len(stub.events) == 1
    assert second.get("local_idempotent_replay") is True
    assert second["event_id"] == first["event_id"]
    assert any("--allow-duplicate" in n for n in second.get("notes", []))


def test_bus_send_dm_allow_duplicate_bypasses_guard(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target")
    monkeypatch.setenv("BEACON_BUS_PAYLOAD", '{"text":"hello"}')
    cmd_bus.cmd_bus_send()
    capsys.readouterr()
    monkeypatch.setenv("BEACON_BUS_ALLOW_DUPLICATE", "1")
    cmd_bus.cmd_bus_send()
    assert len(stub.events) == 2


def test_bus_send_dm_different_payload_not_deduped(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target")
    monkeypatch.setenv("BEACON_BUS_PAYLOAD", '{"text":"one"}')
    cmd_bus.cmd_bus_send()
    monkeypatch.setenv("BEACON_BUS_PAYLOAD", '{"text":"two"}')
    cmd_bus.cmd_bus_send()
    assert len(stub.events) == 2


def test_bus_send_dm_window_zero_disables_guard(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target")
    monkeypatch.setenv("BEACON_BUS_PAYLOAD", '{"text":"hi"}')
    monkeypatch.setenv("BEACON_BUS_DEDUP_WINDOW_SEC", "0")
    cmd_bus.cmd_bus_send()
    cmd_bus.cmd_bus_send()
    assert len(stub.events) == 2


def test_bus_send_non_dm_channel_not_guarded(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "operation-trigger")
    monkeypatch.setenv("BEACON_BUS_PAYLOAD", '{"text":"test"}')
    cmd_bus.cmd_bus_send()
    cmd_bus.cmd_bus_send()
    assert len(stub.events) == 2


def test_bus_send_explicit_client_event_id_skips_local_guard(
        monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target")
    monkeypatch.setenv("BEACON_BUS_PAYLOAD", '{"text":"hi"}')
    monkeypatch.setenv("BEACON_BUS_CLIENT_EVENT_ID", "ce-fixed")
    cmd_bus.cmd_bus_send()
    cmd_bus.cmd_bus_send()
    assert len(stub.events) == 2


def test_bus_send_cross_user_preflight_advisory_non_blocking(
        monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target")
    monkeypatch.setenv("BEACON_BUS_PAYLOAD", '{"text":"hi"}')
    monkeypatch.setenv("BEACON_JSON", "1")
    monkeypatch.setattr(cmd_bus, "_resolve_recipient_live",
                        lambda *a, **k: ("target", None, "other@example.com"))
    monkeypatch.setattr(cmd_bus, "_resolve_creator_identity",
                        lambda: ("u1", "me@example.com", ""))
    cmd_bus.cmd_bus_send()
    out = json.loads(capsys.readouterr().out.strip())
    assert len(stub.events) == 1
    assert any("/beacon-dm-send" in n for n in out.get("notes", []))


def test_bus_send_same_user_no_cross_user_advisory(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target")
    monkeypatch.setenv("BEACON_BUS_PAYLOAD", '{"text":"hi"}')
    monkeypatch.setenv("BEACON_JSON", "1")
    monkeypatch.setattr(cmd_bus, "_resolve_recipient_live",
                        lambda *a, **k: ("target", None, "me@example.com"))
    monkeypatch.setattr(cmd_bus, "_resolve_creator_identity",
                        lambda: ("u1", "me@example.com", ""))
    cmd_bus.cmd_bus_send()
    out = json.loads(capsys.readouterr().out.strip())
    assert not any("/beacon-dm-send" in n for n in out.get("notes", []))


def test_dm_sent_rows_filters_sorts_and_flags_duplicates():
    import commands_shared as cs
    events = [
        {"event_id": "e1", "sender_session_id": "me",
         "created_at": "2026-01-01T00:00:01Z",
         "payload": {"recipient_session_id": "r1", "text": "hi"}},
        {"event_id": "e2", "sender_session_id": "other",
         "created_at": "2026-01-01T00:00:02Z",
         "payload": {"recipient_session_id": "r1", "text": "hi"}},
        {"event_id": "e3", "sender_session_id": "me",
         "created_at": "2026-01-01T00:00:03Z",
         "payload": {"recipient_session_id": "r1", "text": "hi"},
         "delivered_at": "2026-01-01T00:00:04Z"},
    ]
    rows = cs.dm_sent_rows(events, "me", limit=20)
    assert [r["event_id"] for r in rows] == ["e3", "e1"]
    assert all(r["duplicate"] for r in rows)
    assert rows[0]["delivered_at"] == "2026-01-01T00:00:04Z"


def test_dm_sent_rows_distinct_content_not_flagged():
    import commands_shared as cs
    events = [
        {"event_id": "e1", "sender_session_id": "me", "created_at": "t1",
         "payload": {"recipient_session_id": "r1", "text": "a"}},
        {"event_id": "e2", "sender_session_id": "me", "created_at": "t2",
         "payload": {"recipient_session_id": "r1", "text": "b"}},
    ]
    rows = cs.dm_sent_rows(events, "me", limit=20)
    assert not any(r["duplicate"] for r in rows)


def test_cmd_dm_sent_lists_only_my_sends(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_JSON", "1")
    monkeypatch.setattr(cmd_bus, "_resolve_session_id", lambda: "my-sid")
    events = [
        {"event_id": "a", "sender_session_id": "my-sid",
         "created_at": "2026-01-01T00:00:02Z",
         "payload": {"recipient_session_id": "r", "text": "one"}},
        {"event_id": "b", "sender_session_id": "someone-else",
         "created_at": "2026-01-01T00:00:03Z",
         "payload": {"recipient_session_id": "r", "text": "x"}},
    ]
    stub.list_bus_events = lambda *a, **k: events
    cmd_bus.cmd_dm_sent()
    out = json.loads(capsys.readouterr().out.strip())
    assert out["session_id"] == "my-sid"
    assert [r["event_id"] for r in out["sent"]] == ["a"]


def test_bus_find_recent_send_staleness_boundary():
    import commands_shared as cs
    entries = [{"fingerprint": "abc", "ts": 1000.0, "event": {"event_id": "e-1"}}]
    assert cs._bus_find_recent_send(entries, "abc", 90, 1050.0)["event"][
        "event_id"] == "e-1"
    assert cs._bus_find_recent_send(entries, "abc", 90, 1200.0) is None
    assert cs._bus_find_recent_send(entries, "abc", 0, 1000.0) is None
    assert cs._bus_find_recent_send(entries, "zzz", 90, 1000.0) is None


def test_bus_send_non_json_keeps_stderr_advisory(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target")
    cmd_bus.cmd_bus_send()
    captured = capsys.readouterr()
    assert "--context" in captured.err
    assert "notes" not in captured.out


def test_bus_send_to_stamps_recipient_session_id(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target-session")
    cmd_bus.cmd_bus_send()
    assert stub.events[-1]["payload"]["recipient_session_id"] == "target-session"


def test_bus_send_to_overrides_payload_recipient(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "flag-target")
    monkeypatch.setenv(
        "BEACON_BUS_PAYLOAD",
        json.dumps({"recipient_session_id": "payload-target", "text": "hi"}),
    )
    cmd_bus.cmd_bus_send()
    p = stub.events[-1]["payload"]
    assert p["recipient_session_id"] == "flag-target"
    assert p["text"] == "hi"


def test_bus_send_dm_without_to_warns(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    cmd_bus.cmd_bus_send()
    err = capsys.readouterr().err
    assert "dm" in err and "--to" in err
    assert len(stub.events) == 1


def test_bus_send_dm_with_payload_recipient_does_not_warn(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv(
        "BEACON_BUS_PAYLOAD",
        json.dumps({"recipient_session_id": "pre-stamped", "text": "hi"}),
    )
    cmd_bus.cmd_bus_send()
    err = capsys.readouterr().err
    assert "--to" not in err


def test_bus_send_stamps_source_project_by_default(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "session-x")
    cmd_bus.cmd_bus_send()
    assert len(stub.events) == 1
    payload = stub.events[0]["payload"]
    assert payload.get("source_project") == "proj-1"


def test_bus_send_source_project_pre_stamped_wins(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "x")
    monkeypatch.setenv(
        "BEACON_BUS_PAYLOAD",
        json.dumps({"source_project": "custom-proj", "text": "hi"}),
    )
    cmd_bus.cmd_bus_send()
    payload = stub.events[0]["payload"]
    assert payload.get("source_project") == "custom-proj"


def test_bus_send_non_dm_without_to_does_not_warn(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "notify")
    cmd_bus.cmd_bus_send()
    err = capsys.readouterr().err
    assert "--to" not in err
    assert "recipient_session_id" not in stub.events[-1]["payload"]


def test_bus_listen_once_streams_events_as_jsonl(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    stub.events.append({
        "event_id": "e-A", "channel": "c", "sender_session_id": "S",
        "payload": {"n": 1}, "delivery": "propose-to-ai",
        "created_at": "2026-06-07T00:00:01.000000Z",
    })
    stub.events.append({
        "event_id": "e-B", "channel": "c", "sender_session_id": "S",
        "payload": {"n": 2}, "delivery": "propose-to-ai",
        "created_at": "2026-06-07T00:00:02.000000Z",
    })
    monkeypatch.setenv("BEACON_BUS_ONCE", "1")
    cmd_bus.cmd_bus_listen()
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 2
    parsed = [json.loads(line) for line in out]
    assert [e["event_id"] for e in parsed] == ["e-A", "e-B"]


def test_bus_listen_once_auto_ack_advances_cursor(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    stub.events.append({
        "event_id": "e-A", "channel": "c", "sender_session_id": "",
        "payload": {}, "delivery": "propose-to-ai",
        "created_at": "2026-06-07T00:00:01.000000Z",
    })
    monkeypatch.setenv("BEACON_BUS_ONCE", "1")
    monkeypatch.setenv("BEACON_BUS_AUTO_ACK", "1")
    cmd_bus.cmd_bus_listen()
    assert stub.cursors.get("R1") == "2026-06-07T00:00:01.000000Z"


def test_bus_listen_once_no_events_keeps_polling_until_some_arrive(monkeypatch,
                                                                    capsys, stub):
    _clear_bus_env(monkeypatch)
    stub.delay_calls = 2
    stub.events.append({
        "event_id": "e-A", "channel": "c", "sender_session_id": "",
        "payload": {}, "delivery": "propose-to-ai",
        "created_at": "2026-06-07T00:00:01.000000Z",
    })
    monkeypatch.setenv("BEACON_BUS_ONCE", "1")
    cmd_bus.cmd_bus_listen()
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1
    assert json.loads(out[0])["event_id"] == "e-A"


def test_bus_receive_returns_when_events_available(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    stub.events.append({
        "event_id": "e-A", "channel": "c", "sender_session_id": "",
        "payload": {}, "delivery": "propose-to-ai",
        "created_at": "2026-06-07T00:00:01.000000Z",
    })
    cmd_bus.cmd_bus_receive()
    out = capsys.readouterr().out.strip().splitlines()
    assert json.loads(out[0])["event_id"] == "e-A"


def test_bus_receive_timeout_exits_2(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_TIMEOUT", "0.3")
    with pytest.raises(SystemExit) as exc:
        cmd_bus.cmd_bus_receive()
    assert exc.value.code == 2


def test_bus_receive_auto_ack_advances_cursor(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    stub.events.append({
        "event_id": "e-A", "channel": "c", "sender_session_id": "",
        "payload": {}, "delivery": "propose-to-ai",
        "created_at": "2026-06-07T00:00:01.000000Z",
    })
    monkeypatch.setenv("BEACON_BUS_AUTO_ACK", "1")
    cmd_bus.cmd_bus_receive()
    assert stub.cursors["R1"] == "2026-06-07T00:00:01.000000Z"


def test_bus_ack_requires_last_seen_at(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        cmd_bus.cmd_bus_ack()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "--last-seen-at" in err and "--event" in err


def test_bus_ack_advances_cursor(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_LAST_SEEN_AT", "2026-06-07T00:00:01.000000Z")
    cmd_bus.cmd_bus_ack()
    assert stub.cursors["R1"] == "2026-06-07T00:00:01.000000Z"
    out = capsys.readouterr().out
    assert "2026-06-07T00:00:01.000000Z" in out


def test_bus_ack_via_event_id_resolves_created_at(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    stub.events.append({
        "event_id": "ev-trigger-1",
        "channel": "operation-trigger",
        "delivery": "auto-execute",
        "created_at": "2026-06-10T11:00:00.000000Z",
        "payload": {"op_id": "op-2"},
    })
    monkeypatch.setenv("BEACON_BUS_ACK_EVENT_ID", "ev-trigger-1")
    cmd_bus.cmd_bus_ack()
    assert stub.cursors["R1"] == "2026-06-10T11:00:00.000000Z"
    out = capsys.readouterr().out
    assert "2026-06-10T11:00:00.000000Z" in out


def test_bus_ack_via_unknown_event_id_errors(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_ACK_EVENT_ID", "ev-does-not-exist")
    with pytest.raises(SystemExit) as exc:
        cmd_bus.cmd_bus_ack()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "ev-does-not-exist" in err and "not found" in err
    assert "R1" not in stub.cursors


def test_bus_ack_rejects_both_event_and_last_seen_at(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_LAST_SEEN_AT", "2026-06-07T00:00:01.000000Z")
    monkeypatch.setenv("BEACON_BUS_ACK_EVENT_ID", "ev-trigger-1")
    with pytest.raises(SystemExit) as exc:
        cmd_bus.cmd_bus_ack()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "not both" in err or "both" in err


class _StubDirectoryClient(_StubApiClient):
    def __init__(self):
        super().__init__()
        self.sessions: list[dict] = []
        self.user_sessions: list[dict] = []
        self.last_query: dict = {}
        self.last_user_query: dict = {}

    def list_sessions(self, project_id, *, user_id="", machine="",
                      agent="", live_only=False, since_minutes=5,
                      healthy_only=False):
        self.last_query = {
            "user_id": user_id, "machine": machine, "agent": agent,
            "live_only": live_only, "since_minutes": since_minutes,
            "healthy_only": healthy_only,
        }
        out = []
        for s in self.sessions:
            actor = s.get("actor") or {}
            if user_id and actor.get("email") != user_id:
                continue
            if machine and actor.get("machine") != machine:
                continue
            if agent and actor.get("agent") != agent:
                continue
            if healthy_only:
                ph = s.get("poll_health") or {}
                if ph.get("healthy") is not True:
                    continue
            out.append(s)
        return out

    def list_user_sessions(self, *, live_only=False, since_minutes=5,
                           healthy_only=False, machine="", agent=""):
        self.last_user_query = {
            "live_only": live_only, "since_minutes": since_minutes,
            "healthy_only": healthy_only, "machine": machine, "agent": agent,
        }
        out = []
        for s in self.user_sessions:
            actor = s.get("actor") or {}
            if machine and actor.get("machine") != machine:
                continue
            if agent and actor.get("agent") != agent:
                continue
            if healthy_only:
                ph = s.get("poll_health") or {}
                if ph.get("healthy") is not True:
                    continue
            out.append(s)
        return out


@pytest.fixture
def dir_stub(monkeypatch):
    stub = _StubDirectoryClient()
    monkeypatch.setattr(
        cmd_bus, "_get_api_client",
        lambda: (stub, {"project_id": "proj-1"}),
    )
    return stub


def _clear_dir_env(monkeypatch):
    for k in ("BEACON_DIR_USER", "BEACON_DIR_MACHINE", "BEACON_DIR_AGENT",
              "BEACON_DIR_LIVE", "BEACON_DIR_HEALTHY",
              "BEACON_DIR_SINCE_MIN", "BEACON_JSON", "BEACON_BUS_PROJECT_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEACON_DIR_CWD_ONLY", "1")


def test_bus_directory_no_filter_prints_all_sessions(monkeypatch, capsys, dir_stub):
    _clear_dir_env(monkeypatch)
    dir_stub.sessions = [
        {"session_id": "s-1",
         "actor": {"email": "a@x", "machine": "mac", "agent": "claude"},
         "last_active": "2026-06-07T00:00:01.000000Z"},
        {"session_id": "s-2",
         "actor": {"email": "b@x", "machine": "win", "agent": "claude"},
         "last_active": "2026-06-07T00:00:02.000000Z"},
    ]
    cmd_bus.cmd_bus_directory()
    out = capsys.readouterr().out
    assert "s-1" in out
    assert "s-2" in out
    assert "a@x" in out


def test_bus_directory_forwards_filters_to_api(monkeypatch, capsys, dir_stub):
    _clear_dir_env(monkeypatch)
    monkeypatch.setenv("BEACON_DIR_USER", "alice@x")
    monkeypatch.setenv("BEACON_DIR_MACHINE", "mac")
    monkeypatch.setenv("BEACON_DIR_AGENT", "claude")
    monkeypatch.setenv("BEACON_DIR_LIVE", "1")
    monkeypatch.setenv("BEACON_DIR_SINCE_MIN", "10")
    cmd_bus.cmd_bus_directory()
    assert dir_stub.last_query == {
        "user_id": "alice@x", "machine": "mac", "agent": "claude",
        "live_only": True, "since_minutes": 10,
        "healthy_only": False,
    }


def test_bus_directory_forwards_healthy_filter_to_api(monkeypatch, capsys, dir_stub):
    _clear_dir_env(monkeypatch)
    monkeypatch.setenv("BEACON_DIR_HEALTHY", "1")
    cmd_bus.cmd_bus_directory()
    assert dir_stub.last_query["healthy_only"] is True


def test_bus_directory_empty_result_message(monkeypatch, capsys, dir_stub):
    _clear_dir_env(monkeypatch)
    cmd_bus.cmd_bus_directory()
    out = capsys.readouterr().out
    assert "no matching sessions" in out.lower()


def test_bus_directory_json_mode(monkeypatch, capsys, dir_stub):
    _clear_dir_env(monkeypatch)
    dir_stub.sessions = [{
        "session_id": "s-1", "actor": {"email": "a@x"},
        "last_active": "2026-06-07T00:00:01.000000Z",
    }]
    monkeypatch.setenv("BEACON_JSON", "1")
    cmd_bus.cmd_bus_directory()
    out = capsys.readouterr().out.strip()
    parsed = json.loads(out)
    assert len(parsed) == 1
    assert parsed[0]["session_id"] == "s-1"


def test_bus_directory_healthy_filter_drops_stale_and_shutdown(
    monkeypatch, capsys, dir_stub,
):
    _clear_dir_env(monkeypatch)
    dir_stub.sessions = [
        {"session_id": "s-ok", "actor": {},
         "last_active": "2026-06-07T00:00:01.000000Z",
         "poll_health": {"healthy": True, "age_seconds": 1, "shutdown": False}},
        {"session_id": "s-stale", "actor": {},
         "last_active": "2026-06-07T00:00:01.000000Z",
         "poll_health": {"healthy": False, "age_seconds": 300, "shutdown": False}},
        {"session_id": "s-down", "actor": {},
         "last_active": "2026-06-07T00:00:01.000000Z",
         "poll_health": {"healthy": False, "age_seconds": 1, "shutdown": True}},
    ]
    monkeypatch.setenv("BEACON_DIR_HEALTHY", "1")
    monkeypatch.setenv("BEACON_JSON", "1")
    cmd_bus.cmd_bus_directory()
    out = capsys.readouterr().out.strip()
    parsed = json.loads(out)
    sids = [s["session_id"] for s in parsed]
    assert sids == ["s-ok"], parsed


def test_bus_directory_json_includes_poll_health_for_every_row(
    monkeypatch, capsys, dir_stub,
):
    _clear_dir_env(monkeypatch)
    dir_stub.sessions = [
        {"session_id": "s-1", "actor": {"email": "a@x"},
         "last_active": "2026-06-07T00:00:01.000000Z",
         "poll_health": {"healthy": True, "age_seconds": 2,
                         "shutdown": False, "last_poll_at": "2026-06-07T00:00:01Z",
                         "poll_interval_ms": 2000}},
    ]
    monkeypatch.setenv("BEACON_JSON", "1")
    cmd_bus.cmd_bus_directory()
    parsed = json.loads(capsys.readouterr().out.strip())
    assert parsed[0]["poll_health"]["healthy"] is True
    assert parsed[0]["poll_health"]["age_seconds"] == 2


def test_bus_directory_human_output_shows_health_tag(
    monkeypatch, capsys, dir_stub,
):
    _clear_dir_env(monkeypatch)
    dir_stub.sessions = [
        {"session_id": "s-ok", "actor": {"email": "a@x"},
         "last_active": "2026-06-07T00:00:01.000000Z",
         "poll_health": {"healthy": True, "age_seconds": 2,
                         "shutdown": False}},
        {"session_id": "s-stale", "actor": {"email": "b@x"},
         "last_active": "2026-06-07T00:00:01.000000Z",
         "poll_health": {"healthy": False, "age_seconds": 300,
                         "shutdown": False}},
        {"session_id": "s-down", "actor": {"email": "c@x"},
         "last_active": "2026-06-07T00:00:01.000000Z",
         "poll_health": {"healthy": False, "age_seconds": 1,
                         "shutdown": True}},
        {"session_id": "s-old", "actor": {"email": "d@x"},
         "last_active": "2026-06-07T00:00:01.000000Z"},
    ]
    cmd_bus.cmd_bus_directory()
    out = capsys.readouterr().out
    assert "s-ok" in out and "health=ok" in out
    assert "s-stale" in out and "health=stale" in out
    assert "s-down" in out and "health=shutdown" in out
    assert "s-old" in out and "health=unknown" in out


def test_bus_directory_default_uses_list_user_sessions(monkeypatch, capsys, dir_stub):
    for k in ("BEACON_DIR_USER", "BEACON_DIR_MACHINE", "BEACON_DIR_AGENT",
              "BEACON_DIR_LIVE", "BEACON_DIR_HEALTHY",
              "BEACON_DIR_SINCE_MIN", "BEACON_JSON",
              "BEACON_BUS_PROJECT_ID", "BEACON_DIR_CWD_ONLY"):
        monkeypatch.delenv(k, raising=False)
    dir_stub.user_sessions = [
        {"session_id": "cross-1",
         "actor": {"email": "u1@x", "machine": "mac", "agent": "claude"},
         "last_active": "2026-07-06T00:00:01.000000Z",
         "project_id": "proj-x", "project_name": "ProjectX"},
        {"session_id": "cross-2",
         "actor": {"email": "u2@x", "machine": "linux", "agent": "codex"},
         "last_active": "2026-07-06T00:00:02.000000Z",
         "project_id": "proj-y", "project_name": "ProjectY"},
    ]
    cmd_bus.cmd_bus_directory()
    out = capsys.readouterr().out
    assert dir_stub.last_query == {}
    assert dir_stub.last_user_query != {}
    assert "[ProjectX]" in out and "cross-1" in out
    assert "[ProjectY]" in out and "cross-2" in out


def test_bus_directory_cwd_only_uses_list_sessions(monkeypatch, capsys, dir_stub):
    _clear_dir_env(monkeypatch)
    dir_stub.sessions = [
        {"session_id": "cwd-1",
         "actor": {"email": "u1@x"},
         "last_active": "2026-07-06T00:00:01.000000Z"},
    ]
    dir_stub.user_sessions = [
        {"session_id": "should-not-appear",
         "project_id": "proj-x", "project_name": "ProjectX"},
    ]
    cmd_bus.cmd_bus_directory()
    out = capsys.readouterr().out
    assert dir_stub.last_query != {}
    assert dir_stub.last_user_query == {}
    assert "cwd-1" in out
    assert "should-not-appear" not in out
    assert "[ProjectX]" not in out


def test_bus_directory_explicit_project_uses_list_sessions(monkeypatch, capsys, dir_stub):
    for k in ("BEACON_DIR_USER", "BEACON_DIR_MACHINE", "BEACON_DIR_AGENT",
              "BEACON_DIR_LIVE", "BEACON_DIR_HEALTHY",
              "BEACON_DIR_SINCE_MIN", "BEACON_JSON", "BEACON_DIR_CWD_ONLY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEACON_BUS_PROJECT_ID", "explicit-proj")
    dir_stub.sessions = [
        {"session_id": "explicit-1", "actor": {"email": "u@x"},
         "last_active": "2026-07-06T00:00:01.000000Z"},
    ]
    cmd_bus.cmd_bus_directory()
    assert dir_stub.last_query != {}
    assert dir_stub.last_user_query == {}
    out = capsys.readouterr().out
    assert "explicit-1" in out


def test_bus_status_requires_event_id(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        cmd_bus.cmd_bus_status()
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "Usage:" in err and "bus status" in err


def test_bus_status_unknown_event_exits_with_error_line(
        monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_EVENT_ID", "ghost-evt")
    with pytest.raises(SystemExit) as exc:
        cmd_bus.cmd_bus_status()
    assert exc.value.code == 1
    captured = capsys.readouterr()
    err = captured.err
    assert "not found" in err
    assert "ghost-evt" in err
    assert "Traceback" not in err


def test_bus_status_renders_3_stages_with_missing_marked_not_yet(
        monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    stub.post_bus_event(
        "proj-1", "dm", sender_session_id="sender-X",
        payload={"recipient_session_id": "recv-Y", "text": "hi"},
    )
    eid = stub.events[-1]["event_id"]
    monkeypatch.setenv("BEACON_BUS_EVENT_ID", eid)
    cmd_bus.cmd_bus_status()
    out = capsys.readouterr().out
    assert f"event: {eid}" in out
    assert "channel: dm" in out
    assert "sender:" in out and "sender-X" in out
    assert "✓ sent" in out
    assert "✗ delivered" in out and "(not yet)" in out
    assert "✗ opened" in out


def test_bus_status_renders_full_3_stages_when_all_stamped(
        monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    stub.post_bus_event(
        "proj-1", "dm", sender_session_id="sender-X",
        payload={"recipient_session_id": "recv-Y", "text": "hi"},
    )
    eid = stub.events[-1]["event_id"]
    stub.stamp_receipt(
        eid, stage="delivered", by="bridge-A",
        ts="2026-06-09T05:00:01.000000Z",
    )
    stub.stamp_receipt(
        eid, stage="opened", by="bridge-A",
        ts="2026-06-09T05:00:01.234567Z",
    )
    monkeypatch.setenv("BEACON_BUS_EVENT_ID", eid)
    cmd_bus.cmd_bus_status()
    out = capsys.readouterr().out
    assert "✓ sent" in out
    assert "✓ delivered" in out and "by bridge-A" in out
    assert "✓ opened" in out
    delivered_idx = out.index("✓ delivered")
    opened_idx = out.index("✓ opened")
    assert delivered_idx < opened_idx
    assert "(not yet)" not in out


def test_bus_status_json_emits_raw_event_dict(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    stub.post_bus_event(
        "proj-1", "dm", sender_session_id="sender-X",
        payload={"recipient_session_id": "recv-Y"},
    )
    eid = stub.events[-1]["event_id"]
    stub.stamp_receipt(
        eid, stage="delivered", by="bridge-A",
        ts="2026-06-09T05:00:01.000000Z",
    )
    monkeypatch.setenv("BEACON_BUS_EVENT_ID", eid)
    monkeypatch.setenv("BEACON_JSON", "1")
    cmd_bus.cmd_bus_status()
    out = capsys.readouterr().out
    parsed = json.loads(out)
    assert parsed["event_id"] == eid
    assert parsed["channel"] == "dm"
    assert parsed["delivered_at"] == "2026-06-09T05:00:01.000000Z"
    assert parsed["delivered_by"] == "bridge-A"
    assert "opened_at" not in parsed


def test_bus_send_forwards_client_event_id_and_retry(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_SENDER", "sv-me")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target")
    monkeypatch.setenv("BEACON_BUS_CLIENT_EVENT_ID", "ce-fixed-key")
    monkeypatch.setenv("BEACON_BUS_IS_RETRY", "1")
    cmd_bus.cmd_bus_send()
    assert stub.events[-1]["client_event_id"] == "ce-fixed-key"
    assert stub.events[-1]["is_retry"] is True


def test_bus_send_first_send_is_not_a_retry(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_SENDER", "sv-me")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target")
    cmd_bus.cmd_bus_send()
    assert stub.events[-1]["is_retry"] is False
    assert stub.events[-1]["client_event_id"] == ""


def test_bus_send_retry_without_client_event_id_exits_2(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_SENDER", "sv-me")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target")
    monkeypatch.setenv("BEACON_BUS_IS_RETRY", "1")
    with pytest.raises(SystemExit) as exc:
        cmd_bus.cmd_bus_send()
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "--client-event-id" in err
    assert stub.events == []


def test_bus_send_note_nudge_goes_to_stderr_not_stdout(monkeypatch, capsys, stub):
    _clear_bus_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_SENDER", "sv-me")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "target")
    monkeypatch.setenv("BEACON_JSON", "1")
    cmd_bus.cmd_bus_send()
    captured = capsys.readouterr()
    parsed = json.loads(captured.out.strip())
    assert parsed["channel"] == "dm"
    assert captured.err.strip() == ""
    assert any("--context" in n for n in parsed.get("notes", []))
