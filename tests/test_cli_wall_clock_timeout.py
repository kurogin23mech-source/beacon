import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
COMMANDS_PY = REPO_ROOT / "lib" / "commands.py"


def _run_cli_hang_script(timeout_env: str = "1", sleep_seconds: int = 5) -> tuple[int, str]:
    script = f"""
import os, sys, time
sys.path.insert(0, {str(REPO_ROOT / 'lib')!r})
os.environ['BEACON_CLI_MAX_SECONDS'] = {timeout_env!r}
import importlib.util
spec = importlib.util.spec_from_file_location('commands', {str(COMMANDS_PY)!r})
mod = importlib.util.module_from_spec(spec)
try:
    spec.loader.exec_module(mod)
except SystemExit:
    pass
mod._install_wall_clock_timeout('hang-test')
time.sleep({sleep_seconds})
print('reached-end')
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=max(sleep_seconds + 5, 10),
    )
    return proc.returncode, (proc.stderr or "")


@pytest.mark.skipif(not hasattr(__import__("signal"), "SIGALRM"), reason="POSIX only")
def test_timeout_fires_at_budget():
    start = time.time()
    exit_code, stderr = _run_cli_hang_script(timeout_env="1", sleep_seconds=5)
    elapsed = time.time() - start
    assert exit_code == 124, f"expected exit 124, got {exit_code} (stderr={stderr!r})"
    assert elapsed < 3, f"timeout should fire within ~1 s, took {elapsed:.1f} s"
    assert "wall-clock timeout" in stderr
    assert "hang-test" in stderr


@pytest.mark.skipif(not hasattr(__import__("signal"), "SIGALRM"), reason="POSIX only")
def test_env_zero_disables_timeout():
    exit_code, stderr = _run_cli_hang_script(timeout_env="0", sleep_seconds=2)
    assert exit_code == 0, f"expected exit 0, got {exit_code} (stderr={stderr!r})"
    assert "wall-clock timeout" not in stderr


@pytest.mark.skipif(not hasattr(__import__("signal"), "SIGALRM"), reason="POSIX only")
def test_malformed_env_falls_back_to_default():
    exit_code, stderr = _run_cli_hang_script(timeout_env="not-a-number", sleep_seconds=2)
    assert exit_code == 0
    assert "wall-clock timeout" not in stderr


def test_windows_shim_silent_skip():
    sys.path.insert(0, str(REPO_ROOT / "lib"))
    try:
        import commands as _commands
    finally:
        pass

    import signal as _signal

    saved = getattr(_signal, "SIGALRM", None)
    try:
        if hasattr(_signal, "SIGALRM"):
            del _signal.SIGALRM
        _commands._install_wall_clock_timeout("simulated-windows")
    finally:
        if saved is not None:
            _signal.SIGALRM = saved


@pytest.mark.skipif(not hasattr(__import__("signal"), "SIGALRM"), reason="POSIX only")
@pytest.mark.parametrize("env, cmd, expected", [
    ("", "auth_login", 360),
    ("bad", "auth_login", 360),
    ("5", "auth_login", 5),
    ("", "status", 60),
])
def test_budget_per_command(monkeypatch, env, cmd, expected):
    import signal
    sys.path.insert(0, str(REPO_ROOT / "lib"))
    import commands as _commands

    armed = []
    monkeypatch.setenv("BEACON_CLI_MAX_SECONDS", env)
    monkeypatch.setattr(signal, "signal", lambda *a: None)
    monkeypatch.setattr(signal, "alarm", armed.append)
    _commands._install_wall_clock_timeout(cmd)
    assert armed == [expected]


def test_login_budget_outlasts_the_approval_wait():
    sys.path.insert(0, str(REPO_ROOT / "lib"))
    import auth
    import commands as _commands

    budget = _commands._CLI_MAX_SECONDS_BY_COMMAND["auth_login"]
    assert budget >= auth.LOGIN_WAIT_SECONDS + 30
