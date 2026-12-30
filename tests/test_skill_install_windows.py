from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest


_REPO_ROOT = Path(__file__).resolve().parent.parent
_LIB = _REPO_ROOT / "lib"
sys.path.insert(0, str(_LIB))


@pytest.fixture(scope="module")
def built_wheel(tmp_path_factory) -> Path:
    try:
        import build
    except ImportError:
        pytest.skip("python `build` package not available")

    outdir = tmp_path_factory.mktemp("wheel")
    proc = subprocess.run(
        [sys.executable, "-m", "build", "--wheel", "--outdir", str(outdir)],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=180,
    )
    if proc.returncode != 0:
        pytest.skip(f"wheel build failed: {proc.stderr[-1500:]}")

    wheels = list(outdir.glob("beacon_ai-*.whl"))
    assert wheels, "no wheel produced"
    return wheels[0]


def test_wheel_bundles_skills_directory(built_wheel):
    with zipfile.ZipFile(built_wheel) as z:
        names = z.namelist()
    bundled = [
        n for n in names
        if n.startswith("beacon_cli/_bundled_skills/") and n.endswith(".md")
    ]
    assert len(bundled) >= 20, (
        f"expected 20+ bundled skill files, got {len(bundled)}: "
        f"{sorted(bundled)[:5]}..."
    )

    bundled_set = set(bundled)
    assert "beacon_cli/_bundled_skills/beacon-log.md" in bundled_set
    assert "beacon_cli/_bundled_skills/beacon-session-start.md" in bundled_set


def test_wheel_bundles_companion_files(built_wheel):
    with zipfile.ZipFile(built_wheel) as z:
        names = z.namelist()
    companions = [
        n for n in names
        if n.startswith("beacon_cli/_bundled_skills/_") and n.endswith(".md")
    ]
    assert len(companions) >= 1, (
        f"expected companion files, got {companions}"
    )


def test_wheel_exposes_cross_platform_hook_entry_points(built_wheel):
    with zipfile.ZipFile(built_wheel) as z:
        info_dirs = [n for n in z.namelist() if n.endswith(".dist-info/entry_points.txt")]
        assert info_dirs, "no entry_points.txt in wheel"
        text = z.read(info_dirs[0]).decode("utf-8")

    assert "beacon-hook-post-commit = beacon_cli.hooks.post_commit:main" in text
    assert "beacon-hook-postcompact = beacon_cli.hooks.postcompact:main" in text
    assert "beacon-hook-save = beacon_cli.hooks.save_hook:main" in text


def test_resolve_skills_src_prefers_source_layout():
    import commands

    src = commands._resolve_skills_src()
    assert src, "source layout should always resolve"
    assert Path(src).resolve() == (_REPO_ROOT / "skills").resolve()


def test_resolve_skills_src_falls_back_to_bundled(tmp_path, monkeypatch):
    import commands

    pkg = tmp_path / "beacon_cli"
    bundled_lib = pkg / "_bundled_lib"
    bundled_lib.mkdir(parents=True)
    (bundled_lib / "commands.py").write_text("# fake")
    bundled_skills = pkg / "_bundled_skills"
    bundled_skills.mkdir()
    (bundled_skills / "beacon-log.md").write_text("# log")

    fake_commands_py = bundled_lib / "commands.py"

    monkeypatch.setattr(commands, "__file__", str(fake_commands_py))
    src = commands._resolve_skills_src()
    assert src, "wheel layout fallback must resolve"
    assert Path(src).resolve() == bundled_skills.resolve()


def test_resolve_skills_src_returns_empty_when_neither_exists(tmp_path, monkeypatch):
    import commands

    pkg = tmp_path / "beacon_cli" / "_bundled_lib"
    pkg.mkdir(parents=True)
    (pkg / "commands.py").write_text("# fake")
    fake_commands_py = pkg / "commands.py"
    monkeypatch.setattr(commands, "__file__", str(fake_commands_py))

    assert commands._resolve_skills_src() == ""


