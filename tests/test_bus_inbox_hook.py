from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
HOOK_PATH = REPO_ROOT / "bin" / "beacon-bus-inbox-hook.py"


@pytest.fixture(scope="module")
def hook_module():
    spec = importlib.util.spec_from_file_location("bus_inbox_hook", HOOK_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["bus_inbox_hook"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def fake_project(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    (root / ".beacon").mkdir(parents=True)
    (root / ".beacon" / "project.json").write_text("{}")
    (root / ".beacon" / "session.json").write_text(
        json.dumps({"session_id": "sess-X"}))
    (root / ".beacon" / "cloud.json").write_text(
        json.dumps({"api_url": "https://api.test", "project_id": "proj-1"}))

    creds_dir = tmp_path / "config" / "beacon"
    creds_dir.mkdir(parents=True)
    (creds_dir / "credentials.json").write_text(
        json.dumps({"id_token": "fake-token"}))
    monkeypatch.setenv("HOME", str(tmp_path))

    return SimpleNamespace(root=root, tmp=tmp_path)


def _make_event(eid: str, *, channel="dm", delivery="propose-to-ai",
                sender="other-sess", payload=None, created_at=None) -> dict:
    return {
        "event_id": eid,
        "channel": channel,
        "delivery": delivery,
        "sender_session_id": sender,
        "payload": payload or {},
        "created_at": created_at or "2026-06-07T01:30:00.000000Z",
    }


def test_format_event_includes_id_channel_sender_payload(hook_module):
    ev = _make_event("ev-1", channel="dm", sender="alice",
                      payload={"text": "hi"})
    out = hook_module._format_event(ev)
    assert "ev-1" in out
    assert "channel=dm" in out
    assert "from=alice" in out
    assert "\"text\": \"hi\"" in out


def test_render_context_lists_all_inject_events(hook_module):
    events = [_make_event("ev-1"), _make_event("ev-2")]
    out = hook_module._render_context(events, notify_only_count=0,
                                       monitor_suggested=False)
    assert "ev-1" in out
    assert "ev-2" in out
    assert "AI コンテキスト inject 対象: 2 件" in out


def test_pending_approval_banner_surfaces_and_leads(hook_module):
    events = [
        _make_event("ev-normal"),
        _make_event("ev-gated", sender="attacker-sess"),
    ]
    events[1]["pending_approval"] = True
    out = hook_module._render_context(events, notify_only_count=0,
                                       monitor_suggested=False)
    assert "[DM-PENDING-APPROVAL]" in out
    assert "ev-gated" in out
    assert "attacker-sess" in out
    assert "/beacon-dm-respond" in out
    assert out.index("[DM-PENDING-APPROVAL]") < out.index(
        "AI コンテキスト inject 対象")


def test_no_pending_banner_when_no_gated_events(hook_module):
    out = hook_module._render_context([_make_event("ev-1")],
                                       notify_only_count=0,
                                       monitor_suggested=False)
    assert "[DM-PENDING-APPROVAL]" not in out


def test_render_context_mentions_notify_only_count_when_nonzero(hook_module):
    events = [_make_event("ev-1")]
    out = hook_module._render_context(events, notify_only_count=3,
                                       monitor_suggested=False)
    assert "notify-user-only" in out
    assert "3 件" in out
    assert "log にだけ流した" in out


def test_render_context_monitor_suggestion_only_at_session_start(hook_module):
    out_with = hook_module._render_context(
        [_make_event("ev-1")], notify_only_count=0, monitor_suggested=True)
    out_without = hook_module._render_context(
        [_make_event("ev-1")], notify_only_count=0, monitor_suggested=False)
    assert "bus listen --auto-ack" in out_with
    assert "bus listen --auto-ack" not in out_without


def test_render_context_surfaces_budget_when_armed(hook_module):
    budget = {"total": 5, "used": 2, "granted_at": "2026-06-07T01:50:00Z"}
    out = hook_module._render_context(
        [_make_event("ev-1")], notify_only_count=0,
        monitor_suggested=False, budget=budget)
    assert "BUDGET" in out
    assert "2/5 used" in out
    assert "3" in out


def test_render_context_no_budget_line_when_not_armed(hook_module):
    out = hook_module._render_context(
        [_make_event("ev-1")], notify_only_count=0,
        monitor_suggested=False, budget=None)
    assert "BUDGET" not in out


def test_render_context_marks_budget_exhausted(hook_module):
    budget = {"total": 5, "used": 5}
    out = hook_module._render_context(
        [_make_event("ev-1")], notify_only_count=0,
        monitor_suggested=False, budget=budget)
    assert "exhausted" in out


def _run_main(hook_module, fake_project, events, hook_event_name,
              monkeypatch, capsys, *, force_no_creds=False):
    acks: list[tuple[str, str, str]] = []

    def fake_list_unread(api_url, project_id, recipient_id, token, limit=50):
        return list(events)

    def fake_ack(api_url, project_id, recipient_id, last_seen_at, token):
        acks.append((project_id, recipient_id, last_seen_at))

    monkeypatch.setattr(hook_module, "_list_unread", fake_list_unread)
    monkeypatch.setattr(hook_module, "_ack_cursor", fake_ack)
    if not force_no_creds:
        monkeypatch.setattr(hook_module, "_load_id_token", lambda: "fake-token")
    else:
        monkeypatch.setattr(hook_module, "_load_id_token", lambda: "")

    payload = json.dumps({
        "cwd": str(fake_project.root),
        "session_id": "sess-X",
        "hook_event_name": hook_event_name,
    })
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    hook_module.main()
    captured = capsys.readouterr()
    return captured.out, captured.err, acks


def test_main_injects_propose_to_ai_events(hook_module, fake_project,
                                            monkeypatch, capsys):
    events = [_make_event("ev-1", delivery="propose-to-ai")]
    out, _, acks = _run_main(hook_module, fake_project, events,
                              "UserPromptSubmit", monkeypatch, capsys)
    assert out.strip(), "must emit additionalContext for propose-to-ai events"
    payload = json.loads(out)
    assert payload["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert "ev-1" in payload["hookSpecificOutput"]["additionalContext"]
    assert acks and acks[0][2] == events[0]["created_at"]


def test_main_routes_notify_user_only_to_log_not_context(hook_module,
                                                          fake_project,
                                                          monkeypatch,
                                                          capsys):
    events = [_make_event("notify-1", delivery="notify-user-only",
                          payload={"text": "user notice"})]
    out, _, acks = _run_main(hook_module, fake_project, events,
                              "UserPromptSubmit", monkeypatch, capsys)
    assert out.strip(), "notify-only-alone must surface a pointer"
    ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
    assert "1 件" in ctx and "bus-inbox.log" in ctx
    assert "user notice" not in ctx
    assert "notify-1" not in ctx
    inbox_log = fake_project.root / ".beacon" / "bus-inbox.log"
    assert inbox_log.exists()
    content = inbox_log.read_text()
    assert "notify-1" in content
    assert acks and acks[0][2] == events[0]["created_at"]


def test_main_mixed_modes_split_correctly(hook_module, fake_project,
                                           monkeypatch, capsys):
    events = [
        _make_event("propose-1", delivery="propose-to-ai"),
        _make_event("notify-1", delivery="notify-user-only"),
        _make_event("auto-1", delivery="auto-execute"),
    ]
    out, _, _ = _run_main(hook_module, fake_project, events,
                           "UserPromptSubmit", monkeypatch, capsys)
    payload = json.loads(out)
    ctx = payload["hookSpecificOutput"]["additionalContext"]
    assert "propose-1" in ctx
    assert "auto-1" in ctx
    assert "notify-1" not in ctx
    assert "1 件" in ctx


def test_main_unknown_delivery_falls_back_to_propose(hook_module, fake_project,
                                                      monkeypatch, capsys):
    events = [_make_event("ev-?", delivery="future-mode-not-yet-shipped")]
    out, _, _ = _run_main(hook_module, fake_project, events,
                           "UserPromptSubmit", monkeypatch, capsys)
    assert out.strip()
    assert "ev-?" in out


def test_main_silent_when_no_events(hook_module, fake_project, monkeypatch,
                                     capsys):
    out, err, acks = _run_main(hook_module, fake_project, [],
                                "UserPromptSubmit", monkeypatch, capsys)
    assert out == ""
    assert acks == [], "no events ⇒ no cursor advance"


def test_main_session_start_event_includes_monitor_advice(hook_module,
                                                           fake_project,
                                                           monkeypatch,
                                                           capsys):
    events = [_make_event("ev-1", delivery="propose-to-ai")]
    out, _, _ = _run_main(hook_module, fake_project, events, "SessionStart",
                           monkeypatch, capsys)
    payload = json.loads(out)
    ctx = payload["hookSpecificOutput"]["additionalContext"]
    assert payload["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert "bus listen --auto-ack" in ctx


def test_main_user_prompt_submit_skips_monitor_advice(hook_module,
                                                       fake_project,
                                                       monkeypatch, capsys):
    events = [_make_event("ev-1", delivery="propose-to-ai")]
    out, _, _ = _run_main(hook_module, fake_project, events,
                           "UserPromptSubmit", monkeypatch, capsys)
    payload = json.loads(out)
    ctx = payload["hookSpecificOutput"]["additionalContext"]
    assert "bus listen --auto-ack" not in ctx


def test_main_silent_when_no_beacon_project(hook_module, tmp_path,
                                              monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin",
                        io.StringIO(json.dumps({"cwd": str(tmp_path)})))
    hook_module.main()
    captured = capsys.readouterr()
    assert captured.out == ""


def test_main_silent_when_credentials_missing(hook_module, fake_project,
                                                monkeypatch, capsys):
    out, _, acks = _run_main(hook_module, fake_project,
                              [_make_event("ev-1")], "UserPromptSubmit",
                              monkeypatch, capsys, force_no_creds=True)
    assert out == ""
    assert acks == []


def test_main_silent_when_unread_call_raises(hook_module, fake_project,
                                              monkeypatch, capsys):
    monkeypatch.setattr(hook_module, "_load_id_token", lambda: "fake-token")

    def boom(*a, **kw):
        raise TimeoutError("simulated cloud hiccup")
    monkeypatch.setattr(hook_module, "_list_unread", boom)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({
        "cwd": str(fake_project.root), "session_id": "sess-X",
        "hook_event_name": "UserPromptSubmit",
    })))
    hook_module.main()
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "simulated cloud hiccup" in captured.err


def test_refresh_session_heartbeat_is_a_no_op(
    hook_module, fake_project, monkeypatch
):
    popen_calls = []

    def tripwire(*a, **kw):
        popen_calls.append((a, kw))
        raise AssertionError(
            "_refresh_session_heartbeat spawned a subprocess — post-e-1319 "
            "it must be a no-op (bridge owns the heartbeat now)"
        )

    monkeypatch.setattr(__import__("subprocess"), "Popen", tripwire)

    result = hook_module._refresh_session_heartbeat(fake_project.root)
    assert result is None
    assert popen_calls == []


def test_main_does_not_refresh_heartbeat_on_user_prompt(
    hook_module, fake_project, monkeypatch, capsys
):
    refresh_calls: list[Path] = []
    monkeypatch.setattr(hook_module, "_refresh_session_heartbeat",
                        lambda root: refresh_calls.append(root))

    _run_main(hook_module, fake_project, [], "UserPromptSubmit",
              monkeypatch, capsys)

    assert refresh_calls == [], (
        "UserPromptSubmit must not refresh the CLI heartbeat post e-1319 — "
        "the bridge owns last_active / last_poll_at structurally"
    )


def test_main_does_not_refresh_heartbeat_on_session_start(
    hook_module, fake_project, monkeypatch, capsys
):
    refresh_calls: list[Path] = []
    monkeypatch.setattr(hook_module, "_refresh_session_heartbeat",
                        lambda root: refresh_calls.append(root))

    _run_main(hook_module, fake_project, [], "SessionStart",
              monkeypatch, capsys)

    assert refresh_calls == [], (
        "SessionStart must not refresh the CLI heartbeat post e-1319"
    )


def test_main_proceeds_to_cloud_call_without_heartbeat(
    hook_module, fake_project, monkeypatch, capsys
):
    fetch_calls: list = []
    monkeypatch.setattr(hook_module, "_refresh_session_heartbeat",
                        lambda root: None)

    def fake_fetch(*a, **kw):
        fetch_calls.append((a, kw))
        return []

    monkeypatch.setattr(hook_module, "_list_unread", fake_fetch)
    monkeypatch.setattr(hook_module, "_load_id_token", lambda: "fake-token")
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({
        "cwd": str(fake_project.root), "session_id": "sess-X",
        "hook_event_name": "UserPromptSubmit",
    })))
    hook_module.main()

    assert len(fetch_calls) == 1, (
        "inbox fetch path regressed — e-1319 only retired the heartbeat, "
        "the cloud unread call must still fire"
    )


def test_simulation_pre_and_post_e1319(
    hook_module, fake_project, monkeypatch, capsys
):
    counter = {"refresh": 0}
    monkeypatch.setattr(hook_module, "_refresh_session_heartbeat",
                        lambda root: counter.__setitem__(
                            "refresh", counter["refresh"] + 1))
    for _ in range(5):
        _run_main(hook_module, fake_project, [], "UserPromptSubmit",
                  monkeypatch, capsys)

    assert counter["refresh"] == 0, (
        f"post-e-1319: 5 prompts must drive 0 heartbeat refreshes "
        f"(got {counter['refresh']}). The CLI-side heartbeat is retired; "
        "the bridge poll loop is the truth source."
    )
