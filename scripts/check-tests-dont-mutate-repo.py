#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import pathlib
import sys

USAGE = "No test may write to a file of the repository it is testing."

REPO_ROOT_HINTS = ("REPO", "ROOT", "parents[1]", "parents[2]", "parent.parent")

MUTATING_METHODS = frozenset({
    "write_text", "write_bytes", "touch", "unlink", "rename", "replace",
    "rmdir", "chmod", "symlink_to", "hardlink_to",
})

SHUTIL_DEST_SECOND = frozenset({"copy", "copy2", "copyfile", "move", "copytree"})


def _repo_rooted_names(tree: ast.Module, source: str) -> dict:
    names = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        segment = ast.get_source_segment(source, node.value) or ""
        if not any(hint in segment for hint in REPO_ROOT_HINTS):
            continue
        if "tmp" in segment.lower():
            continue
        for target in node.targets:
            if isinstance(target, ast.Name):
                names[target.id] = segment
    return names


def _name_of(node: ast.AST) -> str:
    return node.id if isinstance(node, ast.Name) else ""


def audit_file(path: pathlib.Path) -> list[tuple[int, str, str]]:
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    names = _repo_rooted_names(tree, source)
    if not names:
        return []

    findings: list[tuple[int, str, str]] = []

    def flag(node, what, bound_name):
        findings.append((node.lineno, what, names[bound_name]))

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in MUTATING_METHODS:
            target = _name_of(func.value)
            if target in names:
                flag(node, f"{target}.{func.attr}()", target)
        if isinstance(func, ast.Name) and func.id == "open" and node.args:
            target = _name_of(node.args[0])
            mode = ""
            if len(node.args) > 1:
                mode = ast.get_source_segment(source, node.args[1]) or ""
            for kw in node.keywords:
                if kw.arg == "mode":
                    mode = ast.get_source_segment(source, kw.value) or ""
            if target in names and any(c in mode for c in ("w", "a", "+", "x")):
                flag(node, f"open({target}, {mode})", target)
        if (isinstance(func, ast.Attribute) and func.attr in SHUTIL_DEST_SECOND
                and len(node.args) > 1):
            target = _name_of(node.args[1])
            if target in names:
                flag(node, f"shutil.{func.attr}(..., {target})", target)

    return findings


def main() -> int:
    repo = pathlib.Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=USAGE)
    parser.add_argument("--tests-dir", default=str(repo / "tests"))
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    tests_dir = pathlib.Path(args.tests_dir)
    scanned = 0
    all_findings = []
    targets = sorted(tests_dir.glob("test_*.py")) + sorted(
        tests_dir.glob("**/conftest.py")) + [
        p for p in [repo / "conftest.py"] if p.exists()]
    for path in targets:
        scanned += 1
        for line, what, bound in audit_file(path):
            all_findings.append((path.name, line, what, bound))

    if all_findings:
        print(f"FAIL: {len(all_findings)} place(s) in the test suite write to a "
              f"file of the checkout.", file=sys.stderr)
        print("The suite runs in parallel over ONE checkout, so the other "
              "workers read or execute the half-written file. Restoring it "
              "afterwards does not close the window.", file=sys.stderr)
        print("Copy the file, break the COPY, and point the guard at the copy "
              "(give the guard a path argument if it has none).", file=sys.stderr)
        for name, line, what, bound in all_findings:
            print(f"  tests/{name}:{line}  {what}\n"
                  f"      bound as: {bound}", file=sys.stderr)
        return 1

    if not args.quiet:
        print(f"OK: {scanned} test module(s) scanned; none writes to the "
              f"checkout.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
