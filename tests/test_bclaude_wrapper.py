from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
BCLAUDE = REPO_ROOT / "bin" / "bclaude"


@pytest.fixture
def fake_env(tmp_path, monkeypatch):
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    argv_dump = tmp_path / "argv.json"

    fake_claude = bin_dir / "claude"
    fake_claude.write_text(textwrap.dedent(f"""
        #!/usr/bin/env bash
        # Dump argv as JSON for the test to inspect.
        python3 -c 'import json, sys; json.dump(sys.argv[1:], open("{argv_dump}", "w"))' "$@"
    """).strip(), encoding="utf-8")
    fake_claude.chmod(0o755)

    home_dir = tmp_path / "home"
    home_dir.mkdir()

    proj_dir = tmp_path / "project"
    (proj_dir / ".beacon").mkdir(parents=True)
    (proj_dir / ".beacon" / "project.json").write_text(
        '{"name": "test", "milestones": []}', encoding="utf-8"
    )

    return {
        "tmp_path": tmp_path,
        "bin_dir": bin_dir,
        "argv_dump": argv_dump,
        "home_dir": home_dir,
        "proj_dir": proj_dir,
    }


def _run(fake_env, extra_env=None, args=None):
    env = os.environ.copy()
    env["PATH"] = f"{fake_env['bin_dir']}:{env.get('PATH', '')}"
    env["HOME"] = str(fake_env["home_dir"])
    env["USERPROFILE"] = str(fake_env["home_dir"])
    env.pop("BEACON_NO_BUS", None)
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(
        ["bash", str(BCLAUDE)] + (args or []),
        cwd=str(fake_env["proj_dir"]),
        env=env,
        capture_output=True,
        text=True,
    )
    return proc.returncode, proc.stdout, proc.stderr


def _argv_from(fake_env):
    if not fake_env["argv_dump"].exists():
        return None
    return json.loads(fake_env["argv_dump"].read_text())


class TestDefaultPath:
    def test_no_args_adds_channel_flag(self, fake_env):
        code, out, err = _run(fake_env)
        assert code == 0
        argv = _argv_from(fake_env)
        assert argv is not None
        assert argv[:2] == ["--dangerously-load-development-channels",
                            "server:beacon-bus"]

    def test_user_args_are_forwarded_after_flag(self, fake_env):
        code, out, err = _run(fake_env, args=["--model", "opus-4-7"])
        assert code == 0
        argv = _argv_from(fake_env)
        assert argv == [
            "--dangerously-load-development-channels",
            "server:beacon-bus",
            "--model",
            "opus-4-7",
        ]

    def test_no_audit_msg_on_default_path(self, fake_env):
        code, out, err = _run(fake_env)
        assert "opt-out" not in err.lower()


class TestEnvOptOut:
    def test_env_var_skips_channel_flag(self, fake_env):
        code, out, err = _run(fake_env, extra_env={"BEACON_NO_BUS": "1"})
        assert code == 0
        argv = _argv_from(fake_env)
        assert argv == []

    def test_env_var_prints_audit_to_stderr(self, fake_env):
        code, out, err = _run(fake_env, extra_env={"BEACON_NO_BUS": "1"})
        assert "[bclaude]" in err
        assert "opt-out" in err.lower()
        assert "env BEACON_NO_BUS" in err

    def test_env_var_falsy_values_do_not_opt_out(self, fake_env):
        for falsy in ("0", "false", "no", "off", ""):
            code, out, err = _run(fake_env,
                                  extra_env={"BEACON_NO_BUS": falsy})
            argv = _argv_from(fake_env)
            assert argv is not None and argv[:1] == [
                "--dangerously-load-development-channels"
            ], f"BEACON_NO_BUS={falsy!r} should not opt out (got argv={argv})"

    def test_user_args_still_forwarded_when_opted_out(self, fake_env):
        code, out, err = _run(fake_env, extra_env={"BEACON_NO_BUS": "1"},
                              args=["--model", "opus-4-7", "extra"])
        assert code == 0
        argv = _argv_from(fake_env)
        assert argv == ["--model", "opus-4-7", "extra"]


class TestProjectOptOut:
    def test_project_flag_skips_channel_flag(self, fake_env):
        proj_file = fake_env["proj_dir"] / ".beacon" / "project.json"
        proj_file.write_text(
            '{"name": "test", "milestones": [], "bus": {"disabled": true}}',
            encoding="utf-8",
        )
        code, out, err = _run(fake_env)
        assert code == 0
        argv = _argv_from(fake_env)
        assert argv == []
        assert "project" in err.lower()


class TestGlobalOptOut:
    def test_global_flag_skips_channel_flag(self, fake_env):
        global_cfg = fake_env["home_dir"] / ".beacon" / "config.json"
        global_cfg.parent.mkdir(parents=True, exist_ok=True)
        global_cfg.write_text(
            '{"bus": {"disabled": true}}', encoding="utf-8"
        )
        code, out, err = _run(fake_env)
        assert code == 0
        argv = _argv_from(fake_env)
        assert argv == []
        assert "global" in err.lower()


class TestNoClaudeOnPath:
    def test_missing_claude_returns_127(self, fake_env, tmp_path):
        env = os.environ.copy()
        env["HOME"] = str(fake_env["home_dir"])
        env.pop("BEACON_NO_BUS", None)
        env["PATH"] = "/usr/bin:/bin"
        for p in env["PATH"].split(":"):
            if Path(p, "claude").exists():
                pytest.skip(
                    f"claude unexpectedly present at {p}/claude — "
                    "this test relies on its absence")
        proc = subprocess.run(
            ["bash", str(BCLAUDE)],
            cwd=str(fake_env["proj_dir"]),
            env=env,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 127
        assert "claude" in proc.stderr.lower()
        assert "not on PATH" in proc.stderr
