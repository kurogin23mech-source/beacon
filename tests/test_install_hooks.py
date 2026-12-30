from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

_LIB = os.path.join(os.path.dirname(__file__), "..", "lib")
sys.path.insert(0, _LIB)


@pytest.fixture
def fake_hooks(tmp_path, monkeypatch):
    posttool = tmp_path / "beacon-post-commit-hook.sh"
    posttool.write_text("#!/bin/bash\nexit 0\n")
    postcompact = tmp_path / "beacon-postcompact.sh"
    postcompact.write_text("#!/bin/bash\nexit 0\n")
    settings = tmp_path / "settings.json"

    monkeypatch.delitem(sys.modules, "commands", raising=False)
    import commands
    monkeypatch.setattr(commands, "CLAUDE_POSTCOMPACT_HOOK_SCRIPT", str(postcompact))

    import shutil
    _real_which = shutil.which
    _entry_block = {
        "beacon-hook-post-commit",
        "beacon-hook-postcompact",
        "beacon-hook-save",
        "beacon-hook-context-monitor",
    }
    def _which_hiding_beacon_entrypoints(cmd, *args, **kwargs):
        if cmd in _entry_block:
            return None
        return _real_which(cmd, *args, **kwargs)
    monkeypatch.setattr(shutil, "which", _which_hiding_beacon_entrypoints)

    return {
        "posttool": str(posttool),
        "postcompact": str(postcompact),
        "settings": str(settings),
        "commands": commands,
    }


