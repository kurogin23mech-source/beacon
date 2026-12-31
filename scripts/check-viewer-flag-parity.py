#!/usr/bin/env python3
from __future__ import annotations

import ast
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
GO_MAIN = ROOT / "viewer" / "main.go"
PY_VIEW = ROOT / "lib" / "cmd_view.py"

_GO_FLAG = re.compile(r'\bflag\.(?:String|Int|Bool|Duration|Float64)\(\s*"([^"]+)"')


def go_flags(source: str) -> set[str]:
    names: set[str] = set()
    for line in source.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("//"):
            continue
        names.update(_GO_FLAG.findall(line))
    return names


def python_passed_flags(source: str) -> set[str]:
    tree = ast.parse(source)
    fn = next((n for n in ast.walk(tree)
               if isinstance(n, ast.FunctionDef) and n.name == "viewer_argv"), None)
    if fn is None:
        raise SystemExit(
            "Error: lib/cmd_view.py に viewer_argv が見つかりません。"
            "旗の写像の持ち主が変わったなら、このガードの見る先も直してください")
    names: set[str] = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value.startswith("--"):
                names.add(node.value[2:])
    return names


def main() -> int:
    go = go_flags(GO_MAIN.read_text(encoding="utf-8"))
    passed = python_passed_flags(PY_VIEW.read_text(encoding="utf-8"))
    if not go:
        print("Error: viewer/main.go から旗を 1 つも読めませんでした "
              "(定義の書き方が変わった?)。このガードが空回りしています",
              file=sys.stderr)
        return 2
    missing = sorted(passed - go)
    if missing:
        print("[viewer-flag-parity] `beacon view` が渡す旗が Go 側にありません:",
              file=sys.stderr)
        for name in missing:
            print(f"  --{name}  (lib/cmd_view.py の viewer_argv が渡すが "
                  f"viewer/main.go に flag 定義が無い)", file=sys.stderr)
        print(file=sys.stderr)
        print("  このままだと `beacon view` は Go の parse error で落ちます。",
              file=sys.stderr)
        print("  go test / pytest には出ないので、ここで止めています。",
              file=sys.stderr)
        return 1
    print(f"[viewer-flag-parity] OK: `beacon view` が渡す旗 {len(passed)} 件は"
          f"すべて Go 側 ({len(go)} 件) に実在します "
          f"(渡す: {', '.join('--' + n for n in sorted(passed))})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
