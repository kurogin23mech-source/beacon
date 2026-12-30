#!/usr/bin/env python3
from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


_EXTRACTORS = {
    "viewer/build.sh": (r'NAME="([A-Za-z0-9._-]+)"', 0),
    "lib/cmd_view.py": (r'name\s*=\s*"([A-Za-z0-9._-]+)"\s*\+\s*ext', 0),
    ".github/workflows/release-build.yml":
        (r'viewer/dist/([A-Za-z0-9._-]+?)(?:-\$\{os\}|\$\{ext\})', 0),
    "packaging/homebrew/beacon.rb":
        (r'cd\s+"viewer".*?bin/"([A-Za-z0-9._-]+)"', re.DOTALL),
}


def extract_names() -> dict:
    out = {}
    for rel, (pat, flags) in _EXTRACTORS.items():
        names = set(re.findall(pat, _read(rel), flags))
        out[rel] = names
    return out


def check() -> list:
    found = extract_names()
    problems = []

    sot = found.get("viewer/build.sh", set())
    if len(sot) != 1:
        problems.append(
            f"viewer/build.sh: expected exactly one NAME= viewer name, "
            f"found {sorted(sot) or 'none'}")
        return problems
    canonical = next(iter(sot))

    for rel, names in found.items():
        if not names:
            problems.append(
                f"{rel}: no viewer-name token matched (extractor drifted, or the "
                f"reference was removed/renamed away from {canonical!r})")
            continue
        drifted = {n for n in names if n != canonical}
        if drifted:
            problems.append(
                f"{rel}: uses {sorted(drifted)} but build.sh (source of truth) "
                f"builds {canonical!r} — rename all layers together")
    return problems


def main() -> int:
    problems = check()
    if problems:
        print("beacon-view name drift across layers:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1
    print("OK: beacon-view name is consistent across build.sh / cmd_view.py / "
          "release-build.yml / beacon.rb")
    return 0


if __name__ == "__main__":
    sys.exit(main())
