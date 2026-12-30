#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO, "lib"))

import cli_surface

USAGE = "check-mandated-tools — a mandated tool must actually ship."

INSTRUCTION_FILES = ("CLAUDE.md", "AGENTS.md")

MANDATE_MARKERS = (
    "必ず", "禁止", "しない", "ならない", "must", "MUST", "Must",
    "never", "Never", "NEVER", "always", "Always", "ALWAYS", "required",
)

_SKILL_REF = re.compile(r"(?:(?<=^)|(?<=[\s`\"'(（「]))/([a-z][a-z0-9-]{2,})")

_CLI_REF = re.compile(r"beacon\s+([a-z][a-z0-9-]{1,})")

_NOT_A_SKILL = frozenset({
    "or", "and", "the", "a", "an", "etc", "json", "md", "py", "sh", "yaml",
    "pr", "ms", "ai", "ux", "ci", "cli", "api", "dm", "mcp",
})


def skill_exists(name: str, root: str = "") -> bool:
    base = root or _REPO
    canonical = os.path.join(base, "shared", "skills", name, "SKILL.md")
    legacy = os.path.join(base, "skills", f"{name}.md")
    return os.path.isfile(canonical) or os.path.isfile(legacy)


def cli_verb_exists(noun: str, verbs: set) -> bool:
    token = noun.replace("-", "_")
    return token in verbs or any(v.startswith(token + "_") for v in verbs)


def extract_mandates(text: str) -> dict:
    skills, cli = [], []
    for line in text.splitlines():
        if not any(marker in line for marker in MANDATE_MARKERS):
            continue
        for name in _SKILL_REF.findall(line):
            if name not in _NOT_A_SKILL and name not in skills:
                skills.append(name)
        for noun in _CLI_REF.findall(line):
            if noun not in cli:
                cli.append(noun)
    return {"skills": skills, "cli": cli}


def audit(repo: str = "") -> dict:
    root = repo or _REPO
    verbs = cli_surface.enumerate_cli_verbs(
        os.path.join(root, "lib", "commands.py"))
    missing, checked, scanned = [], 0, []
    for filename in INSTRUCTION_FILES:
        path = os.path.join(root, filename)
        if not os.path.isfile(path):
            continue
        scanned.append(filename)
        with open(path, encoding="utf-8") as fh:
            mandates = extract_mandates(fh.read())
        for name in mandates["skills"]:
            checked += 1
            if not skill_exists(name, root):
                missing.append({"file": filename, "kind": "skill",
                                "ref": f"/{name}"})
        for noun in mandates["cli"]:
            checked += 1
            if not cli_verb_exists(noun, verbs):
                missing.append({"file": filename, "kind": "cli",
                                "ref": f"beacon {noun}"})
    return {"scanned": scanned, "checked": checked, "missing": missing}


def main() -> int:
    ap = argparse.ArgumentParser(description=USAGE)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--repo", default="", help="repository root (default: this one)")
    args = ap.parse_args()

    result = audit(args.repo)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
        return 1 if result["missing"] else 0

    if result["missing"]:
        print("[mandated-tools] エージェント指示が必須と命じている道具が "
              "リポジトリに存在しません:")
        for row in result["missing"]:
            print(f"  - {row['file']}: {row['ref']} ({row['kind']}) が見つかりません")
        print("")
        print("  これは clean install した別マシンで「必須と命じられた道具が無い」"
              "状態になります (ms-180 e-7005 の実害)。")
        print("  Skill なら shared/skills/<name>/SKILL.md (+ skills/<name>.md) を"
              "追加し、CLI verb なら両フロントに配線してください。")
        print("  指示の側が間違っているなら、その行の必須表現を外してください。")
        return 1

    print(f"[mandated-tools] OK: {', '.join(result['scanned']) or '(none)'} が "
          f"必須と命じる道具 {result['checked']} 件はすべてリポジトリに存在します。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
