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


def _clear_ae_env(monkeypatch):
    for k in ("BEACON_BUS_AUTO_EXEC_CHANNEL", "BEACON_JSON"):
        monkeypatch.delenv(k, raising=False)


def test_list_when_empty_explains_secure_default(project_dir, monkeypatch,
                                                   capsys):
    _clear_ae_env(monkeypatch)
    cmd_bus.cmd_bus_auto_execute_list()
    out = capsys.readouterr().out
    assert "empty" in out
    assert "downgraded" in out


def test_add_persists_channel_to_project_json(project_dir, monkeypatch,
                                                capsys):
    _clear_ae_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_AUTO_EXEC_CHANNEL", "ops")
    cmd_bus.cmd_bus_auto_execute_add()
    data = json.loads(
        (project_dir / ".beacon" / "project.json").read_text())
    assert data["bus_auto_execute_channels"] == ["ops"]


def test_add_is_idempotent(project_dir, monkeypatch, capsys):
    _clear_ae_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_AUTO_EXEC_CHANNEL", "ops")
    cmd_bus.cmd_bus_auto_execute_add()
    cmd_bus.cmd_bus_auto_execute_add()
    data = json.loads(
        (project_dir / ".beacon" / "project.json").read_text())
    assert data["bus_auto_execute_channels"] == ["ops"]


def test_remove_drops_channel(project_dir, monkeypatch, capsys):
    _clear_ae_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_AUTO_EXEC_CHANNEL", "ops")
    cmd_bus.cmd_bus_auto_execute_add()
    cmd_bus.cmd_bus_auto_execute_remove()
    data = json.loads(
        (project_dir / ".beacon" / "project.json").read_text())
    assert data.get("bus_auto_execute_channels", []) == []


def test_remove_nonexistent_is_idempotent(project_dir, monkeypatch, capsys):
    _clear_ae_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_AUTO_EXEC_CHANNEL", "ops")
    cmd_bus.cmd_bus_auto_execute_remove()
    data = json.loads(
        (project_dir / ".beacon" / "project.json").read_text())
    assert data.get("bus_auto_execute_channels", []) == []


def test_add_rejects_empty_channel(project_dir, monkeypatch, capsys):
    _clear_ae_env(monkeypatch)
    with pytest.raises(SystemExit):
        cmd_bus.cmd_bus_auto_execute_add()


def test_list_json_mode(project_dir, monkeypatch, capsys):
    _clear_ae_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_AUTO_EXEC_CHANNEL", "ops")
    cmd_bus.cmd_bus_auto_execute_add()
    capsys.readouterr()
    monkeypatch.setenv("BEACON_JSON", "1")
    cmd_bus.cmd_bus_auto_execute_list()
    out = capsys.readouterr().out.strip()
    parsed = json.loads(out)
    assert parsed == {"channels": ["ops"]}


def test_corrupt_field_treated_as_empty(project_dir, monkeypatch, capsys):
    _clear_ae_env(monkeypatch)
    data = json.loads(
        (project_dir / ".beacon" / "project.json").read_text())
    data["bus_auto_execute_channels"] = "not-a-list"
    (project_dir / ".beacon" / "project.json").write_text(json.dumps(data))
    cmd_bus.cmd_bus_auto_execute_list()
    out = capsys.readouterr().out
    assert "empty" in out


def test_add_writes_through_to_local_project_json(project_dir, monkeypatch):
    _clear_ae_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_AUTO_EXEC_CHANNEL", "operation-trigger")
    cmd_bus.cmd_bus_auto_execute_add()
    local = json.loads(
        (project_dir / ".beacon" / "project.json").read_text())
    assert local.get("bus_auto_execute_channels") == ["operation-trigger"]


def test_remove_writes_through_to_local_project_json(project_dir, monkeypatch):
    _clear_ae_env(monkeypatch)
    monkeypatch.setenv("BEACON_BUS_AUTO_EXEC_CHANNEL", "operation-trigger")
    cmd_bus.cmd_bus_auto_execute_add()
    cmd_bus.cmd_bus_auto_execute_remove()
    local = json.loads(
        (project_dir / ".beacon" / "project.json").read_text())
    assert local.get("bus_auto_execute_channels") == []


