from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path


def find_beacon_root(start: "str | Path") -> "Path | None":
    try:
        cur = Path(start).resolve()
    except Exception:
        return None
    for cand in (cur, *cur.parents):
        try:
            if (cand / ".beacon" / "project.json").exists():
                return cand
        except Exception:
            continue
    return None


def read_hook_input() -> "dict | None":
    try:
        raw = sys.stdin.read()
    except Exception:
        return None
    try:
        data = json.loads(raw) if raw.strip() else {}
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _lib_dirs() -> tuple:
    here = Path(__file__).resolve().parent
    return (here.parent / "lib", here.parent.parent / "lib")


def import_lib(*names: str) -> "dict | None":
    if not names:
        raise ValueError("import_lib requires at least one module name")
    for lib_dir in _lib_dirs():
        try:
            present = all((lib_dir / f"{n}.py").exists() for n in names)
        except Exception:
            present = False
        if not present:
            continue
        if str(lib_dir) not in sys.path:
            sys.path.insert(0, str(lib_dir))
        try:
            return {n: importlib.import_module(n) for n in names}
        except Exception:
            return None
    return None