def test_resolve_hook_command_prefers_entry_point(monkeypatch, tmp_path):
    import commands

    fake_entry = tmp_path / "beacon-hook-post-commit"
    fake_entry.write_text("#!/usr/bin/env python\n")
    fake_entry.chmod(0o755)

    monkeypatch.setattr(
        commands.shutil, "which",
        lambda name: str(fake_entry) if name == "beacon-hook-post-commit" else None,
    )
    cmd = commands._resolve_hook_command("beacon-post-commit-hook.sh")
    assert cmd == "beacon-hook-post-commit"


def test_resolve_hook_command_falls_back_to_bash_when_no_entry_point(monkeypatch):
    import commands

    monkeypatch.setattr(commands.shutil, "which", lambda name: None)
    cmd = commands._resolve_hook_command("beacon-post-commit-hook.sh")
    if os.name == "nt":
        assert "beacon_cli.hooks.post_commit" in cmd
        assert not cmd.lower().endswith(".sh")
    else:
        assert cmd.endswith("beacon-post-commit-hook.sh")
        assert os.path.exists(cmd)


def _force_wheel_only(monkeypatch, commands_mod):
    monkeypatch.setattr(commands_mod.shutil, "which", lambda name: None)
    monkeypatch.setattr(commands_mod, "_find_hook", lambda name: "/nonexistent/" + name)
    monkeypatch.setattr(commands_mod, "CLAUDE_HOOK_SCRIPT", "/nonexistent/x.sh")
    monkeypatch.setattr(commands_mod, "CLAUDE_POSTCOMPACT_HOOK_SCRIPT", "/nonexistent/y.sh")
    monkeypatch.setattr(commands_mod, "CLAUDE_SAVE_HOOK_SCRIPT", "/nonexistent/z.sh")
    monkeypatch.setattr(
        commands_mod, "CLAUDE_CONTEXT_MONITOR_HOOK_SCRIPT", "/nonexistent/ctx.sh"
    )


def test_resolve_hook_command_python_module_fallback(monkeypatch):
    import commands
    _force_wheel_only(monkeypatch, commands)

    cmd = commands._resolve_hook_command("beacon-post-commit-hook.sh")
    assert "beacon_cli.hooks.post_commit" in cmd
    assert "-m" in cmd


def test_resolve_hook_command_handles_postcompact_and_save(monkeypatch):
    import commands
    _force_wheel_only(monkeypatch, commands)

    for base, mod in [
        ("beacon-postcompact.sh", "beacon_cli.hooks.postcompact"),
        ("beacon-save-hook.sh", "beacon_cli.hooks.save_hook"),
        ("context-usage-monitor.sh", "beacon_cli.hooks.context_monitor"),
    ]:
        cmd = commands._resolve_hook_command(base)
        assert mod in cmd

    assert commands._resolve_hook_command("not-a-real-hook.sh") == ""


def test_install_claude_hooks_writes_cross_platform_command(tmp_path, monkeypatch):
    import commands

    fake_post = tmp_path / "beacon-hook-post-commit"
    fake_post.write_text("#!/usr/bin/env python\n")
    fake_post.chmod(0o755)
    fake_pc = tmp_path / "beacon-hook-postcompact"
    fake_pc.write_text("#!/usr/bin/env python\n")
    fake_pc.chmod(0o755)

    which_map = {
        "beacon-hook-post-commit": str(fake_post),
        "beacon-hook-postcompact": str(fake_pc),
    }
    monkeypatch.setattr(
        commands.shutil, "which", lambda name: which_map.get(name)
    )

    settings_path = tmp_path / "settings.json"
    cmd = commands._resolve_hook_command("beacon-post-commit-hook.sh")
    commands._install_claude_hooks(cmd, str(settings_path))

    data = json.loads(settings_path.read_text())
    bash_cmds = [
        h.get("command")
        for entry in data["hooks"].get("PostToolUse", [])
        if entry.get("matcher") == "Bash"
        for h in entry.get("hooks", [])
    ]
    assert "beacon-hook-post-commit" in bash_cmds, data

    pc_cmds = [
        h.get("command")
        for entry in data["hooks"].get("PostCompact", [])
        for h in entry.get("hooks", [])
    ]
    assert "beacon-hook-postcompact" in pc_cmds, data


