#!/usr/bin/env python3
from __future__ import annotations

import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER_DIR = os.path.join(ROOT, "server")

OWNER = "_libpath.py"


def _string_constants(node: ast.AST) -> set[str]:
    out: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            out.add(sub.value)
    return out


def _targets_lib(strings: set[str]) -> bool:
    for s in strings:
        norm = s.replace("\\", "/").rstrip("/")
        if norm == "lib" or norm.endswith("/lib"):
            return True
    return False


def _name_to_strings(tree: ast.AST) -> dict[str, set[str]]:
    table: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            value = node.value
            if value is None:
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            strings = _string_constants(value)
            if not strings:
                continue
            for t in targets:
                if isinstance(t, ast.Name):
                    table.setdefault(t.id, set()).update(strings)
    return table


def _is_sys_path_mutation(call: ast.Call) -> bool:
    func = call.func
    if not isinstance(func, ast.Attribute) or func.attr not in ("insert", "append"):
        return False
    owner = func.value
    return isinstance(owner, ast.Attribute) and owner.attr == "path"


def find_lib_path_inserts() -> list[tuple[str, int, str]]:
    findings: list[tuple[str, int, str]] = []
    for fname in sorted(os.listdir(SERVER_DIR)):
        if not fname.endswith(".py") or fname == OWNER:
            continue
        path = os.path.join(SERVER_DIR, fname)
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        try:
            tree = ast.parse(src, filename=path)
        except SyntaxError as exc:
            findings.append((fname, getattr(exc, "lineno", 0) or 0, f"構文解析できない: {exc}"))
            continue
        names = _name_to_strings(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not _is_sys_path_mutation(node):
                continue
            strings = set()
            for arg in node.args:
                strings |= _string_constants(arg)
                if isinstance(arg, ast.Name):
                    strings |= names.get(arg.id, set())
            if _targets_lib(strings):
                findings.append((fname, node.lineno, ast.unparse(node)))
    return findings


def main(argv: list[str]) -> int:
    findings = find_lib_path_inserts()
    if not findings:
        print(
            f"[check-lib-path-single-owner] OK: lib/ を sys.path に載せるのは "
            f"server/{OWNER} だけ (server/*.py を構文木で検査)。"
        )
        return 0

    print(
        f"[check-lib-path-single-owner] NG: lib/ への道を知る箇所が "
        f"server/{OWNER} の外に {len(findings)} 件あります。",
        file=sys.stderr,
    )
    for fname, lineno, snippet in findings:
        print(f"  server/{fname}:{lineno}  {snippet}", file=sys.stderr)
    print(
        f"\n  直し方: その行を削り、ファイル冒頭 (最初の lib/ import より上) で\n"
        f"  `import _libpath` に置き換えてください。知識の写しが増えると、\n"
        f"  lib/ の位置を変えたときに 1 箇所だけ取り残されます。",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