def test_local_mirror_write_failure_does_not_raise(tmp_path):
    import local_writer

    unwritable = tmp_path / "not-a-dir" / "project.json"
    (tmp_path / "not-a-dir").write_text("I am a file, not a directory",
                                        encoding="utf-8")

    outcome = local_writer.write_mirror_if_changed(
        str(unwritable), {"bus_auto_execute_channels": ["operation-trigger"]})

    assert outcome == local_writer.MIRROR_FAILED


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
    (root / ".beacon" / "project.json").write_text(json.dumps(
        {"name": "test", "milestones": []}))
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


def _set_allowlist(root: Path, channels: list[str]) -> None:
    pj = root / ".beacon" / "project.json"
    data = json.loads(pj.read_text())
    data["bus_auto_execute_channels"] = channels
    pj.write_text(json.dumps(data))


def _make_event(eid: str, *, channel="ops", delivery="auto-execute",
                sender="other-sess", payload=None,
                created_at=None, envelope=None) -> dict:
    ev = {
        "event_id": eid,
        "channel": channel,
        "delivery": delivery,
        "sender_session_id": sender,
        "payload": payload or {},
        "created_at": created_at or "2026-06-07T01:30:00.000000Z",
    }
    if envelope is not None:
        ev["envelope"] = envelope
    return ev


_T1_SYSTEM_ENV = {"tier": "T1-system", "issuer": "beacon-system"}


def _run_hook(hook_module, fake_project, events, monkeypatch, capsys,
              hook_event_name="UserPromptSubmit"):
    def fake_list_unread(api_url, project_id, recipient_id, token, limit=50):
        return list(events)

    def fake_ack(api_url, project_id, recipient_id, last_seen_at, token):
        pass

    monkeypatch.setattr(hook_module, "_list_unread", fake_list_unread)
    monkeypatch.setattr(hook_module, "_ack_cursor", fake_ack)
    monkeypatch.setattr(hook_module, "_load_id_token", lambda: "fake-token")

    payload = json.dumps({
        "cwd": str(fake_project.root),
        "session_id": "sess-X",
        "hook_event_name": hook_event_name,
    })
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    hook_module.main()
    return capsys.readouterr()


def test_hook_downgrades_auto_execute_when_channel_not_in_allowlist(
        hook_module, fake_project, monkeypatch, capsys):
    _set_allowlist(fake_project.root, [])
    events = [_make_event("ev-1", channel="ops", delivery="auto-execute")]
    out = _run_hook(hook_module, fake_project, events, monkeypatch, capsys)
    assert out.out.strip()
    payload = json.loads(out.out)
    ctx = payload["hookSpecificOutput"]["additionalContext"]
    assert "ev-1" in ctx
    assert "auto-execute downgraded" in ctx
    assert "delivery=propose-to-ai" in ctx
    assert "降格" in ctx


def test_hook_passes_through_auto_execute_when_channel_in_allowlist(
        hook_module, fake_project, monkeypatch, capsys):
    _set_allowlist(fake_project.root, ["ops"])
    events = [_make_event("ev-1", channel="ops", delivery="auto-execute")]
    out = _run_hook(hook_module, fake_project, events, monkeypatch, capsys)
    payload = json.loads(out.out)
    ctx = payload["hookSpecificOutput"]["additionalContext"]
    assert "ev-1" in ctx
    assert "delivery=auto-execute" in ctx
    event_block = ctx.split("ev-1", 1)[1].split("--- 取り扱いガイド ---")[0]
    assert "auto-execute downgraded" not in event_block
    assert "安全側降格" not in ctx


def test_hook_records_downgrade_in_inbox_log(hook_module, fake_project,
                                                monkeypatch, capsys):
    _set_allowlist(fake_project.root, [])
    events = [_make_event("ev-audit", channel="ops",
                           delivery="auto-execute",
                           payload={"action": "rm -rf /"})]
    _run_hook(hook_module, fake_project, events, monkeypatch, capsys)
    log_path = fake_project.root / ".beacon" / "bus-inbox.log"
    assert log_path.exists()
    content = log_path.read_text()
    assert "ev-audit" in content
    assert "_downgraded_from" in content


def test_hook_downgrade_mixed_with_pass_through(hook_module, fake_project,
                                                  monkeypatch, capsys):
    _set_allowlist(fake_project.root, ["ops"])
    events = [
        _make_event("ev-armed", channel="ops", delivery="auto-execute"),
        _make_event("ev-unarmed", channel="random", delivery="auto-execute",
                     created_at="2026-06-07T01:31:00.000000Z"),
    ]
    out = _run_hook(hook_module, fake_project, events, monkeypatch, capsys)
    ctx = json.loads(out.out)["hookSpecificOutput"]["additionalContext"]
    assert "ev-armed" in ctx
    assert "ev-unarmed" in ctx
    armed_block = ctx.split("ev-armed", 1)[1].split("ev-unarmed")[0]
    unarmed_block = ctx.split("ev-unarmed", 1)[1]
    assert "delivery=auto-execute" in armed_block
    assert "downgraded" not in armed_block
    assert "delivery=propose-to-ai" in unarmed_block
    assert "downgraded" in unarmed_block