def test_install_claude_hooks_registers_stop_hook_cross_platform(tmp_path, monkeypatch):
    import commands

    fake_post = tmp_path / "beacon-hook-post-commit"
    fake_post.write_text("#!/usr/bin/env python\n")
    fake_post.chmod(0o755)
    fake_pc = tmp_path / "beacon-hook-postcompact"
    fake_pc.write_text("#!/usr/bin/env python\n")
    fake_pc.chmod(0o755)
    fake_ctx = tmp_path / "beacon-hook-context-monitor"
    fake_ctx.write_text("#!/usr/bin/env python\n")
    fake_ctx.chmod(0o755)

    which_map = {
        "beacon-hook-post-commit": str(fake_post),
        "beacon-hook-postcompact": str(fake_pc),
        "beacon-hook-context-monitor": str(fake_ctx),
    }
    monkeypatch.setattr(
        commands.shutil, "which", lambda name: which_map.get(name)
    )

    settings_path = tmp_path / "settings.json"
    cmd = commands._resolve_hook_command("beacon-post-commit-hook.sh")
    commands._install_claude_hooks(cmd, str(settings_path))

    data = json.loads(settings_path.read_text())
    stop_cmds = [
        h.get("command")
        for entry in data["hooks"].get("Stop", [])
        for h in entry.get("hooks", [])
    ]
    assert "beacon-hook-context-monitor" in stop_cmds, data


def test_install_claude_hooks_dedups_stale_bash_path_on_upgrade(tmp_path, monkeypatch):
    import commands

    pre = {
        "hooks": {
            "PostToolUse": [
                {
                    "matcher": "Bash",
                    "hooks": [{
                        "type": "command",
                        "command": "/old/path/beacon-post-commit-hook.sh",
                    }],
                }
            ],
        }
    }
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(json.dumps(pre))

    fake_entry = tmp_path / "beacon-hook-post-commit"
    fake_entry.write_text("#!/usr/bin/env python\n")
    fake_entry.chmod(0o755)
    monkeypatch.setattr(
        commands.shutil, "which",
        lambda name: str(fake_entry) if name == "beacon-hook-post-commit" else None,
    )

    cmd = commands._resolve_hook_command("beacon-post-commit-hook.sh")
    commands._install_claude_hooks(cmd, str(settings_path))

    data = json.loads(settings_path.read_text())
    bash_cmds = [
        h.get("command")
        for entry in data["hooks"].get("PostToolUse", [])
        if entry.get("matcher") == "Bash"
        for h in entry.get("hooks", [])
    ]
    assert "/old/path/beacon-post-commit-hook.sh" not in bash_cmds
    assert "beacon-hook-post-commit" in bash_cmds


def test_install_claude_hooks_accepts_python_m_command(tmp_path, monkeypatch):
    import commands
    _force_wheel_only(monkeypatch, commands)

    cmd = commands._resolve_hook_command("beacon-post-commit-hook.sh")
    assert "beacon_cli.hooks.post_commit" in cmd

    settings_path = tmp_path / "settings.json"
    commands._install_claude_hooks(cmd, str(settings_path))
    data = json.loads(settings_path.read_text())
    bash_cmds = [
        h.get("command")
        for entry in data["hooks"].get("PostToolUse", [])
        if entry.get("matcher") == "Bash"
        for h in entry.get("hooks", [])
    ]
    assert any("beacon_cli.hooks.post_commit" in c for c in bash_cmds)


