#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import re
import sys

USAGE = """untrusted_turn.arm() hardcoded-timestamp date-bomb detector.

python3 scripts/check-arm-fixed-timestamp.py            # warn mode (= pre-commit default)
python3 scripts/check-arm-fixed-timestamp.py --strict   # exit 1 if violation (= CI / gate)
python3 scripts/check-arm-fixed-timestamp.py <path> ...  # 特定ファイルのみ走査 (= staged files)"""

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS_DIR = os.path.join(REPO_ROOT, "tests")

_AT_LITERAL = re.compile(r"""(?<!["'])\bat\s*=\s*["']20\d\d-\d\d-\d\d""")
_ARM_CALL = re.compile(r"\barm\s*\(")
_LOOKBACK = 5


def _iter_test_files(paths: "list[str]"):
    if paths:
        for p in paths:
            ap = p if os.path.isabs(p) else os.path.join(REPO_ROOT, p)
            if ap.endswith(".py") and os.path.isfile(ap):
                yield ap
        return
    for base, _dirs, files in os.walk(TESTS_DIR):
        for f in files:
            if f.endswith(".py"):
                yield os.path.join(base, f)


def _scan(path: str) -> "list[tuple[int, str]]":
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except Exception:
        return []
    hits = []
    for i, line in enumerate(lines):
        if not _AT_LITERAL.search(line):
            continue
        window = "\n".join(lines[max(0, i - _LOOKBACK):i + 1])
        if _ARM_CALL.search(window):
            hits.append((i + 1, line.strip()))
    return hits


def main() -> int:
    parser = argparse.ArgumentParser(description=USAGE)
    parser.add_argument("paths", nargs="*", help="走査する *.py (省略時は tests/ 全体)")
    parser.add_argument(
        "--strict", action="store_true",
        help="違反を検知したら exit 1 (= CI / gate 用)。default は warn のみ。")
    args = parser.parse_args()

    violations = []
    for path in _iter_test_files(args.paths):
        for lineno, snippet in _scan(path):
            rel = os.path.relpath(path, REPO_ROOT)
            violations.append((rel, lineno, snippet))

    if not violations:
        print("[arm-fixed-timestamp] OK: no hardcoded absolute `at=` in arm() test calls")
        return 0

    print(
        "[arm-fixed-timestamp] FAIL: arm() に固定の絶対時刻を渡しているテストがあります。",
        file=sys.stderr)
    print(
        "  この pending は _STALE_HOURS (24h) 剪定で自滅し、その時刻を過ぎるとテストが",
        file=sys.stderr)
    print(
        "  「書いた直後に is_armed が None」で RED 化します (= date-bomb、ms-169 e-6305)。",
        file=sys.stderr)
    print("", file=sys.stderr)
    for rel, lineno, snippet in violations:
        print(f"  - {rel}:{lineno}  {snippet}", file=sys.stderr)
    print("", file=sys.stderr)
    print(
        "  直し方: `at=` を省略する (arm は現在時刻を使う。多くのテストは armed_at を",
        file=sys.stderr)
    print(
        "          assert しないので十分)。固定オフセットが要るなら now から相対計算する。",
        file=sys.stderr)

    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