def _load_settings(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def test_install_registers_both_posttooluse_and_postcompact(fake_hooks):
    fake_hooks["commands"]._install_claude_hooks(
        fake_hooks["posttool"], fake_hooks["settings"]
    )
    s = _load_settings(fake_hooks["settings"])
    hooks = s.get("hooks", {})
    bash_cmds = [
        h.get("command")
        for entry in hooks.get("PostToolUse", [])
        if entry.get("matcher") == "Bash"
        for h in entry.get("hooks", [])
    ]
    assert fake_hooks["posttool"] in bash_cmds, hooks
    pc_cmds = [
        h.get("command")
        for entry in hooks.get("PostCompact", [])
        for h in entry.get("hooks", [])
    ]
    assert fake_hooks["postcompact"] in pc_cmds, hooks


def test_install_is_idempotent(fake_hooks):
    fake_hooks["commands"]._install_claude_hooks(
        fake_hooks["posttool"], fake_hooks["settings"]
    )
    fake_hooks["commands"]._install_claude_hooks(
        fake_hooks["posttool"], fake_hooks["settings"]
    )
    s = _load_settings(fake_hooks["settings"])
    bash_hooks = [
        h
        for entry in s["hooks"].get("PostToolUse", [])
        if entry.get("matcher") == "Bash"
        for h in entry.get("hooks", [])
    ]
    assert len(bash_hooks) == 1, bash_hooks
    pc_hooks = [
        h for entry in s["hooks"].get("PostCompact", [])
        for h in entry.get("hooks", [])
    ]
    assert len(pc_hooks) == 1, pc_hooks


def test_install_preserves_existing_user_hooks(fake_hooks):
    pre = {
        "hooks": {
            "PostToolUse": [
                {
                    "matcher": "Bash",
                    "hooks": [{"type": "command", "command": "/usr/local/bin/myhook.sh"}],
                }
            ],
            "PostCompact": [
                {"hooks": [{"type": "command", "command": "/usr/local/bin/my-pc.sh"}]}
            ],
        }
    }
    with open(fake_hooks["settings"], "w", encoding="utf-8") as f:
        json.dump(pre, f)
    fake_hooks["commands"]._install_claude_hooks(
        fake_hooks["posttool"], fake_hooks["settings"]
    )
    s = _load_settings(fake_hooks["settings"])
    bash_cmds = [
        h.get("command")
        for entry in s["hooks"].get("PostToolUse", [])
        if entry.get("matcher") == "Bash"
        for h in entry.get("hooks", [])
    ]
    assert "/usr/local/bin/myhook.sh" in bash_cmds
    assert fake_hooks["posttool"] in bash_cmds
    pc_cmds = [
        h.get("command")
        for entry in s["hooks"].get("PostCompact", [])
        for h in entry.get("hooks", [])
    ]
    assert "/usr/local/bin/my-pc.sh" in pc_cmds
    assert fake_hooks["postcompact"] in pc_cmds


def test_install_skips_postcompact_if_script_missing(fake_hooks, monkeypatch):
    monkeypatch.setattr(
        fake_hooks["commands"], "CLAUDE_POSTCOMPACT_HOOK_SCRIPT", "/nonexistent"
    )
    fake_hooks["commands"]._install_claude_hooks(
        fake_hooks["posttool"], fake_hooks["settings"]
    )
    s = _load_settings(fake_hooks["settings"])
    assert "PostToolUse" in s["hooks"]
    pc_cmds = [
        h.get("command")
        for entry in s["hooks"].get("PostCompact", [])
        for h in entry.get("hooks", [])
    ]
    assert "/nonexistent" not in pc_cmds


_HALT_IDENTITY = ("beacon-hook-halt-check", "beacon_cli.hooks.halt_check")


def _halt_entries(settings: dict) -> list:
    out = []
    for entry in settings.get("hooks", {}).get("PostToolUse", []):
        for h in entry.get("hooks", []):
            cmd = h.get("command", "")
            if any(s in cmd for s in _HALT_IDENTITY):
                out.append((entry.get("matcher"), h))
    return out


def test_install_registers_halt_check_hook(fake_hooks):
    fake_hooks["commands"]._install_claude_hooks(
        fake_hooks["posttool"], fake_hooks["settings"]
    )
    s = _load_settings(fake_hooks["settings"])
    halt = _halt_entries(s)
    assert halt, s.get("hooks")
    assert all(matcher == "*" for matcher, _ in halt), halt


def test_install_halt_check_is_idempotent(fake_hooks):
    fake_hooks["commands"]._install_claude_hooks(
        fake_hooks["posttool"], fake_hooks["settings"]
    )
    fake_hooks["commands"]._install_claude_hooks(
        fake_hooks["posttool"], fake_hooks["settings"]
    )
    s = _load_settings(fake_hooks["settings"])
    assert len(_halt_entries(s)) == 1, s.get("hooks")


def test_init_path_registers_halt_check_hook(fake_hooks, tmp_path, monkeypatch):
    commands = fake_hooks["commands"]
    home = tmp_path / "init_home"
    home.mkdir()
    monkeypatch.setattr(commands, "_user_home", lambda: str(home))

    commands._install_claude_hook()

    s = _load_settings(str(home / ".claude" / "settings.json"))
    halt = _halt_entries(s)
    assert halt, s.get("hooks")
    assert all(matcher == "*" for matcher, _ in halt), halt


def _fresh_commands():
    import importlib
    import commands as c
    return importlib.reload(c)


def test_skill_install_covers_full_manifest(tmp_path):
    commands = _fresh_commands()
    settings = str(tmp_path / "settings.json")
    commands._install_claude_hooks(
        commands._resolve_hook_command("beacon-post-commit-hook.sh"), settings)
    s = _load_settings(settings)
    missing = [spec["key"] for spec in commands.HOOK_MANIFEST
               if not commands._manifest_hook_present(s.get("hooks", {}), spec)]
    assert not missing, f"skill install left manifest hooks unwired: {missing}"


def test_init_covers_full_manifest(tmp_path, monkeypatch):
    commands = _fresh_commands()
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(commands, "_user_home", lambda: str(home))
    commands._install_claude_hook()
    s = _load_settings(str(home / ".claude" / "settings.json"))
    missing = [spec["key"] for spec in commands.HOOK_MANIFEST
               if not commands._manifest_hook_present(s.get("hooks", {}), spec)]
    assert not missing, f"init left manifest hooks unwired: {missing}"


def test_bus_inbox_hook_wired_on_both_events_and_idempotent(tmp_path):
    commands = _fresh_commands()
    settings = str(tmp_path / "settings.json")
    cmd = commands._resolve_hook_command("beacon-post-commit-hook.sh")
    commands._install_claude_hooks(cmd, settings)
    commands._install_claude_hooks(cmd, settings)
    s = _load_settings(settings)
    for event in ("SessionStart", "UserPromptSubmit"):
        inbox = [h for entry in s["hooks"].get(event, [])
                 for h in entry.get("hooks", [])
                 if "beacon-bus-inbox-hook" in h.get("command", "")]
        assert len(inbox) == 1, f"{event}: expected 1 bus-inbox hook, got {inbox}"