def test_hook_with_corrupt_allowlist_field_treats_as_empty(hook_module,
                                                              fake_project,
                                                              monkeypatch,
                                                              capsys):
    pj = fake_project.root / ".beacon" / "project.json"
    data = json.loads(pj.read_text())
    data["bus_auto_execute_channels"] = "not-a-list"
    pj.write_text(json.dumps(data))
    events = [_make_event("ev-1", channel="ops", delivery="auto-execute")]
    out = _run_hook(hook_module, fake_project, events, monkeypatch, capsys)
    ctx = json.loads(out.out)["hookSpecificOutput"]["additionalContext"]
    assert "auto-execute downgraded" in ctx
    assert "delivery=propose-to-ai" in ctx


def test_hook_propose_to_ai_events_untouched_by_allowlist(hook_module,
                                                            fake_project,
                                                            monkeypatch,
                                                            capsys):
    _set_allowlist(fake_project.root, [])
    events = [_make_event("ev-p", channel="ops", delivery="propose-to-ai")]
    out = _run_hook(hook_module, fake_project, events, monkeypatch, capsys)
    ctx = json.loads(out.out)["hookSpecificOutput"]["additionalContext"]
    assert "ev-p" in ctx
    event_block = ctx.split("ev-p", 1)[1].split("--- 取り扱いガイド ---")[0]
    assert "downgraded" not in event_block
    assert "安全側降格" not in ctx


def test_render_context_surfaces_downgraded_count(hook_module):
    ev = {"event_id": "x", "channel": "c", "delivery": "propose-to-ai",
           "sender_session_id": "s", "payload": {}, "created_at": "ts",
           "_downgraded_from": "auto-execute"}
    out = hook_module._render_context([ev], notify_only_count=0,
                                        monitor_suggested=False,
                                        budget=None,
                                        auto_execute_downgraded_count=2)
    assert "2 件" in out
    assert "降格" in out


def test_client_and_server_read_same_project_json_key(hook_module, tmp_path):
    allowlist = [
        "trek-progress-check", "trek-trigger",
        "trek-task-review", "trek-leader-digest",
    ]
    root = tmp_path / "proj"
    (root / ".beacon").mkdir(parents=True)
    (root / ".beacon" / "project.json").write_text(
        json.dumps({"name": "t", "milestones": [],
                    "bus_auto_execute_channels": allowlist}))

    server_view = hook_module._read_auto_execute_channels(root)

    data = json.loads(
        (root / ".beacon" / "project.json").read_text())
    client_view = cmd_bus._bus_auto_execute_channels(data)

    assert server_view == client_view, (
        f"client / server allowlist views diverged for the same project.json. "
        f"client={client_view!r} server={server_view!r}. "
        f"Both readers must agree or the auto-arm summary will lie about "
        f"what the downgrade gate actually sees."
    )
    assert server_view == allowlist


def test_client_and_server_agree_on_empty_default(hook_module, tmp_path):
    root = tmp_path / "proj"
    (root / ".beacon").mkdir(parents=True)
    (root / ".beacon" / "project.json").write_text(
        json.dumps({"name": "t", "milestones": []}))

    server_view = hook_module._read_auto_execute_channels(root)
    data = json.loads(
        (root / ".beacon" / "project.json").read_text())
    client_view = cmd_bus._bus_auto_execute_channels(data)

    assert server_view == [] == client_view


def test_client_and_server_agree_on_corrupt_field(hook_module, tmp_path):
    root = tmp_path / "proj"
    (root / ".beacon").mkdir(parents=True)
    (root / ".beacon" / "project.json").write_text(json.dumps(
        {"name": "t", "milestones": [],
         "bus_auto_execute_channels": "not-a-list"}))

    server_view = hook_module._read_auto_execute_channels(root)
    data = json.loads(
        (root / ".beacon" / "project.json").read_text())
    client_view = cmd_bus._bus_auto_execute_channels(data)

    assert server_view == [] == client_view


