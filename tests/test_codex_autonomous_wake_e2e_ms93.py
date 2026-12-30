from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_ROOT = REPO_ROOT / "plugins" / "beacon"


def _load_receive_loop_module():
    path = REPO_ROOT / "lib" / "codex_receive_loop.py"
    spec = importlib.util.spec_from_file_location(
        "codex_receive_loop_e2e", path
    )
    m = importlib.util.module_from_spec(spec)
    if str(REPO_ROOT / "lib") not in sys.path:
        sys.path.insert(0, str(REPO_ROOT / "lib"))
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def _load_app_server_client_module():
    path = PLUGIN_ROOT / "scripts" / "beacon_codex_app_server_client.py"
    spec = importlib.util.spec_from_file_location(
        "beacon_codex_app_server_client_e2e", path
    )
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def _real_agent_text_fn():
    client = _load_app_server_client_module()
    return client.agent_message_text_from_notifications


class _FakeAppServer:
    def __init__(self, agent_text="hello back", raise_exc=None):
        self._agent_text = agent_text
        self._raise = raise_exc
        self.dispatched = []

    def dispatch_dm_and_wait(self, evt, *, on_dispatched=None):
        self.dispatched.append(evt)
        if self._raise is not None:
            raise self._raise
        if on_dispatched is not None:
            on_dispatched()
        return {
            "_notifications": [
                {
                    "method": "item/completed",
                    "params": {
                        "item": {"type": "agentMessage", "text": self._agent_text},
                    },
                },
            ]
        }


class _ReplyCapture:
    def __init__(self, returncode=0, stderr=""):
        self.calls = []
        self._rc = returncode
        self._stderr = stderr

    def __call__(self, argv, *, sender_session_id):
        self.calls.append({"argv": list(argv), "sender": sender_session_id})

        class _Proc:
            returncode = self._rc
            stderr = self._stderr

        return _Proc()


def _make_evt(event_id="evt-1", sender="sv-other-abc"):
    return {"event_id": event_id, "sender_session_id": sender}


def test_armed_dm_produces_autonomous_reply_end_to_end():
    crl = _load_receive_loop_module()
    acked = []
    app = _FakeAppServer(agent_text="got it, working on it")
    reply = _ReplyCapture(returncode=0)

    res = crl.dispatch_kept_event(
        _make_evt(event_id="evt-42", sender="sv-peer-9"),
        app_server_client=app,
        agent_text_fn=_real_agent_text_fn(),
        ack_fn=lambda eid: acked.append(eid),
        armed=True,
        sender_session_id="sv-codex-self",
        beacon_bin="/abs/beacon",
        run_reply=reply,
    )

    assert app.dispatched == [_make_evt(event_id="evt-42", sender="sv-peer-9")]
    assert acked == ["evt-42"]
    assert res["replied"] is True
    assert res["reason"] == "replied"

    assert len(reply.calls) == 1
    argv = reply.calls[0]["argv"]
    assert argv[:3] == ["/abs/beacon", "bus", "send"]
    assert "--channel" in argv and "dm" in argv
    assert argv[argv.index("--to") + 1] == "sv-peer-9"
    assert argv[argv.index("--in-reply-to") + 1] == "evt-42"
    payload = json.loads(argv[argv.index("--payload") + 1])
    assert payload["text"] == "got it, working on it"
    assert reply.calls[0]["sender"] == "sv-codex-self"


def test_reply_reconstructs_text_from_streamed_deltas():
    crl = _load_receive_loop_module()

    class _DeltaApp:
        def dispatch_dm_and_wait(self, evt, *, on_dispatched=None):
            if on_dispatched is not None:
                on_dispatched()
            return {
                "_notifications": [
                    {"method": "item/agentMessage/delta", "params": {"delta": "par"}},
                    {"method": "item/agentMessage/delta", "params": {"delta": "tial"}},
                ]
            }

    reply = _ReplyCapture()
    res = crl.dispatch_kept_event(
        _make_evt(),
        app_server_client=_DeltaApp(),
        agent_text_fn=_real_agent_text_fn(),
        ack_fn=lambda eid: None,
        armed=True,
        sender_session_id="sv-self",
        run_reply=reply,
    )
    assert res["replied"] is True
    payload = json.loads(reply.calls[0]["argv"][reply.calls[0]["argv"].index("--payload") + 1])
    assert payload["text"] == "partial"


