#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import pathlib
import sys

USAGE = "Only one place may read which Skill a tool call names."

SKILL_KEYS = frozenset({"skill"})

OWNER_RELPATH = "lib/tool_effect.py"


def _key_of(node: ast.AST) -> str:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr == "get" and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                return first.value
    if isinstance(node, ast.Subscript):
        index = node.slice
        if isinstance(index, ast.Constant) and isinstance(index.value, str):
            return index.value
    return ""


def audit_file(path: pathlib.Path) -> list:
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    lines = source.split("\n")
    found = []
    for node in ast.walk(tree):
        if _key_of(node) in SKILL_KEYS and _key_of(node):
            excerpt = lines[node.lineno - 1].strip() if node.lineno <= len(lines) else ""
            found.append((node.lineno, excerpt[:120]))
    return found


def census(repo: pathlib.Path) -> list:
    paths = []
    for pattern in ("lib/*.py", "bin/*.py", "beacon_cli/**/*.py"):
        paths.extend(sorted(repo.glob(pattern)))
    return [p for p in paths if p.is_file()]


def main() -> int:
    repo = pathlib.Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=USAGE)
    parser.add_argument("--repo", default=str(repo))
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    root = pathlib.Path(args.repo)

    owner = (root / OWNER_RELPATH).resolve()
    scanned = 0
    offenders = []
    owner_reads = 0
    for path in census(root):
        scanned += 1
        reads = audit_file(path)
        if not reads:
            continue
        if path.resolve() == owner:
            owner_reads += len(reads)
            continue
        for line, excerpt in reads:
            offenders.append((path.relative_to(root), line, excerpt))

    if offenders:
        print(f"FAIL: {len(offenders)} place(s) outside {OWNER_RELPATH} read "
              f"which Skill a call names.", file=sys.stderr)
        print("That decision has one owner (tool_effect._skill_name, reached "
              "through ledger_name) because two readers can disagree about the "
              "same payload — and then one tool is gated while another is "
              "recorded. Call ledger_name() instead of parsing the payload.",
              file=sys.stderr)
        for rel, line, excerpt in offenders:
            print(f"  {rel}:{line}  {excerpt}", file=sys.stderr)
        return 1

    if owner_reads == 0:
        print(f"FAIL: {OWNER_RELPATH} does not read the Skill key at all, so "
              f"this guard has lost its anchor and would pass on an empty "
              f"census. Check that tool_effect._skill_name still exists.",
              file=sys.stderr)
        return 1

    if not args.quiet:
        print(f"OK: {scanned} production file(s) scanned; only "
              f"{OWNER_RELPATH} reads which Skill a call names "
              f"({owner_reads} read(s) there).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