def test_cmd_skill_install_source_layout_unchanged(tmp_path, monkeypatch):
    import commands

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))

    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)

    old = fake_home / ".claude" / "skills" / "beacon-log"
    old.mkdir(parents=True)
    (old / "skill.md").write_text("old", encoding="utf-8")

    monkeypatch.setattr(commands, "_install_dev_precommit_hook", lambda root: None)

    monkeypatch.setattr(commands.shutil, "which", lambda name: None)

    commands.cmd_skill_install()

    claude_skills = fake_home / ".claude" / "skills"
    installed = sorted(p.name for p in claude_skills.iterdir() if p.is_dir())
    assert "beacon-log" in installed, installed
    assert "beacon-session-start" in installed, installed
    assert "SKILL.md" in os.listdir(claude_skills / "beacon-session-start")
    names = [n for n in os.listdir(old) if n.lower() == "skill.md"]
    assert len(names) == 1, names
    assert (old / "SKILL.md").read_text(encoding="utf-8") != "old"

    settings = json.loads((fake_home / ".claude" / "settings.json").read_text())
    bash_cmds = [
        h.get("command")
        for entry in settings["hooks"].get("PostToolUse", [])
        if entry.get("matcher") == "Bash"
        for h in entry.get("hooks", [])
    ]
    assert any(
        "beacon-post-commit-hook" in c or "beacon_cli.hooks.post_commit" in c
        for c in bash_cmds
    ), bash_cmds


def test_dispatch_skill_install_routes_to_commands_py(monkeypatch):
    sys.path.insert(0, str(_REPO_ROOT))
    import beacon_cli.dispatch as dispatch

    captured = {}

    def fake_call(cmd, env=None):
        captured["cmd"] = cmd
        captured["env"] = env
        return 0

    monkeypatch.setattr(dispatch.subprocess, "call", fake_call)
    rc = dispatch.dispatch(_REPO_ROOT, ["skill", "install"])
    assert rc == 0
    assert captured["cmd"][1].endswith("commands.py"), captured["cmd"]
    assert captured["cmd"][-1] == "skill_install"
    assert "BEACON_FORCE" not in captured["env"]


def test_dispatch_skill_install_forwards_force_and_settings(monkeypatch):
    sys.path.insert(0, str(_REPO_ROOT))
    import beacon_cli.dispatch as dispatch

    captured = {}

    def fake_call(cmd, env=None):
        captured["env"] = env
        return 0

    monkeypatch.setattr(dispatch.subprocess, "call", fake_call)
    rc = dispatch.dispatch(
        _REPO_ROOT,
        ["skill", "install", "--force", "--settings-path", "/tmp/x.json"],
    )
    assert rc == 0
    assert captured["env"]["BEACON_FORCE"] == "1"
    assert captured["env"]["BEACON_SETTINGS_PATH"] == "/tmp/x.json"


def test_dispatch_skill_converter_forwards_all_flags(monkeypatch):
    sys.path.insert(0, str(_REPO_ROOT))
    import beacon_cli.dispatch as dispatch

    captured = {}

    def fake_call(cmd, env=None):
        captured["env"] = env
        return 0

    monkeypatch.setattr(dispatch.subprocess, "call", fake_call)
    rc = dispatch.dispatch(
        _REPO_ROOT,
        ["skill", "install", "--target", "both", "--name", "beacon-init",
         "--dry-run", "--prune", "--force", "--json"],
    )
    assert rc == 0
    assert captured["env"]["BEACON_SKILL_TARGET"] == "both"
    assert captured["env"]["BEACON_SKILL_NAME"] == "beacon-init"
    assert captured["env"]["BEACON_DRY_RUN"] == "1"
    assert captured["env"]["BEACON_PRUNE"] == "1"
    assert captured["env"]["BEACON_FORCE"] == "1"
    assert captured["env"]["BEACON_JSON"] == "1"


def test_dispatch_skill_install_respects_settings_path_env(tmp_path, monkeypatch):
    import commands

    custom_settings = tmp_path / "custom-settings.json"
    monkeypatch.setenv("BEACON_SETTINGS_PATH", str(custom_settings))
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))

    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)

    monkeypatch.setattr(commands, "_install_dev_precommit_hook", lambda root: None)
    monkeypatch.setattr(commands.shutil, "which", lambda name: None)

    commands.cmd_skill_install()

    assert custom_settings.exists(), "BEACON_SETTINGS_PATH must redirect output"
    default = fake_home / ".claude" / "settings.json"
    assert not default.exists(), (
        "When BEACON_SETTINGS_PATH is set, the default ~/.claude/settings.json "
        "must be left untouched."
    )
