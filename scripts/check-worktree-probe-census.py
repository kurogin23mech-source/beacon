#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PROBE_FLAGS = frozenset({"--git-dir", "--git-common-dir"})

SCAN_DIRS = ("beacon_cli", "lib", "scripts", "server", "bin")

CENSUS = frozenset({
    ("beacon_cli/hooks/context_monitor.py", "_worktree_shared_base"),
    ("scripts/check-branch-focus-divergence.py", "is_in_main_project_root"),
    ("lib/cmd_milestone.py", "_is_in_main_project_root"),
    ("lib/cmd_milestone.py", "_is_git_project"),
    ("lib/commands_shared.py", "_worktree_shared_dir"),
})


DECLARES_THE_COUNT = frozenset({
    ("beacon_cli/hooks/context_monitor.py", "_worktree_shared_base"),
})


def _string_constants(node: ast.AST) -> set:
    out = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            out.add(sub.value)
    return out


def _name_to_strings(tree: ast.AST) -> dict:
    table: dict = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            value = node.value
            if value is None:
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            strings = _literal_strings(value)
            if not strings:
                continue
            for t in targets:
                if isinstance(t, ast.Name):
                    table.setdefault(t.id, set()).update(strings)
    return table


def _literal_strings(value: ast.AST) -> set:
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return {value.value}
    if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
        return {el.value for el in value.elts
                if isinstance(el, ast.Constant) and isinstance(el.value, str)}
    return set()


def _tokens(strings: set) -> set:
    out = set()
    for s in strings:
        out.add(s)
        out |= {tok for tok in s.split() if tok}
    return out


def _is_probe_call(call: ast.Call, names: dict) -> bool:
    strings = set()
    for arg in list(call.args) + [kw.value for kw in call.keywords]:
        strings |= _string_constants(arg)
        for sub in ast.walk(arg):
            if isinstance(sub, ast.Name):
                strings |= names.get(sub.id, set())
    toks = _tokens(strings)
    return ("git" in toks and "rev-parse" in toks and bool(toks & PROBE_FLAGS))


def _enclosing_function(tree: ast.AST, target: ast.AST) -> str:
    best = "<module>"
    best_span = None
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        end = getattr(node, "end_lineno", None)
        if end is None or not (node.lineno <= target.lineno <= end):
            continue
        span = end - node.lineno
        if best_span is None or span < best_span:
            best, best_span = node.name, span
    return best


def find_probe_sites(root: str = None) -> set:
    root = root or ROOT
    found = set()
    for top in SCAN_DIRS:
        base = os.path.join(root, top)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames
                           if d not in ("__pycache__", ".trash", "node_modules")]
            for fname in sorted(filenames):
                if not fname.endswith(".py"):
                    continue
                path = os.path.join(dirpath, fname)
                rel = os.path.relpath(path, root).replace("\\", "/")
                try:
                    with open(path, encoding="utf-8") as fh:
                        tree = ast.parse(fh.read(), filename=path)
                except (SyntaxError, UnicodeDecodeError):
                    continue
                names = _name_to_strings(tree)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and _is_probe_call(node, names):
                        found.add((rel, _enclosing_function(tree, node)))
    return found


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Count the production call sites that ask git about "
                    "--git-dir / --git-common-dir and compare to the census.",
    )
    parser.add_argument(
        "--strict", action="store_true", help="exit 1 on drift (CI gate)"
    )
    parser.add_argument(
        "--root", default=None,
        help="scan this directory instead of the repo root "
             "(used by the guard's own test)",
    )
    args = parser.parse_args()
    root = os.path.abspath(args.root) if args.root else ROOT

    found = find_probe_sites(root)
    added = sorted(found - CENSUS)
    removed = sorted(CENSUS - found)
    if not added and not removed:
        print(
            "[check-worktree-probe-census] OK: git に worktree の素性を尋ねるのは "
            f"台帳どおり {len(CENSUS)} 箇所 (本番コードを構文木で検査、tests/ は対象外)。"
            " 旗を実行時に組み立てる形は見ていない (docstring の『残る限界』参照)。"
        )
        return 0

    print(
        "[check-worktree-probe-census] NG: worktree 判定の箇所が台帳と違います。",
        file=sys.stderr,
    )
    for rel, func in added:
        print(f"  + 台帳に無い: {rel}::{func}", file=sys.stderr)
    for rel, func in removed:
        print(f"  - 台帳にあるが見つからない: {rel}::{func}", file=sys.stderr)
    targets = ", ".join(f"{rel}::{func}" for rel, func in sorted(DECLARES_THE_COUNT))
    print(
        "\n  直し方: このスクリプトの CENSUS を実態に合わせ、**あわせて件数を宣言\n"
        f"  している説明文も直す**: {targets}\n"
        "  (他の箇所は件数を宣言していないので、直す対象はこれだけ。git の答えの形を\n"
        "  変える変更は、台帳の全員を同時に見る必要があります。)",
        file=sys.stderr,
    )
    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
