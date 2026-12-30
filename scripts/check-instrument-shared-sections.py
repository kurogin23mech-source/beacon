#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SHARED_SECTIONS = (
    ("### `external_references` の全貌マップ (application-map) にどこまで依れるか (ms-119 e-4204)",
     ("ax-review", "maintainability-review", "philosophy-review")),
)


def _instrument_path(name: str) -> str:
    return os.path.join(ROOT, "skills", name, "SKILL.md")


def extract_section(text: str, heading: str):
    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if line.rstrip() == heading:
            start = i
            break
    if start is None:
        return None
    end = len(lines)
    for j in range(start + 1, len(lines)):
        stripped = lines[j]
        if stripped.startswith("#") and not stripped.startswith("####"):
            end = j
            break
    return "\n".join(lines[start:end]).rstrip() + "\n"


def main() -> int:
    bad = 0
    for heading, instruments in SHARED_SECTIONS:
        seen = {}
        missing = []
        for name in instruments:
            path = _instrument_path(name)
            try:
                with open(path, encoding="utf-8") as f:
                    text = f.read()
            except OSError:
                print(f"[instrument-shared-sections] NG: {name} の SKILL.md が "
                      f"読めません ({path})", file=sys.stderr)
                bad += 1
                continue
            section = extract_section(text, heading)
            if section is None:
                missing.append(name)
                continue
            digest = hashlib.sha256(section.encode("utf-8")).hexdigest()
            seen.setdefault(digest, []).append(name)

        if missing:
            print(f"[instrument-shared-sections] NG: 次の instrument に節が "
                  f"在りません: {', '.join(missing)}", file=sys.stderr)
            print(f"  見出し: {heading}", file=sys.stderr)
            print("  片方だけ節を消して「揃った」ことにはできません —— judge は "
                  "instrument を単体で渡されるので、消えた側は規則を知らないまま "
                  "判定します。", file=sys.stderr)
            bad += 1

        if len(seen) > 1:
            print(f"[instrument-shared-sections] NG: 逐語共有の節がズレています",
                  file=sys.stderr)
            print(f"  見出し: {heading}", file=sys.stderr)
            for digest, names in sorted(seen.items(),
                                        key=lambda kv: -len(kv[1])):
                print(f"    {digest[:12]}  {', '.join(sorted(names))}",
                      file=sys.stderr)
            print("  instrument は文脈ゼロの judge に単体で渡されるので、本文を "
                  "共有ファイルへ移して参照にする直し方は採れません (参照を辿らない "
                  "judge が規則を黙って失う)。**揃えて** ください。", file=sys.stderr)
            bad += 1

    if bad:
        return 1

    total = sum(len(i) for _h, i in SHARED_SECTIONS)
    print(f"[instrument-shared-sections] OK: 逐語共有の節 "
          f"{len(SHARED_SECTIONS)} 件が、述べた instrument "
          f"({total} 箇所) すべてで一致しています。")
    print("  **この緑は節の中身が正しいことを主張しません** — 台帳に挙げた節が "
          "byte-identical かだけを見ています (挙げていない節は見ていない。"
          "詳細と限界は docstring)。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
