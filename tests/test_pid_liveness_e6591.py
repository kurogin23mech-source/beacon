from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / "scripts" / "check-pid-liveness.py"

import pid_liveness


def test_live_process_reads_alive():
    assert pid_liveness.pid_alive(os.getpid()) is True


def test_reaped_child_reads_dead():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    assert pid_liveness.pid_alive(proc.pid) is False


@pytest.mark.parametrize("bad", [0, -1, True, False, None, "123", 1.0])
def test_non_pid_inputs_are_rejected(bad):
    assert pid_liveness.pid_alive(bad) is False


def test_permission_error_counts_as_alive(monkeypatch):
    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setattr(os, "kill", lambda *a: (_ for _ in ()).throw(PermissionError()))
    assert pid_liveness.pid_alive(4242) is True


def test_unknown_oserror_degrades_to_alive(monkeypatch):
    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setattr(os, "kill", lambda *a: (_ for _ in ()).throw(OSError("weird")))
    assert pid_liveness.pid_alive(4242) is True


def test_windows_path_never_calls_os_kill(monkeypatch):
    def _bomb(*_a, **_k):
        raise AssertionError(
            "Windows 経路が os.kill を呼びました — これは対象プロセスを "
            "TerminateProcess で終了させます (e-6591 の退行)"
        )

    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(os, "kill", _bomb)
    assert pid_liveness.pid_alive(4242) is True


def test_session_pid_alive_delegates_to_the_probe(monkeypatch):
    import session

    calls: list[int] = []
    monkeypatch.setattr(pid_liveness, "pid_alive", lambda pid: calls.append(pid) or True)
    assert session._pid_alive(4242) is True
    assert calls == [4242]


def _run_guard(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(GUARD), "--strict", "--root", str(root)],
        capture_output=True, text=True,
    )


def test_guard_is_green_on_the_real_tree():
    res = _run_guard(ROOT)
    assert res.returncode == 0, res.stdout + res.stderr


def test_guard_goes_red_on_a_new_bare_probe(tmp_path):
    (tmp_path / "newcode.py").write_text(textwrap.dedent("""
        import os
        def is_running(pid):
            try:
                os.kill(pid, 0)
                return True
            except ProcessLookupError:
                return False
    """), encoding="utf-8")
    res = _run_guard(tmp_path)
    assert res.returncode == 1
    assert "is_running" in res.stderr


def test_guard_goes_red_on_from_os_import_kill(tmp_path):
    (tmp_path / "sneaky.py").write_text(
        "from os import kill\ndef alive(pid):\n    kill(pid, 0)\n    return True\n",
        encoding="utf-8",
    )
    res = _run_guard(tmp_path)
    assert res.returncode == 1
    assert "alive" in res.stderr


def test_guard_ignores_real_signals(tmp_path):
    (tmp_path / "stopper.py").write_text(
        "import os, signal\n"
        "def stop(pid):\n"
        "    os.kill(pid, signal.SIGTERM)\n"
        "def hard(pid):\n"
        "    os.kill(pid, 9)\n"
        "def kill9(pid):\n"
        "    os.kill(pid, signal.SIGKILL)\n",
        encoding="utf-8",
    )
    assert _run_guard(tmp_path).returncode == 0


def test_guard_catches_named_constant_signal(tmp_path):
    (tmp_path / "named.py").write_text(
        "import os\n_PROBE = 0\ndef alive(pid):\n    os.kill(pid, _PROBE)\n",
        encoding="utf-8",
    )
    assert _run_guard(tmp_path).returncode == 1


def test_guard_catches_starred_args(tmp_path):
    (tmp_path / "starred.py").write_text(
        "import os\nARGS = (4242, 0)\ndef alive():\n    os.kill(*ARGS)\n",
        encoding="utf-8",
    )
    assert _run_guard(tmp_path).returncode == 1


def test_guard_catches_keyword_signal(tmp_path):
    (tmp_path / "kw.py").write_text(
        "import os\ndef alive(pid):\n    os.kill(pid, sig=0)\n",
        encoding="utf-8",
    )
    assert _run_guard(tmp_path).returncode == 1


def test_guard_catches_zero_valued_signal_name(tmp_path):
    (tmp_path / "sigdfl.py").write_text(
        "import os, signal\ndef probe(pid):\n    os.kill(pid, signal.SIG_DFL)\n",
        encoding="utf-8",
    )
    assert _run_guard(tmp_path).returncode == 1


def test_guard_ignores_uncallable_single_arg_form(tmp_path):
    (tmp_path / "onearg.py").write_text(
        "import os\ndef broken(pid):\n    os.kill(pid)\n", encoding="utf-8"
    )
    assert _run_guard(tmp_path).returncode == 0


def test_shared_resolver_prefers_source_then_wheel(tmp_path):
    sys.path.insert(0, str(ROOT / "scripts"))
    from _install_paths import resolve_lib_dir

    src_root = tmp_path / "src"
    (src_root / "lib").mkdir(parents=True)
    assert resolve_lib_dir(src_root) == src_root / "lib"

    whl_root = tmp_path / "beacon_cli"
    (whl_root / "_bundled_lib").mkdir(parents=True)
    assert resolve_lib_dir(whl_root) == whl_root / "_bundled_lib"

    empty = tmp_path / "empty"
    empty.mkdir()
    assert resolve_lib_dir(empty) == empty / "lib"


def test_daemon_resolver_delegates_to_the_shared_one(tmp_path):
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "crl_shared_resolver", ROOT / "scripts" / "codex-receive-loop.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    sys.path.insert(0, str(ROOT / "scripts"))
    from _install_paths import resolve_lib_dir

    for layout in ("lib", "_bundled_lib"):
        root = tmp_path / layout
        (root / layout).mkdir(parents=True)
        assert mod._resolve_lib_dir(root) == resolve_lib_dir(root)


def _write_context_monitor(tmp_path: Path, *, gated: bool) -> None:
    hooks = tmp_path / "beacon_cli" / "hooks"
    hooks.mkdir(parents=True)
    gate = '    if os.name != "posix":\n        return\n' if gated else ""
    (hooks / "context_monitor.py").write_text(
        "import os\n"
        "def _pid_alive(pid):\n"
        "    try:\n"
        "        os.kill(pid, 0)\n"
        "        return True\n"
        "    except ProcessLookupError:\n"
        "        return False\n"
        "\n"
        "def _prune_stale_state_files(state_dir, keep):\n"
        + gate +
        "    for f in state_dir:\n"
        "        if _pid_alive(f):\n"
        "            continue\n",
        encoding="utf-8",
    )


def test_guard_accepts_the_allowlisted_site_while_its_gate_stands(tmp_path):
    _write_context_monitor(tmp_path, gated=True)
    assert _run_guard(tmp_path).returncode == 0


def test_guard_goes_red_when_the_allowlisted_gate_is_removed(tmp_path):
    _write_context_monitor(tmp_path, gated=False)
    res = _run_guard(tmp_path)
    assert res.returncode == 1
    assert "_prune_stale_state_files" in res.stderr
