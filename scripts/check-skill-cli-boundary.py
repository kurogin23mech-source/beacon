#!/usr/bin/env python3
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SKILL_GLOBS = (
    "skills/*.md",
    "shared/skills/*/SKILL.md",
    "plugins/beacon/skills/*/SKILL.md",
)

GUIDANCE_GLOBS = (
    "lib/*.py",
    "bin/lib/*.sh",
    "scripts/*.py",
)

_INVOKE = re.compile(r'commands\.py["\']?\s+([a-z][a-z0-9_]*)\b')

ALLOWED: dict[str, str] = {}


_RUNS_IT = re.compile(r'python3?[^\n]{0,80}commands\.py')


def _python_guidance_strings(path: Path):
    source = path.read_text()
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError:
        for lineno, line in enumerate(source.splitlines(), 1):
            if not line.lstrip().startswith("#"):
                yield lineno, line
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield getattr(node, "lineno", 0), node.value


def _shell_guidance_lines(path: Path):
    for lineno, line in enumerate(path.read_text().splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        yield lineno, line


def find_violations(root: Path = ROOT):
    out = []
    for glob in SKILL_GLOBS:
        for path in sorted(root.glob(glob)):
            for lineno, line in enumerate(path.read_text().splitlines(), 1):
                for verb in _INVOKE.findall(line):
                    if verb in ALLOWED:
                        continue
                    out.append((str(path.relative_to(root)), lineno, verb))

    for glob in GUIDANCE_GLOBS:
        for path in sorted(root.glob(glob)):
            if path.resolve() == Path(__file__).resolve():
                continue
            reader = (_python_guidance_strings if path.suffix == ".py"
                      else _shell_guidance_lines)
            for lineno, text in reader(path):
                if not _RUNS_IT.search(text):
                    continue
                for verb in _INVOKE.findall(text):
                    if verb in ALLOWED:
                        continue
                    out.append((str(path.relative_to(root)), lineno, verb))
    return out


def main() -> int:
    violations = find_violations()
    if not violations:
        print("[skill-cli-boundary] OK: no Skill invokes lib/commands.py "
              "directly; every capability goes through the CLI.")
        return 0

    print("[skill-cli-boundary] Skill が CLI 境界を飛ばして lib/commands.py を"
          "直叩きしています:\n", file=sys.stderr)
    for path, lineno, verb in violations:
        print(f"  - {path}:{lineno}  → {verb}", file=sys.stderr)
    print(
        "\n直し方: その動詞を CLI に載せてから、Skill はその CLI を呼ぶ。\n"
        "  1. bin/lib/cmd_<noun>.sh に旗を解析する関数を足し、bin/beacon から呼ぶ\n"
        "  2. beacon_cli/dispatch.py にも同じ形を足す (Windows/pipx 経路)\n"
        "  3. lib/commands.py の _help_registry() に載せる (help の唯一の真値源)\n"
        "  4. README の CLI 表に行を足す (scripts/check-cli-help-drift.py が検査)\n"
        "  5. Skill の呼び出しを `beacon <名詞> <動詞>` に書き換える\n"
        "\n出典: CORE doc `architecture-tool-skill-separation` §2 / ms-160 e-5981",
        file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
