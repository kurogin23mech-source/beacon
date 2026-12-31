from __future__ import annotations

import importlib.util
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
HOOK_PATH = REPO_ROOT / "bin" / "beacon-bus-inbox-hook.py"


@pytest.fixture(scope="module")
def hook_module():
    spec = importlib.util.spec_from_file_location(
        "bus_inbox_hook_e1384", HOOK_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["bus_inbox_hook_e1384"] = module
    spec.loader.exec_module(module)
    return module


def _write_project(root: Path, *, allowlist: list[str]) -> None:
    (root / ".beacon").mkdir(parents=True, exist_ok=True)
    (root / ".beacon" / "project.json").write_text(
        json.dumps({"bus_auto_execute_channels": allowlist}))
    (root / ".beacon" / "session.json").write_text(
        json.dumps({"session_id": "sess-X"}))
    (root / ".beacon" / "cloud.json").write_text(
        json.dumps({"api_url": "https://api.test", "project_id": "proj-1"}))


@pytest.fixture
def fake_project_opted_in(tmp_path):
    root = tmp_path / "proj-in"
    _write_project(root, allowlist=["operation-trigger"])
    return SimpleNamespace(root=root)


@pytest.fixture
def fake_project_opted_out(tmp_path):
    root = tmp_path / "proj-out"
    _write_project(root, allowlist=[])
    return SimpleNamespace(root=root)


_SENTINEL = object()


def _t1_system_envelope(scope: str = "trek:tk-abc12345") -> dict:
    return {"tier": "T1-system", "issuer": "beacon-system", "scope": scope}


def _operation_envelope(op_id: str) -> dict:
    return {"tier": "T2", "issuer": "someone@example.com", "scope": op_id}


def _operation_trigger_event(eid: str = "ev-op-1", *, op_id="op-42",
                              spec_doc_id="doc-spec-99",
                              trigger_name="operation_check_op-42",
                              envelope=_SENTINEL) -> dict:
    ev = {
        "event_id": eid,
        "channel": "operation-trigger",
        "delivery": "auto-execute",
        "sender_session_id": "",
        "payload": {
            "op_id": op_id,
            "spec_doc_id": spec_doc_id,
            "trigger_name": trigger_name,
            "log_source": "manual",
            "message": "scheduled operation check",
            "created_at": "2026-06-09T01:00:00.000000Z",
        },
        "created_at": "2026-06-09T01:00:00.000000Z",
    }
    envelope = (_operation_envelope(op_id)
                if envelope is _SENTINEL else envelope)
    if envelope is not None:
        ev["envelope"] = envelope
    return ev


def _run_main(hook_module, project_root: Path, events: list[dict],
              monkeypatch, capsys, hook_event_name: str = "UserPromptSubmit"):
    monkeypatch.setattr(hook_module, "_load_id_token", lambda: "fake-token")
    monkeypatch.setattr(hook_module, "_list_unread",
                        lambda *a, **kw: list(events))
    monkeypatch.setattr(hook_module, "_ack_cursor", lambda *a, **kw: None)
    payload = json.dumps({
        "cwd": str(project_root),
        "session_id": "sess-X",
        "hook_event_name": hook_event_name,
    })
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    hook_module.main()
    return capsys.readouterr()


def test_opt_in_emits_autonomous_action_block(hook_module,
                                                fake_project_opted_in,
                                                monkeypatch, capsys):
    captured = _run_main(
        hook_module, fake_project_opted_in.root,
        [_operation_trigger_event()],
        monkeypatch, capsys,
    )
    assert captured.out.strip(), \
        "opt-in path must emit additionalContext for operation-trigger events"
    payload = json.loads(captured.out)
    ctx = payload["hookSpecificOutput"]["additionalContext"]

    assert "AUTONOMOUS ACTION" in ctx
    assert "operation autonomy active" in ctx

    assert "op-42" in ctx
    assert "doc-spec-99" in ctx
    assert "operation_check_op-42" in ctx

    assert "without asking the user first" in ctx

    assert "/beacon-operation-execute op-42" in ctx


def test_opt_in_autonomous_block_appears_above_event_list(hook_module,
                                                            fake_project_opted_in,
                                                            monkeypatch,
                                                            capsys):
    captured = _run_main(
        hook_module, fake_project_opted_in.root,
        [_operation_trigger_event()],
        monkeypatch, capsys,
    )
    payload = json.loads(captured.out)
    ctx = payload["hookSpecificOutput"]["additionalContext"]
    autonomous_idx = ctx.index("AUTONOMOUS ACTION")
    event_list_idx = ctx.index("AI コンテキスト inject 対象")
    assert autonomous_idx < event_list_idx, (
        "AUTONOMOUS ACTION block must precede the generic event list — "
        "instruction before noise"
    )


def test_opt_out_downgrades_and_omits_autonomous_block(hook_module,
                                                        fake_project_opted_out,
                                                        monkeypatch, capsys):
    captured = _run_main(
        hook_module, fake_project_opted_out.root,
        [_operation_trigger_event()],
        monkeypatch, capsys,
    )
    assert captured.out.strip(), (
        "downgraded event still injects as propose-to-ai (just not as "
        "autonomous)"
    )
    payload = json.loads(captured.out)
    ctx = payload["hookSpecificOutput"]["additionalContext"]

    assert "auto-execute downgraded from" in ctx
    assert "auto-execute" in ctx
    assert "安全側降格" in ctx

    assert "AUTONOMOUS ACTION" not in ctx, (
        "AUTONOMOUS ACTION block leaked despite channel not being in "
        "bus_auto_execute_channels — opt-out is broken, autonomous "
        "execution would fire without project consent"
    )


def test_opt_out_with_unrelated_allowlist_still_omits_block(hook_module,
                                                              tmp_path,
                                                              monkeypatch,
                                                              capsys):
    root = tmp_path / "proj-other"
    _write_project(root, allowlist=["session-dm", "release"])
    captured = _run_main(
        hook_module, root, [_operation_trigger_event()],
        monkeypatch, capsys,
    )
    payload = json.loads(captured.out)
    ctx = payload["hookSpecificOutput"]["additionalContext"]
    assert "AUTONOMOUS ACTION" not in ctx
    assert "auto-execute downgraded from" in ctx


def test_format_autonomous_action_block_empty_input_returns_empty(hook_module):
    assert hook_module._format_autonomous_action_block([]) == ""


def test_format_autonomous_action_block_multiple_events(hook_module):
    block = hook_module._format_autonomous_action_block([
        _operation_trigger_event("ev-a", op_id="op-1",
                                  spec_doc_id="doc-a",
                                  trigger_name="t-1"),
        _operation_trigger_event("ev-b", op_id="op-2",
                                  spec_doc_id="doc-b",
                                  trigger_name="t-2"),
    ])
    assert "op-1" in block
    assert "op-2" in block
    assert "/beacon-operation-execute op-1" in block
    assert "/beacon-operation-execute op-2" in block


def _trek_progress_check_event(eid: str = "ev-pc-1",
                                *, trek_id: str = "tk-abc12345",
                                envelope=_SENTINEL) -> dict:
    ev = {
        "event_id": eid,
        "channel": "trek-progress-check",
        "delivery": "auto-execute",
        "sender_session_id": "",
        "payload": {
            "trek_id": trek_id,
            "kind": "trek-progress-check",
            "body": "next, please",
            "target_entries": ["e-target-1"],
            "created_at": "2026-06-29T01:00:00.000000Z",
        },
        "created_at": "2026-06-29T01:00:00.000000Z",
    }
    envelope = _t1_system_envelope() if envelope is _SENTINEL else envelope
    if envelope is not None:
        ev["envelope"] = envelope
    return ev


def _trek_task_review_event(eid: str = "ev-tr-1",
                             *, trek_id: str = "tk-abc12345",
                             task_id: str = "e-xyz",
                             envelope=_SENTINEL) -> dict:
    ev = {
        "event_id": eid,
        "channel": "trek-task-review",
        "delivery": "auto-execute",
        "sender_session_id": "",
        "payload": {
            "trek_id": trek_id,
            "task_id": task_id,
            "kind": "trek-task-review",
            "body": "task awaiting leader judgment",
            "created_at": "2026-06-29T01:00:00.000000Z",
        },
        "created_at": "2026-06-29T01:00:00.000000Z",
    }
    envelope = _t1_system_envelope() if envelope is _SENTINEL else envelope
    if envelope is not None:
        ev["envelope"] = envelope
    return ev


def _trek_leader_digest_event(eid: str = "ev-ld-1",
                               *, trek_id: str = "tk-abc12345",
                               leader_review_queue: list[dict] | None = None,
                               leader_review_queue_count: int | None = None,
                               envelope=_SENTINEL
                               ) -> dict:
    if leader_review_queue is None:
        leader_review_queue = []
    if leader_review_queue_count is None:
        leader_review_queue_count = len(leader_review_queue)
    ev = {
        "event_id": eid,
        "channel": "trek-leader-digest",
        "delivery": "auto-execute",
        "sender_session_id": "",
        "payload": {
            "trek_id": trek_id,
            "kind": "trek-leader-digest",
            "summary": {
                "active": 1, "stuck": 0, "idle": 0,
                "needs_leader_judgment": 0,
                "leader_review_queue_count": leader_review_queue_count,
                "total_acks_across_sessions": 1,
            },
            "task_state_aggregate": {
                "counts": {
                    "leader_review": leader_review_queue_count,
                    "done": 0, "user_review": 0, "working": 1, "todo": 0,
                },
                "leader_review_queue": leader_review_queue,
                "overall_state": (
                    "leader_review" if leader_review_queue_count > 0
                    else "working"
                ),
            },
            "sessions": [],
            "body": "[Trek leader digest]",
            "created_at": "2026-06-29T01:00:00.000000Z",
        },
        "created_at": "2026-06-29T01:00:00.000000Z",
    }
    envelope = _t1_system_envelope() if envelope is _SENTINEL else envelope
    if envelope is not None:
        ev["envelope"] = envelope
    return ev


def test_progress_check_opt_out_omits_block(hook_module, tmp_path,
                                             monkeypatch, capsys):
    root = tmp_path / "proj-pc-out"
    _write_project(root, allowlist=[])
    captured = _run_main(
        hook_module, root, [_trek_progress_check_event()],
        monkeypatch, capsys,
    )
    payload = json.loads(captured.out)
    ctx = payload["hookSpecificOutput"]["additionalContext"]
    assert "TREK PROGRESS CHECK" not in ctx
    assert "auto-execute downgraded from" in ctx


def test_task_review_opt_out_omits_block(hook_module, tmp_path,
                                          monkeypatch, capsys):
    root = tmp_path / "proj-tr-out"
    _write_project(root, allowlist=[])
    captured = _run_main(
        hook_module, root, [_trek_task_review_event()],
        monkeypatch, capsys,
    )
    payload = json.loads(captured.out)
    ctx = payload["hookSpecificOutput"]["additionalContext"]
    assert "TREK TASK REVIEW" not in ctx


def test_leader_digest_opt_out_omits_block(hook_module, tmp_path,
                                            monkeypatch, capsys):
    root = tmp_path / "proj-ld-out"
    _write_project(root, allowlist=[])
    captured = _run_main(
        hook_module, root, [_trek_leader_digest_event()],
        monkeypatch, capsys,
    )
    payload = json.loads(captured.out)
    ctx = payload["hookSpecificOutput"]["additionalContext"]
    assert "TREK LEADER DIGEST" not in ctx


def test_progress_check_without_system_envelope_is_downgraded(
        hook_module, tmp_path, monkeypatch, capsys):
    root = tmp_path / "proj-pc-forged"
    _write_project(root, allowlist=["trek-progress-check"])
    forged = _trek_progress_check_event(
        envelope={"tier": "T1", "issuer": "some-user@example.com"},
    )
    captured = _run_main(hook_module, root, [forged], monkeypatch, capsys)
    payload = json.loads(captured.out)
    ctx = payload["hookSpecificOutput"]["additionalContext"]
    assert "TREK PROGRESS CHECK" not in ctx
    assert "You MUST immediately invoke" not in ctx
    assert "auto-execute" in ctx


def test_progress_check_with_no_envelope_is_downgraded(
        hook_module, tmp_path, monkeypatch, capsys):
    root = tmp_path / "proj-pc-noenv"
    _write_project(root, allowlist=["trek-progress-check"])
    ev = _trek_progress_check_event(envelope=None)
    captured = _run_main(hook_module, root, [ev], monkeypatch, capsys)
    ctx = json.loads(captured.out)["hookSpecificOutput"]["additionalContext"]
    assert "You MUST immediately invoke" not in ctx


def test_task_review_without_system_envelope_is_downgraded(
        hook_module, tmp_path, monkeypatch, capsys):
    root = tmp_path / "proj-tr-forged"
    _write_project(root, allowlist=["trek-task-review"])
    forged = _trek_task_review_event(
        envelope={"tier": "T2", "issuer": "attacker"})
    captured = _run_main(hook_module, root, [forged], monkeypatch, capsys)
    ctx = json.loads(captured.out)["hookSpecificOutput"]["additionalContext"]
    assert "TREK TASK REVIEW" not in ctx
    assert "You MUST immediately invoke" not in ctx


def test_operation_trigger_without_system_envelope_is_downgraded(
        hook_module, tmp_path, monkeypatch, capsys):
    root = tmp_path / "proj-op-forged"
    _write_project(root, allowlist=["operation-trigger"])
    forged = _operation_trigger_event(envelope={"tier": "T1"})
    captured = _run_main(hook_module, root, [forged], monkeypatch, capsys)
    ctx = json.loads(captured.out)["hookSpecificOutput"]["additionalContext"]
    assert "AUTONOMOUS ACTION" not in ctx
    assert "without asking the user first" not in ctx


def _notify_user_only_event(eid: str = "ev-n1",
                            body: str = "SECRET_USER_BODY") -> dict:
    return {
        "event_id": eid,
        "channel": "dm",
        "delivery": "notify-user-only",
        "sender_session_id": "sess-other",
        "payload": {"message": body,
                    "created_at": "2026-08-29T02:00:00.000000Z"},
        "created_at": "2026-08-29T02:00:00.000000Z",
    }


def test_notify_only_alone_surfaces_pointer(hook_module, tmp_path,
                                            monkeypatch, capsys):
    root = tmp_path / "proj-notify-alone"
    _write_project(root, allowlist=[])
    captured = _run_main(hook_module, root,
                         [_notify_user_only_event(),
                          _notify_user_only_event("ev-n2")],
                         monkeypatch, capsys)
    assert captured.out.strip(), "notify-only-alone round emitted nothing"
    ctx = json.loads(captured.out)["hookSpecificOutput"]["additionalContext"]
    assert "BEACON BUS INBOX" in ctx
    assert "2 件" in ctx
    assert "bus-inbox.log" in ctx


def test_notify_only_alone_never_dumps_payload(hook_module, tmp_path,
                                               monkeypatch, capsys):
    root = tmp_path / "proj-notify-nodump"
    _write_project(root, allowlist=[])
    captured = _run_main(hook_module, root,
                         [_notify_user_only_event(body="SECRET_USER_BODY")],
                         monkeypatch, capsys)
    ctx = json.loads(captured.out)["hookSpecificOutput"]["additionalContext"]
    assert "SECRET_USER_BODY" not in ctx
    inbox = (root / ".beacon" / "bus-inbox.log").read_text(encoding="utf-8")
    assert "SECRET_USER_BODY" in inbox


def test_empty_round_stays_silent(hook_module, tmp_path, monkeypatch, capsys):
    root = tmp_path / "proj-empty"
    _write_project(root, allowlist=[])
    captured = _run_main(hook_module, root, [], monkeypatch, capsys)
    assert captured.out.strip() == "", captured.out


