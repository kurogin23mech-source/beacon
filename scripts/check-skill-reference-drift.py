#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

USAGE = "Every Skill a producer names must exist on disk."

REPO = Path(__file__).resolve().parent.parent

SKILL_LOCATIONS = (
    "skills/{name}.md",
    "shared/skills/{name}/SKILL.md",
    "plugins/beacon/skills/{name}/SKILL.md",
)

SCAN_DIRS = (
    "bin", "lib", "server", "channel", "scripts", "beacon_cli", "desktop",
    "skills", "shared", "plugins",
)
SCAN_SUFFIXES = (".py", ".sh", ".mjs", ".js", ".md", ".html", ".yaml")

EXCLUDE_PARTS = {".git", ".trash", ".archive", "tests", "mocks", "mockups", "node_modules"}
EXCLUDE_NAMES = {"CHANGELOG.md", "check-skill-reference-drift.py"}

KNOWN_PROSE_REFERENCES = {
    ("skills/beacon-dm-send.md", "beacon-dm-reply"):
        "prose/history: migration note recording that beacon-dm-reply was "
        "folded into this Skill on 2026-06-10",
    ("skills/beacon-dm-send.md", "beacon-bus-budget"):
        "prose/planned: listed as 将来 in the text; budget is CLI-only today",
    ("shared/skills/beacon-dm-send/SKILL.md", "beacon-dm-reply"):
        "prose/history: migration note recording that beacon-dm-reply was "
        "folded into this Skill on 2026-06-10",
    ("shared/skills/beacon-dm-send/SKILL.md", "beacon-bus-budget"):
        "prose/planned: listed as 将来 in the text; budget is CLI-only today",
    ("plugins/beacon/skills/beacon-dm-send/SKILL.md", "beacon-dm-reply"):
        "prose/history: migration note recording that beacon-dm-reply was "
        "folded into this Skill on 2026-06-10",
    ("plugins/beacon/skills/beacon-dm-send/SKILL.md", "beacon-bus-budget"):
        "prose/planned: listed as 将来 in the text; budget is CLI-only today",
}


REF_RE = re.compile(
    r"(?:(?<=^)|(?<=[\s`'\"(\[*=,:]))"
    r"/(beacon-[a-z0-9]+(?:-[a-z0-9]+)*)"
    r"(?![A-Za-z0-9_-])"
    r"(?!\.[A-Za-z])"
    r"(?!/)"
)

MARKDOWN_LINK_RE = re.compile(r"\]\(\s*/(beacon-[a-z0-9][a-z0-9-]*)")

TOOLCALL_RE = re.compile(
    r"""skill\s*[=:]\s*["']?/?(beacon-[a-z0-9][a-z0-9-]*)""", re.IGNORECASE)

BARE_RE = re.compile(
    r"(?:(?<=^)|(?<=[\s`'\"(\[*=,:]))"
    r"(beacon-[a-z0-9]+(?:-[a-z0-9]+){1,})"
    r"(?![A-Za-z0-9_-])(?!\.[A-Za-z])(?!/)"
)
IMPERATIVE_RE = re.compile(
    r"(launch|invoke|invoking|起動|呼び出|即時|MUST)", re.IGNORECASE)

ALLOWLIST_ROW_RE = re.compile(r'^\s*\("[^"]+",\s*"beacon-[a-z0-9-]+"\):')

PLACEHOLDER_NAMES = {"beacon-xxx", "beacon-foo", "beacon-name", "beacon-skill",
                     "beacon-x", "beacon-y"}


def _is_family_prose(name: str) -> bool:
    return name.endswith("-") or "*" in name or name in PLACEHOLDER_NAMES


def _skill_own_files(skill: str) -> set:
    own = {loc.format(name=skill) for loc in SKILL_LOCATIONS}
    own |= {str(q.relative_to(REPO))
            for q in REPO.glob(f"shared/skills/{skill}/**/*")
            if q.is_file()}
    own |= {str(q.relative_to(REPO))
            for q in REPO.glob(f"plugins/beacon/skills/{skill}/**/*")
            if q.is_file()}
    return own