def test_unarmed_dm_dispatches_and_acks_but_never_replies():
    crl = _load_receive_loop_module()
    acked = []
    app = _FakeAppServer(agent_text="I would reply if armed")
    reply = _ReplyCapture()

    res = crl.dispatch_kept_event(
        _make_evt(),
        app_server_client=app,
        agent_text_fn=_real_agent_text_fn(),
        ack_fn=lambda eid: acked.append(eid),
        armed=False,
        sender_session_id="sv-self",
        run_reply=reply,
    )

    assert app.dispatched
    assert acked == ["evt-1"]
    assert res["replied"] is False
    assert res["reply_argv"] is None
    assert res["reason"] == "not-armed"
    assert reply.calls == []


def test_armed_but_empty_agent_text_skips_reply():
    crl = _load_receive_loop_module()
    reply = _ReplyCapture()
    res = crl.dispatch_kept_event(
        _make_evt(),
        app_server_client=_FakeAppServer(agent_text="   "),
        agent_text_fn=_real_agent_text_fn(),
        ack_fn=lambda eid: None,
        armed=True,
        sender_session_id="sv-self",
        run_reply=reply,
    )
    assert res["replied"] is False
    assert res["reply_argv"] is None
    assert res["reason"] == "reply-skipped-empty-or-unaddressable"
    assert reply.calls == []


def test_armed_reply_failure_is_reported_not_raised():
    crl = _load_receive_loop_module()
    logs = []
    reply = _ReplyCapture(returncode=1, stderr="budget exhausted")
    res = crl.dispatch_kept_event(
        _make_evt(),
        app_server_client=_FakeAppServer(agent_text="hi"),
        agent_text_fn=_real_agent_text_fn(),
        ack_fn=lambda eid: None,
        armed=True,
        sender_session_id="sv-self",
        run_reply=reply,
        log=lambda msg, err=False: logs.append((msg, err)),
    )
    assert res["replied"] is False
    assert res["reason"] == "reply-failed-rc-1"
    assert any(err and "reply failed" in msg for msg, err in logs)


def test_dispatch_transport_error_propagates_for_reconnect():
    crl = _load_receive_loop_module()
    app = _FakeAppServer(raise_exc=ConnectionError("websocket closed"))
    with pytest.raises(ConnectionError):
        crl.dispatch_kept_event(
            _make_evt(),
            app_server_client=app,
            agent_text_fn=_real_agent_text_fn(),
            ack_fn=lambda eid: None,
            armed=True,
            sender_session_id="sv-self",
            run_reply=_ReplyCapture(),
        )


def test_opened_acked_at_inject_before_turn_completes():
    crl = _load_receive_loop_module()
    order = []

    class _OrderedApp:
        def dispatch_dm_and_wait(self, evt, *, on_dispatched=None):
            if on_dispatched is not None:
                on_dispatched()
            order.append("turn-complete")
            return {
                "_notifications": [
                    {
                        "method": "item/completed",
                        "params": {"item": {"type": "agentMessage", "text": "hi"}},
                    },
                ]
            }

    crl.dispatch_kept_event(
        _make_evt(event_id="evt-order"),
        app_server_client=_OrderedApp(),
        agent_text_fn=_real_agent_text_fn(),
        ack_fn=lambda eid: order.append(f"opened:{eid}"),
        armed=False,
        sender_session_id="sv-self",
        run_reply=_ReplyCapture(),
    )

    assert order == ["opened:evt-order", "turn-complete"]


def test_failed_inject_does_not_stamp_opened():
    crl = _load_receive_loop_module()
    acked = []
    app = _FakeAppServer(raise_exc=ConnectionError("websocket closed"))
    with pytest.raises(ConnectionError):
        crl.dispatch_kept_event(
            _make_evt(event_id="evt-fail"),
            app_server_client=app,
            agent_text_fn=_real_agent_text_fn(),
            ack_fn=lambda eid: acked.append(eid),
            armed=True,
            sender_session_id="sv-self",
            run_reply=_ReplyCapture(),
        )
    assert acked == []
