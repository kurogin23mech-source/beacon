#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

SKIP_DIRS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".worktrees",
    ".claude", ".trash", ".archive", "build", "dist", ".mypy_cache",
    ".pytest_cache",
}

ALLOWLIST: dict[tuple[str, str], tuple[str, bool]] = {
    ("lib/pid_liveness.py", "_pid_alive_posix"): (
        "唯一の正規の置き場所。pid_alive() が os.name で分岐した POSIX 側の実装本体。",
        False,
    ),
    ("beacon_cli/hooks/context_monitor.py", "_pid_alive"): (
        "e-6588 で呼び出し側を POSIX 限定に gate 済み。このフックは pipx の素の "
        "stdlib だけで動く自己完結ファイルという設計制約があり lib/ を import "
        "しないため、単一 probe に寄せず gate を維持する。",
        True,
    ),
}

POSIX_GATE_HINT = 'if os.name != "posix": return'


def _iter_python_files() -> list[Path]:
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(REPO_ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if name.endswith(".py"):
                out.append(Path(dirpath) / name)
    return sorted(out)


_ZERO_VALUED_SIGNAL_NAMES = {"SIG_DFL"}


def _signal_is_provably_nonzero(node: ast.expr) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, int) and node.value != 0
    if isinstance(node, ast.Attribute):
        return node.attr.startswith("SIG") and node.attr not in _ZERO_VALUED_SIGNAL_NAMES
    return False


def _kill_zero_sites(tree: ast.AST, imports_bare_kill: bool) -> list[tuple[int, str]]:
    enclosing: dict[ast.AST, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for child in ast.walk(node):
                enclosing.setdefault(child, node.name)

    sites: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_os_kill = (
            isinstance(func, ast.Attribute)
            and func.attr == "kill"
            and isinstance(func.value, ast.Name)
            and func.value.id == "os"
        ) or (
            imports_bare_kill and isinstance(func, ast.Name) and func.id == "kill"
        )
        if not is_os_kill:
            continue

        opaque = any(isinstance(a, ast.Starred) for a in node.args) or any(
            kw.arg is None for kw in node.keywords
        )
        sig: ast.expr | None = None
        if len(node.args) >= 2:
            sig = node.args[1]
        else:
            for kw in node.keywords:
                if kw.arg == "sig":
                    sig = kw.value
                    break

        if not opaque:
            if sig is None:
                continue
            if _signal_is_provably_nonzero(sig):
                continue
        sites.append((node.lineno, enclosing.get(node, "<module>")))
    return sites


def _imports_bare_kill(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "os":
            if any(a.name == "kill" for a in node.names):
                return True
    return False


def _has_posix_gate(tree: ast.AST, probe_name: str) -> list[str]:
    ungated: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name == probe_name:
            continue
        calls_probe = any(
            isinstance(c, ast.Call)
            and isinstance(c.func, ast.Name)
            and c.func.id == probe_name
            for c in ast.walk(node)
        )
        if not calls_probe:
            continue
        if not _gate_in_body(node):
            ungated.append(node.name)
    return ungated


def _gate_in_body(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for stmt in ast.walk(func):
        if not isinstance(stmt, ast.If):
            continue
        test = stmt.test
        if not (isinstance(test, ast.Compare) and len(test.ops) == 1):
            continue
        if not isinstance(test.ops[0], ast.NotEq):
            continue
        left, right = test.left, test.comparators[0]
        is_os_name = (
            isinstance(left, ast.Attribute)
            and left.attr == "name"
            and isinstance(left.value, ast.Name)
            and left.value.id == "os"
        )
        is_posix = isinstance(right, ast.Constant) and right.value == "posix"
        if not (is_os_name and is_posix):
            continue
        if any(isinstance(s, ast.Return) for s in ast.walk(stmt)):
            return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Detect Windows-unsafe os.kill(pid, 0) liveness probes.",
    )
    parser.add_argument(
        "--strict", action="store_true", help="exit 1 on drift (CI gate)"
    )
    parser.add_argument(
        "--root", default=None,
        help="scan this directory instead of the repo root (used by the guard's own test)",
    )
    args = parser.parse_args()

    global REPO_ROOT
    if args.root:
        REPO_ROOT = Path(args.root).resolve()

    problems: list[str] = []

    for path in _iter_python_files():
        rel = path.relative_to(REPO_ROOT).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, SyntaxError):
            continue
        bare = _imports_bare_kill(tree)
        for lineno, func_name in _kill_zero_sites(tree, bare):
            entry = ALLOWLIST.get((rel, func_name))
            if entry is None:
                problems.append(
                    f"{rel}:{lineno}: os.kill in {func_name}() の signal が 0 でないと "
                    f"証明できません — Windows ではこれは生存判定ではなく "
                    f"TerminateProcess になります。"
                    f"`from pid_liveness import pid_alive` を使ってください "
                    f"(lib/pid_liveness.py)。"
                )
                continue
            reason, needs_gate = entry
            if needs_gate:
                ungated = _has_posix_gate(tree, func_name)
                if ungated:
                    problems.append(
                        f"{rel}:{lineno}: {func_name}() は allowlist 上 "
                        f"'呼び出し側が POSIX gate 済み' を根拠に許可されていますが、"
                        f"gate を持たない呼び出し元があります: "
                        f"{', '.join(sorted(ungated))}。gate を戻すか "
                        f"pid_liveness.pid_alive に寄せてください。"
                    )

    if problems:
        sys.stderr.write("[check-pid-liveness] Windows-unsafe な pid 生存判定:\n")
        for p in problems:
            sys.stderr.write(f"  - {p}\n")
        sys.stderr.write(
            "\n背景: ms-133 / e-6591。Python の os.kill は Windows で signal 0 でも\n"
            "TerminateProcess を呼ぶため、生存確認が相手を終了させます。\n"
        )
        return 1 if args.strict else 0

    print(
        "[check-pid-liveness] ok — signal が非 0 と証明できない os.kill は "
        "allowlist 内のみ (literal 0 / 定数 / *args / sig= の各形を検査)。"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