def _declared_trigger_aliases() -> dict:
    sys.path.insert(0, str(REPO / "lib"))
    try:
        from commands_shared import _parse_frontmatter
    except Exception:
        return {}

    registry: dict = {}

    def _add(skill: str, raw) -> None:
        if not isinstance(raw, list):
            return
        for item in raw:
            name = str(item).strip().strip('"').strip("'").lstrip("/")
            if not name.startswith("beacon-"):
                continue
            registry.setdefault(name, set()).update(_skill_own_files(skill))

    for loc in SKILL_LOCATIONS:
        for path in REPO.glob(loc.format(name="*")):
            skill = (path.stem if path.name.endswith(".md") and path.parent.name == "skills"
                     else path.parent.name)
            try:
                meta, _ = _parse_frontmatter(path.read_text(encoding="utf-8", errors="ignore"))
            except OSError:
                continue
            _add(skill, meta.get("triggers"))

    for path in REPO.glob("shared/skills/*/clients/*.yaml"):
        skill = path.parent.parent.name
        try:
            body = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        meta, _ = _parse_frontmatter("---\n" + body.rstrip() + "\n---\n")
        _add(skill, meta.get("triggers"))

    return registry


_ALIAS_CACHE: "dict | None" = None


def _aliases() -> dict:
    global _ALIAS_CACHE
    if _ALIAS_CACHE is None:
        _ALIAS_CACHE = _declared_trigger_aliases()
    return _ALIAS_CACHE


def skill_exists(name: str) -> bool:
    return any((REPO / loc.format(name=name)).exists() for loc in SKILL_LOCATIONS)


def resolve(name: str, referencing_file: str) -> str:
    if skill_exists(name):
        return "skill"
    owners = _aliases().get(name)
    if owners is None:
        return "dangling"
    return "alias" if referencing_file in owners else "alias-out-of-scope"


def iter_production_files():
    for d in SCAN_DIRS:
        base = REPO / d
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix not in SCAN_SUFFIXES:
                continue
            if path.name in EXCLUDE_NAMES:
                continue
            if EXCLUDE_PARTS & set(path.relative_to(REPO).parts):
                continue
            yield path


def _references_in_line(line: str):
    seen = set()
    link_targets = {(m.start(1), m.group(1)) for m in MARKDOWN_LINK_RE.finditer(line)}
    for m in REF_RE.finditer(line):
        if (m.start(1), m.group(1)) in link_targets:
            continue
        if (m.group(1), "slash") not in seen:
            seen.add((m.group(1), "slash"))
            yield m.group(1), "slash"
    for m in TOOLCALL_RE.finditer(line):
        if (m.group(1), "tool-call") not in seen:
            seen.add((m.group(1), "tool-call"))
            yield m.group(1), "tool-call"
    if IMPERATIVE_RE.search(line) and not ALLOWLIST_ROW_RE.match(line):
        for m in BARE_RE.finditer(line):
            if (m.group(1), "bare-imperative") not in seen:
                seen.add((m.group(1), "bare-imperative"))
                yield m.group(1), "bare-imperative"


def collect(repo_relative_only: bool = True) -> dict:
    dangling: list[dict] = []
    out_of_scope: list[dict] = []
    allowed_seen = set()
    scanned = 0
    references = 0
    for path in iter_production_files():
        scanned += 1
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if "beacon-" not in text:
            continue
        rel = str(path.relative_to(REPO)) if repo_relative_only else str(path)
        for lineno, line in enumerate(text.splitlines(), start=1):
            for name, shape in _references_in_line(line):
                if _is_family_prose(name):
                    continue
                references += 1
                verdict = resolve(name, rel)
                if verdict == "skill" or verdict == "alias":
                    continue
                key = (rel, name)
                if key in KNOWN_PROSE_REFERENCES:
                    allowed_seen.add(key)
                    continue
                row = {
                    "file": rel,
                    "line": lineno,
                    "skill": name,
                    "shape": shape,
                    "text": line.strip()[:160],
                }
                if verdict == "alias-out-of-scope":
                    row["declared_by"] = sorted(
                        {o.split("/")[-1].replace(".md", "")
                         for o in _aliases().get(name, set())
                         if o.startswith("skills/")})
                    out_of_scope.append(row)
                else:
                    dangling.append(row)
    stale = []
    for (f, sk) in sorted(KNOWN_PROSE_REFERENCES):
        if (f, sk) not in allowed_seen:
            stale.append({"file": f, "skill": sk,
                          "reason": KNOWN_PROSE_REFERENCES[(f, sk)]})
    return {
        "ok": not dangling and not out_of_scope and not stale,
        "dangling": dangling,
        "alias_out_of_scope": out_of_scope,
        "stale_allowlist": stale,
        "allowlisted": len(allowed_seen),
        "scanned_files": scanned,
        "references": references,
        "aliases_known": len(_aliases()),
    }


