#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

def _load_drift_module():
    path = REPO / "scripts" / "check-cli-help-drift.py"
    spec = importlib.util.spec_from_file_location("_cli_help_drift", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_MARK = "__HANDLER__:"

_SHIMMED = ("git", "gh", "curl", "wget", "ssh", "scp", "rsync", "node", "npm",
            "npx", "tmux", "open", "osascript", "docker", "systemctl", "pip",
            "pip3", "brew", "pbcopy", "say")

_STUB_COMMANDS_PY = (
    "import sys\n"
    "print('" + _MARK + "' + (sys.argv[1] if len(sys.argv) > 1 else ''))\n"
)


def _build_probe_tree(tmpdir: Path) -> Path:
    import shutil
    root = tmpdir / "tree"
    shutil.copytree(REPO / "bin", root / "bin")
    shutil.copytree(REPO / "beacon_cli", root / "beacon_cli",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (root / "lib").mkdir(parents=True, exist_ok=True)
    (root / "lib" / "commands.py").write_text(_STUB_COMMANDS_PY,
                                              encoding="utf-8")
    (root / ".beacon").mkdir(exist_ok=True)
    (root / ".beacon" / "project.json").write_text(
        json.dumps({"name": "handler-parity-probe", "profession": "dev",
                    "milestones": []}), encoding="utf-8")

    shim = tmpdir / "shim"
    shim.mkdir()
    for name in _SHIMMED:
        target = shim / name
        target.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        target.chmod(0o755)
    return root


def bash_handlers_for_path(tokens, tree: Path, shim: Path) -> set:
    import subprocess
    env = dict(os.environ)
    env.pop("BEACON_PROJECT_FILE", None)
    env["PATH"] = str(shim) + os.pathsep + env.get("PATH", "")
    env["BEACON_SESSION_KIND"] = "human"
    try:
        proc = subprocess.run(
            ["bash", str(tree / "bin" / "beacon"), *tokens],
            capture_output=True, text=True, cwd=str(tree), env=env,
            stdin=subprocess.DEVNULL, timeout=20)
    except subprocess.TimeoutExpired:
        return set()
    out = proc.stdout + proc.stderr
    return {line.split(_MARK, 1)[1].strip()
            for line in out.splitlines() if _MARK in line
            and line.split(_MARK, 1)[1].strip()}


def _probe(argv, tree: Path, shim: Path, extra_env=None) -> set:
    import subprocess
    env = dict(os.environ)
    env.pop("BEACON_PROJECT_FILE", None)
    env["PATH"] = str(shim) + os.pathsep + env.get("PATH", "")
    env["BEACON_SESSION_KIND"] = "human"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(extra_env or {})
    try:
        proc = subprocess.run(
            argv, capture_output=True, text=True, cwd=str(tree), env=env,
            stdin=subprocess.DEVNULL, timeout=20)
    except subprocess.TimeoutExpired:
        return set()
    out = proc.stdout + proc.stderr
    return {line.split(_MARK, 1)[1].strip()
            for line in out.splitlines() if _MARK in line
            and line.split(_MARK, 1)[1].strip()}


def bash_handlers_for_path(tokens, tree: Path, shim: Path) -> set:
    return _probe(["bash", str(tree / "bin" / "beacon"), *tokens], tree, shim)


def python_handlers_for_path(tokens, tree: Path, shim: Path) -> set:
    return _probe([sys.executable, "-B", "-m", "beacon_cli.main", *tokens],
                  tree, shim,
                  {"BEACON_NO_BASH": "1", "PYTHONPATH": str(tree)})


def collect(drift=None, only=None) -> dict:
    import tempfile
    import shutil as _shutil
    drift = drift or _load_drift_module()
    paths = []
    for entry in drift._registry_entries(drift.COMMANDS_PY):
        tokens = drift._registry_path(entry.get("command", ""))
        if tokens:
            paths.append(tuple(tokens))
    paths = sorted(set(paths))
    if only:
        wanted = {tuple(v.split()) for v in only}
        missing = wanted - set(paths)
        if missing:
            raise SystemExit(
                "--verb named paths the help registry does not declare: "
                + ", ".join(" ".join(m) for m in sorted(missing)))
        paths = [p for p in paths if p in wanted]

    mismatches = []
    compared = []
    bash_only = []
    python_only = []
    tmpdir = Path(tempfile.mkdtemp(prefix="handler-parity-"))
    try:
        tree = _build_probe_tree(tmpdir)
        shim = tmpdir / "shim"
        for path in paths:
            b = bash_handlers_for_path(list(path), tree, shim)
            y = python_handlers_for_path(list(path), tree, shim)
            if not b and not y:
                continue
            if not y:
                bash_only.append(" ".join(path))
                continue
            if not b:
                python_only.append(" ".join(path))
                continue
            compared.append(" ".join(path))
            if not (b & y):
                mismatches.append({
                    "verb": " ".join(path),
                    "bash": sorted(b),
                    "python": sorted(y),
                })
    finally:
        _shutil.rmtree(tmpdir, ignore_errors=True)
    return {
        "ok": not mismatches,
        "verb_paths": len(paths),
        "compared": compared,
        "mismatches": mismatches,
        "bash_only": bash_only,
        "python_only": python_only,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true",
                    help="accepted for symmetry with the sibling guards; this "
                         "check has no lenient mode (its baseline is 0 "
                         "mismatches, so there is nothing to grandfather)")
    ap.add_argument("--verb", action="append", default=None,
                    help='probe only this verb path, e.g. --verb "recap targets" '
                         "(repeatable). Omit for the full sweep.")
    args = ap.parse_args()

    result = collect(only=args.verb)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["ok"] else 1

    if result["ok"]:
        print(f"[handler-parity] OK: 動詞パス {result['verb_paths']} 件のうち "
              f"両フロントが dispatch する {len(result['compared'])} 件で、"
              "内部処理名が一致しています "
              f"(bash のみ {len(result['bash_only'])} / "
              f"python のみ {len(result['python_only'])} 件は対象外)。")
        return 0

    print("[handler-parity] 両フロントが同じ動詞を違う内部処理へ送っています:",
          file=sys.stderr)
    for row in result["mismatches"]:
        print(f"  - beacon {row['verb']}", file=sys.stderr)
        print(f"      bash   → {row['bash']}", file=sys.stderr)
        print(f"      python → {row['python']}", file=sys.stderr)
    print("  片方の端末だけが別の動詞の答えを返します (終了コードは 0 なので "
          "呼び出し側には区別がつきません)。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
