#!/usr/bin/env python3
from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))

import review_spine

INSTRUMENTS = ("ax-review", "maintainability-review", "philosophy-review")

_BACKTICKED = re.compile(r"`([a-z][a-z-]{2,})`")
_BOLD_MODE = re.compile(r"\*\*`?([a-z][a-z-]{2,})`?\s*mode\*\*")

_JSON_MODE_VALUE = re.compile(r'"mode"\s*:\s*"([^"]*)"')

_MODE_VALUE_SPLIT = re.compile(r"[|/]")

_MODE_SHAPED = re.compile(r"[a-z][a-z-]{2,}")

_NOT_A_MODE = frozenset({
    "mode",
    "artifact-modes", "review-spine", "check-review-mode-vocab",
    "beacon-review-run", "application-map", "project-vision",
    "principles", "whole-target-artifact",
})


def _declared_modes(path: str) -> set:
    with open(path, encoding="utf-8") as f:
        text = f.read()
    found = set(_BOLD_MODE.findall(text))
    for line in text.splitlines():
        if "mode" not in line:
            continue
        found.update(_BACKTICKED.findall(line))
    for value in _JSON_MODE_VALUE.findall(text):
        for seg in _MODE_VALUE_SPLIT.split(value):
            seg = seg.strip().strip("()`'\"").strip()
            if _MODE_SHAPED.fullmatch(seg):
                found.add(seg)
    return {m for m in found if m not in _NOT_A_MODE}


def main() -> int:
    kernel = set(review_spine.ARTIFACT_MODES)
    if not kernel:
        print("[review-mode-vocab] NG: kernel の ARTIFACT_MODES が空 "
              "— 語彙の単一定義が消えている", file=sys.stderr)
        return 1

    bad = 0
    for name in INSTRUMENTS:
        path = os.path.join(ROOT, "skills", name, "SKILL.md")
        if not os.path.isfile(path):
            print(f"[review-mode-vocab] NG: {name} の SKILL.md が無い "
                  f"(instrument の一覧が実態とズレている)", file=sys.stderr)
            bad += 1
            continue
        declared = _declared_modes(path)
        unknown = sorted(declared - kernel)
        if unknown:
            print(f"[review-mode-vocab] NG: {name} が kernel に無い mode を"
                  f"名乗っています: {', '.join(unknown)}", file=sys.stderr)
            print(f"  kernel (lib/review_spine.py ARTIFACT_MODES): "
                  f"{', '.join(sorted(kernel))}", file=sys.stderr)
            print("  層をまたいで語彙を 2 回定義すると、片方だけ増えて黙ってズレます "
                  "(ms-119 e-4204: 実際に instrument が kernel に無い `full` を "
                  "書いており、kernel が自動設定する `whole-target` の指針が"
                  "どこにも無かった)。instrument は kernel の語を参照してください。",
                  file=sys.stderr)
            bad += 1

    if bad:
        return 1
    print(f"[review-mode-vocab] OK: instrument {len(INSTRUMENTS)} 件が名乗る mode は"
          f"すべて kernel の語彙 ({', '.join(sorted(kernel))}) の中です。")
    print("  **この緑は instrument の説明が正しいことを主張しません** — 語彙の"
          "集合が kernel の部分集合であることだけを見ています (網羅も中身も"
          "見ていない。詳細と限界は docstring)。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