def render(report: dict) -> str:
    if report["ok"]:
        return (
            "[skill-reference-drift] OK: every reference checked resolves to a "
            "Skill file, or to an alias declared by the very Skill whose files "
            "contain the reference.\n"
            f"  checked {report['references']} references across "
            f"{report['scanned_files']} files "
            f"({report['aliases_known']} declared aliases, "
            f"{report['allowlisted']} allowlisted prose rows all still matching).\n"
            "  shapes checked: `/beacon-<name>` slash commands; "
            "`skill=`/`skill:` tool calls; bare `beacon-<name>` ON A LINE WITH "
            "AN IMPERATIVE (launch / invoke / 起動 / 呼び出 / 即時 / MUST).\n"
            "  NOT checked: a bare name in prose with no imperative on the line; "
            "any spelling in " + "/".join(x for x in SCAN_SUFFIXES) + " files "
            "outside " + " ".join(d + "/" for d in SCAN_DIRS) + "; and tests/, "
            "CHANGELOG.md, mocks/, mockups/, this script itself (excluded on "
            "purpose — see EXCLUDE_NAMES)."
        )
    lines = ["[skill-reference-drift] Drift detected:", ""]
    if report["dangling"]:
        lines.append("  Production code names Skills that do not exist:")
        lines.append("")
        for d in report["dangling"]:
            lines.append(f"  {d['file']}:{d['line']}  ->  /{d['skill']}")
            lines.append(f"      {d['text']}")
        lines.append("")
    if report.get("alias_out_of_scope"):
        lines.append("  An alias is used outside the Skill that declared it:")
        lines.append("")
        for d in report["alias_out_of_scope"]:
            owner = ", ".join(d.get("declared_by") or []) or "(unknown)"
            lines.append(f"  {d['file']}:{d['line']}  ->  {d['skill']}"
                         f"   [{d['shape']}, declared by {owner}]")
            lines.append(f"      {d['text']}")
        lines.append("")
        lines.append("  An alias answers for its OWN Skill's files only. A flat,")
        lines.append("  global alias namespace meant one line added to any")
        lines.append("  unrelated Skill silently excused a dangling reference")
        lines.append("  anywhere in the repo — so either name the Skill itself")
        lines.append("  here, or declare this alias on the Skill that owns it.")
        lines.append("")
    if report.get("stale_allowlist"):
        lines.append("  KNOWN_PROSE_REFERENCES rows that no longer match anything")
        lines.append("  (= the reference they excused is gone; drop the row, or it")
        lines.append("   will silently excuse the NEXT one):")
        lines.append("")
        for s in report["stale_allowlist"]:
            lines.append(f"  {s['file']}  ->  /{s['skill']}")
            lines.append(f"      was: {s['reason']}")
        lines.append("")
    lines += [
        "",
        "  Each of these puts a slash command in front of a human or an AI that",
        "  cannot resolve. Fix it one of two ways:",
        "    * restore the Skill (skills/<name>.md + the shared/ and plugins/ copies), or",
        "    * stop naming it — if the instruction is gone, remove the instruction",
        "      and keep only the disclosure. The shape: say what happened and why",
        "      it is inert, and hand the reader NO command to run. (The shape is",
        "      spelled out here rather than pointed at a function: the example this",
        "      text used to name was itself deleted, and a fix instruction that",
        "      cites a symbol goes stale exactly when it is needed.)",
        "",
        "  tests/, CHANGELOG.md, mocks/ and mockups/ are excluded on purpose:",
        "  they pin or record past behaviour and must keep old names.",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=USAGE)
    ap.add_argument("--strict", action="store_true",
                    help="exit 1 on findings (CI gate)")
    ap.add_argument("--json", action="store_true",
                    help="emit the machine-readable report")
    args = ap.parse_args()

    report = collect()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render(report))
    if report["ok"]:
        return 0
    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
