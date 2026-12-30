from __future__ import annotations

import io
import os
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def test_version_constant_matches_commands_py():
    from beacon_cli._version import __version__ as py_version

    commands_py = ROOT / "lib" / "commands.py"
    src = commands_py.read_text(encoding="utf-8")
    import re

    m = re.search(r'__version__\s*=\s*"([^"]+)"', src)
    assert m, "lib/commands.py must define __version__"
    bash_version = m.group(1)

    assert py_version == bash_version, (
        f"beacon_cli._version.__version__ ({py_version!r}) and "
        f"lib/commands.py:__version__ ({bash_version!r}) drifted. "
        "Update both when bumping the version."
    )


def test_main_version_flag_prints_version(capsys):
    from beacon_cli.main import main

    exit_code = main(["--version"])
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "beacon " in out


def test_main_help_flag_runs():
    from beacon_cli.main import main

    exit_code = main(["--help"])
    assert exit_code == 0


def test_python_fallback_help_no_bash(capsys, monkeypatch):
    from beacon_cli import main as main_mod

    monkeypatch.setattr(main_mod, "_find_bash", lambda: None)
    monkeypatch.setattr(main_mod, "_find_bin_beacon", lambda root: None)

    exit_code = main_mod.main(["--help"])
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "beacon" in out.lower()


def test_find_repo_root_locates_source():
    from beacon_cli.main import _find_repo_root

    root = _find_repo_root()
    assert root is not None
    assert (root / "lib" / "commands.py").exists() or (
        root / "_bundled_lib" / "commands.py"
    ).exists()


def test_find_bash_returns_path_or_none():
    from beacon_cli.main import _find_bash

    bash = _find_bash()
    assert bash is None or isinstance(bash, str)


def test_env_var_override():
    from beacon_cli.main import _find_repo_root

    with mock.patch.dict(os.environ, {"BEACON_DIR": str(ROOT)}):
        root = _find_repo_root()
        assert root == ROOT


def test_env_var_bad_path_falls_back():
    from beacon_cli.main import _find_repo_root

    with mock.patch.dict(os.environ, {"BEACON_DIR": "/nonexistent/path/xyz"}):
        root = _find_repo_root()
        assert root is not None
        assert (root / "lib" / "commands.py").exists() or (
            root / "_bundled_lib" / "commands.py"
        ).exists()


def _route_probe(monkeypatch, *, os_name, bash, no_bash_env):
    from beacon_cli import main as main_mod

    monkeypatch.setattr(main_mod, "_find_bash", lambda: bash)
    monkeypatch.setattr(main_mod, "_find_bin_beacon", lambda root: Path("bin/beacon"))
    monkeypatch.setattr(main_mod, "_find_repo_root", lambda: ROOT)
    monkeypatch.setattr(main_mod.os, "name", os_name)
    if no_bash_env is None:
        monkeypatch.delenv("BEACON_NO_BASH", raising=False)
    else:
        monkeypatch.setenv("BEACON_NO_BASH", no_bash_env)

    called = {"bash": False, "python": False}
    monkeypatch.setattr(
        main_mod, "_bash_dispatch",
        lambda *a, **k: called.__setitem__("bash", True) or 0,
    )
    monkeypatch.setattr(
        main_mod, "_python_dispatch",
        lambda *a, **k: called.__setitem__("python", True) or 0,
    )

    rc = main_mod.main(["status"])
    assert rc == 0
    return called


def test_windows_never_delegates_to_bash(monkeypatch):
    called = _route_probe(
        monkeypatch, os_name="nt", bash="C:\\fake\\bash.exe", no_bash_env=None
    )
    assert called["python"] is True
    assert called["bash"] is False


def test_beacon_no_bash_forces_python_dispatch(monkeypatch):
    called = _route_probe(
        monkeypatch, os_name="posix", bash="/bin/bash", no_bash_env="1"
    )
    assert called["python"] is True
    assert called["bash"] is False


def test_posix_delegates_to_bash_when_available(monkeypatch):
    called = _route_probe(
        monkeypatch, os_name="posix", bash="/bin/bash", no_bash_env=None
    )
    assert called["bash"] is True
    assert called["python"] is False


def test_resolve_scripts_dir_source_layout():
    from beacon_cli.main import _resolve_scripts_dir

    scripts = _resolve_scripts_dir(ROOT)
    assert scripts == ROOT / "scripts"
    assert (scripts / "codex-receive-loop.py").is_file()


def test_resolve_scripts_dir_wheel_layout(tmp_path):
    from beacon_cli.main import _resolve_scripts_dir

    bundled = tmp_path / "_bundled_scripts"
    bundled.mkdir()
    (bundled / "codex-receive-loop.py").write_text("# stub\n")
    assert _resolve_scripts_dir(tmp_path) == bundled


def test_resolve_scripts_dir_missing_returns_none(tmp_path):
    from beacon_cli.main import _resolve_scripts_dir

    assert _resolve_scripts_dir(tmp_path) is None


def test_codex_script_root_command_prints_dir(capsys, monkeypatch):
    from beacon_cli import main as main_mod

    monkeypatch.setattr(main_mod, "_find_repo_root", lambda: ROOT)
    rc = main_mod.main(["__codex-script-root__"])
    out = capsys.readouterr().out.strip()
    assert rc == 0
    assert out == str(ROOT / "scripts")


def test_codex_script_root_command_exit1_when_unresolvable(capsys, monkeypatch):
    from beacon_cli import main as main_mod

    monkeypatch.setattr(main_mod, "_find_repo_root", lambda: None)
    rc = main_mod.main(["__codex-script-root__"])
    out = capsys.readouterr().out.strip()
    assert rc == 1
    assert out == ""
