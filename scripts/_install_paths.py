from __future__ import annotations

from pathlib import Path

_LIB_SUBDIRS = ("lib", "_bundled_lib")

def resolve_lib_dir(install_root: "str | Path") -> Path:
    root = Path(install_root)
    for sub in _LIB_SUBDIRS:
        candidate = root / sub
        if candidate.is_dir():
            return candidate
    return root / _LIB_SUBDIRS[0]
