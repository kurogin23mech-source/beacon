#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))
import skill_converter as sc

SHARED = REPO / "shared" / "skills"
PLUGIN_SKILLS = REPO / "plugins" / "beacon" / "skills"
PLUGIN_ONLY = {"beacon-codex-bridge", "beacon-codex-armed"}


def _canonical_names() -> list[str]:
    return sorted(
        p.name
        for p in SHARED.iterdir()
        if p.is_dir() and (p / "SKILL.md").is_file()
    )


def check() -> int:
    canonical = _canonical_names()
    drift = []
    for name in canonical:
        src = SHARED / name / "SKILL.md"
        dst = PLUGIN_SKILLS / name / "SKILL.md"
        if not dst.is_file():
            drift.append(f"missing: plugins/beacon/skills/{name}/SKILL.md")
        elif dst.read_bytes() != src.read_bytes():
            drift.append(f"stale: plugins/beacon/skills/{name}/SKILL.md")
    present = {p.name for p in PLUGIN_SKILLS.iterdir() if p.is_dir()}
    stray = present - set(canonical) - PLUGIN_ONLY
    for s in sorted(stray):
        drift.append(f"stray: plugins/beacon/skills/{s} (not canonical, not plugin-only)")
    for missing_only in PLUGIN_ONLY - present:
        drift.append(f"missing plugin-only: plugins/beacon/skills/{missing_only}")
    if drift:
        print("Codex plugin skills OUT OF SYNC:", file=sys.stderr)
        for d in drift:
            print(f"  - {d}", file=sys.stderr)
        print("Run: python scripts/build-codex-plugin-skills.py", file=sys.stderr)
        return 1
    print(f"in sync: {len(canonical)} canonical + {len(PLUGIN_ONLY)} plugin-only = "
          f"{len(canonical) + len(PLUGIN_ONLY)}")
    return 0


def build() -> int:
    canonical = _canonical_names()
    for name in canonical:
        sk = sc.read_canonical_skill(SHARED / name)
        sc.render_codex(sk, PLUGIN_SKILLS / name)
        print(f"materialized {name}")
    present = {p.name for p in PLUGIN_SKILLS.iterdir() if p.is_dir()}
    stray = present - set(canonical) - PLUGIN_ONLY
    if stray:
        print(
            f"WARNING: stray plugin skill dirs (not canonical, not plugin-only): "
            f"{sorted(stray)} — remove by hand (move to .trash) if a skill was renamed/dropped.",
            file=sys.stderr,
        )
    print(f"done: {len(canonical)} canonical + {len(PLUGIN_ONLY)} plugin-only = "
          f"{len(canonical) + len(PLUGIN_ONLY)} expected in plugins/beacon/skills/")
    return 0


if __name__ == "__main__":
    sys.exit(check() if "--check" in sys.argv[1:] else build())
