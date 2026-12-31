from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "bin" / "beacon-session-heartbeat-hook.sh"


@pytest.fixture
def beacon_project_dir(tmp_path):
    beacon = tmp_path / ".beacon"
    beacon.mkdir()
    (beacon / "project.json").write_text(json.dumps({
        "name": "SessionHeartbeatHookTest",
        "summary": "",
        "milestones": [],
    }))
    return tmp_path


@pytest.fixture
def fake_beacon_bin(tmp_path, monkeypatch):
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir()
    sentinel = tmp_path / "beacon-calls.log"
    fake = bin_dir / "beacon"
    fake.write_text(
        "#!/bin/sh\n"
        f"echo \"$@\" >> '{sentinel}'\n"
        "exit 0\n"
    )
    fake.chmod(0o755)

    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ.get('PATH', '')}")
    return sentinel


def _run(cwd: Path, command: str, env: dict | None = None,
         tool_input: dict | None = None) -> subprocess.CompletedProcess:
    payload_inner = {"command": command, "cwd": str(cwd)}
    if tool_input:
        payload_inner.update(tool_input)
    payload = {"tool_input": payload_inner}
    return subprocess.run(
        ["bash", str(SCRIPT)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=str(cwd),
        timeout=10,
        env={**os.environ, **(env or {})},
    )


def _assert_no_beacon_call(sentinel: Path) -> None:
    time.sleep(0.2)
    assert not sentinel.exists() or not sentinel.read_text().strip(), (
        "post-e-1319 contract: hook is a no-op and MUST NOT spawn beacon. "
        "If this fires, the hook regressed to the e-1189 active-heartbeat shape."
    )


def test_plain_bash_command_does_not_fire_heartbeat(beacon_project_dir, fake_beacon_bin):
    result = _run(beacon_project_dir, "ls -la")
    assert result.returncode == 0
    _assert_no_beacon_call(fake_beacon_bin)


def test_git_command_does_not_fire_heartbeat(beacon_project_dir, fake_beacon_bin):
    result = _run(beacon_project_dir, "git status")
    assert result.returncode == 0
    _assert_no_beacon_call(fake_beacon_bin)


def test_beacon_command_does_not_fire_heartbeat(beacon_project_dir, fake_beacon_bin):
    result = _run(beacon_project_dir, "beacon status")
    assert result.returncode == 0
    _assert_no_beacon_call(fake_beacon_bin)


def test_beacon_session_id_does_not_fire_heartbeat(beacon_project_dir, fake_beacon_bin):
    result = _run(beacon_project_dir, "beacon session id")
    assert result.returncode == 0
    _assert_no_beacon_call(fake_beacon_bin)


def test_silent_exit_when_not_in_beacon_project(tmp_path, fake_beacon_bin):
    result = _run(tmp_path, "ls")
    assert result.returncode == 0
    assert result.stdout == ""
    _assert_no_beacon_call(fake_beacon_bin)


def test_silent_exit_on_malformed_stdin(beacon_project_dir):
    result = subprocess.run(
        ["bash", str(SCRIPT)],
        input="not valid json at all",
        capture_output=True,
        text=True,
        cwd=str(beacon_project_dir),
        timeout=10,
    )
    assert result.returncode == 0


def test_silent_exit_on_empty_stdin(beacon_project_dir):
    result = subprocess.run(
        ["bash", str(SCRIPT)],
        input="",
        capture_output=True,
        text=True,
        cwd=str(beacon_project_dir),
        timeout=10,
    )
    assert result.returncode == 0


def test_silent_exit_when_tool_input_missing(beacon_project_dir):
    result = subprocess.run(
        ["bash", str(SCRIPT)],
        input=json.dumps({"hook_event_name": "PostToolUse"}),
        capture_output=True,
        text=True,
        cwd=str(beacon_project_dir),
        timeout=10,
    )
    assert result.returncode == 0
