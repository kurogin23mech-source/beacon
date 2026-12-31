import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands


def test_hook_unusable_on_windows_true_for_sh(monkeypatch):
    monkeypatch.setattr(commands.os, "name", "nt")
    assert commands._hook_unusable_on_windows("C:\\x\\beacon-post-commit-hook.sh")
    assert commands._hook_unusable_on_windows("foo.SH")


def test_hook_unusable_on_windows_false_for_exe_and_module(monkeypatch):
    monkeypatch.setattr(commands.os, "name", "nt")
    assert not commands._hook_unusable_on_windows("C:\\x\\beacon-hook-post-commit.exe")
    assert not commands._hook_unusable_on_windows("python -m beacon_cli.hooks.post_commit")


def test_hook_sh_allowed_off_windows(monkeypatch):
    monkeypatch.setattr(commands.os, "name", "posix")
    assert not commands._hook_unusable_on_windows("/x/beacon-post-commit-hook.sh")


def test_resolve_hook_command_skips_sh_on_windows(monkeypatch, tmp_path):
    monkeypatch.setattr(commands.os, "name", "nt")
    monkeypatch.setattr(commands.shutil, "which", lambda name: None)
    sh = tmp_path / "beacon-post-commit-hook.sh"
    sh.write_text("#!/bin/bash\nexit 0\n")
    monkeypatch.setattr(commands, "CLAUDE_HOOK_SCRIPT", str(sh))
    monkeypatch.setattr(commands, "_find_hook", lambda b: str(sh))

    cmd = commands._resolve_hook_command("beacon-post-commit-hook.sh")
    assert not cmd.lower().endswith(".sh"), cmd
    assert "beacon_cli.hooks.post_commit" in cmd


def test_resolve_hook_command_allows_sh_off_windows(monkeypatch, tmp_path):
    monkeypatch.setattr(commands.os, "name", "posix")
    monkeypatch.setattr(commands.shutil, "which", lambda name: None)
    sh = tmp_path / "beacon-post-commit-hook.sh"
    sh.write_text("#!/bin/bash\nexit 0\n")
    monkeypatch.setattr(commands, "CLAUDE_HOOK_SCRIPT", str(sh))
    monkeypatch.setattr(commands, "_find_hook", lambda b: str(sh))

    cmd = commands._resolve_hook_command("beacon-post-commit-hook.sh")
    assert cmd == str(sh)


def test_resolve_hook_command_prefers_entrypoint(monkeypatch):
    monkeypatch.setattr(commands.os, "name", "posix")
    monkeypatch.setattr(commands.shutil, "which", lambda name: "/bin/" + name)
    cmd = commands._resolve_hook_command("beacon-post-commit-hook.sh")
    assert cmd == "beacon-hook-post-commit"


def test_bash_safe_forward_slashes_on_windows(monkeypatch):
    monkeypatch.setattr(commands.os, "name", "nt")
    assert commands._bash_safe("C:\\Users\\me\\.local\\bin\\beacon-hook-post-commit.EXE") == \
        "C:/Users/me/.local/bin/beacon-hook-post-commit.EXE"


def test_bash_safe_noop_on_posix(monkeypatch):
    monkeypatch.setattr(commands.os, "name", "posix")
    assert commands._bash_safe("/home/me/.local/bin/beacon-hook-post-commit") == \
        "/home/me/.local/bin/beacon-hook-post-commit"


def test_resolve_hook_command_entrypoint_bash_safe_on_windows(monkeypatch):
    monkeypatch.setattr(commands.os, "name", "nt")
    monkeypatch.setattr(commands.shutil, "which",
                        lambda name: "C:\\Users\\me\\.local\\bin\\" + name + ".EXE")
    cmd = commands._resolve_hook_command("beacon-post-commit-hook.sh")
    assert cmd == "beacon-hook-post-commit"
    assert "\\" not in cmd


def test_resolve_hook_fallback_bash_safe_on_windows(monkeypatch):
    monkeypatch.setattr(commands.os, "name", "nt")
    monkeypatch.setattr(commands.shutil, "which", lambda name: None)
    monkeypatch.setattr(commands, "CLAUDE_HOOK_SCRIPT", "")
    monkeypatch.setattr(commands, "_find_hook", lambda b: None)
    monkeypatch.setattr(commands.sys, "executable", "C:\\py\\python.exe")
    cmd = commands._resolve_hook_command("beacon-post-commit-hook.sh")
    assert cmd == "C:/py/python.exe -m beacon_cli.hooks.post_commit"
    assert "\\" not in cmd


def test_install_migrates_stale_backslash_both_hooks(monkeypatch, tmp_path):
    import json
    monkeypatch.setattr(commands.os, "name", "nt")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name in ("beacon-hook-post-commit", "beacon-hook-postcompact"):
        (bindir / (name + ".EXE")).write_text("x")
    monkeypatch.setattr(commands.shutil, "which",
                        lambda name: str(bindir / (name + ".EXE")))

    commit_cmd = commands._resolve_hook_command("beacon-post-commit-hook.sh")
    pc_cmd = commands._resolve_hook_command("beacon-postcompact.sh")
    stale_commit = commit_cmd.replace("/", "\\")
    stale_pc = pc_cmd.replace("/", "\\")
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(json.dumps({"hooks": {
        "PostToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": stale_commit, "timeout": 10}]}],
        "PostCompact": [{"hooks": [
            {"type": "command", "command": stale_pc, "timeout": 10}]}],
    }}), encoding="utf-8")

    commands._install_claude_hooks(commit_cmd, str(settings_path))

    s = json.loads(settings_path.read_text(encoding="utf-8"))
    ptu = [h["command"] for e in s["hooks"]["PostToolUse"] for h in e["hooks"]]
    pc = [h["command"] for e in s["hooks"]["PostCompact"] for h in e["hooks"]]
    commit_entries = [c for c in ptu if "post-commit" in c or "post_commit" in c]
    assert commit_entries == [commit_cmd] and "\\" not in commit_entries[0]
    assert all("\\" not in c for c in ptu), ptu
    assert pc == [pc_cmd] and "\\" not in pc[0]


def test_init_hook_install_writes_no_sh_on_windows(monkeypatch, tmp_path):
    import json

    monkeypatch.setattr(commands.os, "name", "nt")
    monkeypatch.setattr(commands.shutil, "which", lambda name: None)
    sh = tmp_path / "hook.sh"
    sh.write_text("#!/bin/bash\n")
    monkeypatch.setattr(commands, "CLAUDE_HOOK_SCRIPT", str(sh))
    monkeypatch.setattr(commands, "CLAUDE_SAVE_HOOK_SCRIPT", str(sh))
    monkeypatch.setattr(commands, "CLAUDE_POSTCOMPACT_HOOK_SCRIPT", str(sh))
    monkeypatch.setattr(commands, "_find_hook", lambda b: str(sh))
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(commands, "_user_home", lambda: str(home))

    commands._install_claude_hook()

    settings = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
    cmds = [
        h.get("command", "")
        for entry in settings["hooks"].get("PostToolUse", [])
        for h in entry.get("hooks", [])
    ]
    assert cmds, settings
    assert not any(c.lower().endswith(".sh") for c in cmds), cmds
