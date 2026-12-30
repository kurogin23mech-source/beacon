from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

from ._version import __version__


# `sys.stdout.reconfigure(encoding=...)` on TextIOWrapper streams, so we
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError, OSError):
        pass


def _find_repo_root() -> Optional[Path]:
    env_root = os.environ.get("BEACON_DIR")
    if env_root:
        p = Path(env_root)
        if (p / "lib" / "commands.py").exists():
            return p

    here = Path(__file__).resolve().parent.parent
    if (here / "lib" / "commands.py").exists():
        return here

    bundled = Path(__file__).resolve().parent / "_bundled_lib"
    if (bundled / "commands.py").exists():
        return Path(__file__).resolve().parent

    return None


def _resolve_commands_py(root: Path) -> Optional[Path]:
    candidate = root / "lib" / "commands.py"
    if candidate.exists():
        return candidate
    candidate = root / "_bundled_lib" / "commands.py"
    if candidate.exists():
        return candidate
    return None


def _resolve_lib_dir(root: Path) -> Optional[Path]:
    if (root / "lib" / "commands.py").exists():
        return root / "lib"
    if (root / "_bundled_lib" / "commands.py").exists():
        return root / "_bundled_lib"
    return None


def _resolve_scripts_dir(root: Path) -> Optional[Path]:
    candidate = root / "scripts"
    if (candidate / "codex-receive-loop.py").exists():
        return candidate
    candidate = root / "_bundled_scripts"
    if (candidate / "codex-receive-loop.py").exists():
        return candidate
    return None


def _find_bash() -> Optional[str]:
    return shutil.which("bash")


def _find_bin_beacon(root: Path) -> Optional[Path]:
    candidate = root / "bin" / "beacon"
    if candidate.exists():
        return candidate
    return None


def _python_dispatch(root: Optional[Path], argv: list[str]) -> int:
    from . import dispatch as _dispatch

    if not argv:
        return _dispatch.dispatch(root, argv)
    if argv[0] in ("--version", "-V", "version"):
        print(f"beacon {__version__}")
        return 0
    if argv[0] in ("--help", "-h", "help"):
        _print_help()
        return 0
    return _dispatch.dispatch(root, argv)


def _print_help() -> None:
    from . import dispatch as _dispatch

    _dispatch._print_top_help()


def _bash_dispatch(bash: str, bin_beacon: Path, argv: list[str]) -> int:
    cmd = [bash, str(bin_beacon), *argv]
    try:
        return subprocess.call(cmd)
    except OSError as exc:
        _eprint(f"Error launching bash dispatch: {exc}")
        return 2


def main(argv: Optional[list[str]] = None) -> int:
    if argv is None:
        argv = sys.argv[1:]

    root = _find_repo_root()
    bash = _find_bash()

    if argv and argv[0] in ("--version", "-V"):
        print(f"beacon {__version__}")
        return 0

    if argv and argv[0] == "__codex-script-root__":
        scripts_dir = _resolve_scripts_dir(root) if root is not None else None
        if scripts_dir is None:
            return 1
        print(str(scripts_dir))
        return 0

    use_bash = (
        root is not None
        and bash is not None
        and os.name != "nt"
        and not os.environ.get("BEACON_NO_BASH")
    )
    if use_bash:
        bin_beacon = _find_bin_beacon(root)
        if bin_beacon is not None:
            return _bash_dispatch(bash, bin_beacon, argv)

    return _python_dispatch(root, argv)


def _eprint(*args, **kwargs) -> None:
    kwargs.setdefault("file", sys.stderr)
    print(*args, **kwargs)


if __name__ == "__main__":
    raise SystemExit(main())
