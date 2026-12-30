from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

_LIB = os.path.join(os.path.dirname(__file__), "..", "lib")
sys.path.insert(0, _LIB)


@pytest.fixture
def doctor_env(monkeypatch):
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    (root / ".beacon").mkdir()
    (root / ".beacon" / "project.json").write_text(
        json.dumps({"name": "t", "milestones": []}), encoding="utf-8")
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(root / ".beacon" / "project.json"))
    monkeypatch.setenv("BEACON_OPERATIONS_BACKEND", "local")

    home = root / "home"
    (home / ".claude").mkdir(parents=True)
    import commands
    monkeypatch.setattr(commands, "_user_home", lambda: str(home))

    original_cwd = os.getcwd()
    os.chdir(root)

    def _write_settings(data):
        (home / ".claude" / "settings.json").write_text(
            json.dumps(data), encoding="utf-8")

    try:
        yield _write_settings, home, commands
    finally:
        os.chdir(original_cwd)
        tmp.cleanup()


def _run_doctor(commands, capsys) -> str:
    try:
        commands.cmd_doctor()
    except SystemExit:
        pass
    return capsys.readouterr().out


def test_doctor_lists_missing_manifest_hooks(doctor_env, capsys):
    write_settings, home, commands = doctor_env
    write_settings({"hooks": {"PostToolUse": [
        {"matcher": "Bash", "hooks": [
            {"type": "command", "command": "beacon-hook-post-commit"}]}]}})

    out = _run_doctor(commands, capsys)
    assert "Beacon hooks missing" in out, out
    assert "post-commit" not in out.split("Beacon hooks missing")[1].split("\n")[0]
    for key in ("save", "halt-check", "bus-inbox"):
        assert key in out, f"{key} should be reported missing:\n{out}"


def test_doctor_silent_when_full_manifest_installed(doctor_env, capsys):
    write_settings, home, commands = doctor_env
    settings_path = str(home / ".claude" / "settings.json")
    commands._install_claude_hooks(
        commands._resolve_hook_command("beacon-post-commit-hook.sh"), settings_path)

    out = _run_doctor(commands, capsys)
    assert "Beacon hooks missing" not in out, out
