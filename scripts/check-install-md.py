#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

USAGE = "INSTALL.md static validator for Beacon."

ROOT = Path(__file__).resolve().parent.parent
INSTALL_MD = ROOT / "INSTALL.md"


RULES = [
    {
        "name": "gcloud run deploy",
        "match": re.compile(r"\bgcloud\s+run\s+deploy\b"),
        "forbid": ["--build-arg"],
        "require_any": [("--set-build-env-vars", "--substitutions", "--no-source")],
        "why": (
            "gcloud run deploy does not accept `--build-arg` (Docker CLI flag). "
            "Use `--set-build-env-vars=KEY=VALUE` to pass build-time env vars."
        ),
    },
    {
        "name": "brew install",
        "match": re.compile(r"\bbrew\s+install\b"),
        "forbid": [],
        "require_any": [],
        "why": "",
        "needs_positional": True,
    },
    {
        "name": "pipx install",
        "match": re.compile(r"\bpipx\s+install\b"),
        "forbid": [],
        "require_any": [],
        "why": "",
        "needs_positional": True,
    },
]


_FENCE_RE = re.compile(r"^```(bash|sh|shell|console)\b", re.MULTILINE)
_END_FENCE_RE = re.compile(r"^```\s*$", re.MULTILINE)


def _extract_code_blocks(text: str) -> list[tuple[int, str]]:
    blocks: list[tuple[int, str]] = []
    pos = 0
    while True:
        m = _FENCE_RE.search(text, pos)
        if not m:
            break
        line_no = text.count("\n", 0, m.start()) + 1
        body_start = text.find("\n", m.end()) + 1
        end = _END_FENCE_RE.search(text, body_start)
        if not end:
            break
        body = text[body_start: end.start()]
        blocks.append((line_no, body))
        pos = end.end()
    return blocks


def _normalise_continuations(block: str) -> list[str]:
    out: list[str] = []
    buf: list[str] = []
    for raw in block.splitlines():
        line = raw.rstrip()
        stripped = line.lstrip()
        if stripped.startswith("$ "):
            stripped = stripped[2:]
        if not stripped:
            if buf:
                out.append(" ".join(buf).strip())
                buf = []
            continue
        if stripped.startswith("#"):
            if buf:
                out.append(" ".join(buf).strip())
                buf = []
            continue
        if line.endswith("\\"):
            buf.append(line[:-1].strip())
        else:
            buf.append(stripped)
            out.append(" ".join(buf).strip())
            buf = []
    if buf:
        out.append(" ".join(buf).strip())
    return [c for c in out if c]


def _extract_flags(cmd: str) -> list[str]:
    flags: list[str] = []
    for tok in cmd.split():
        if tok.startswith("--"):
            flag = tok.split("=", 1)[0]
            flags.append(flag)
    return flags


def _has_positional(cmd: str, verb_match: re.Match[str]) -> bool:
    tail = cmd[verb_match.end():].split()
    for tok in tail:
        if tok.startswith("-"):
            continue
        return True
    return False


def collect_findings(path: Path = INSTALL_MD) -> dict:
    if not path.exists():
        return {
            "ok": False,
            "missing": True,
            "findings": [],
            "checked_commands": 0,
        }
    text = path.read_text(encoding="utf-8")
    blocks = _extract_code_blocks(text)
    findings: list[dict] = []
    total_cmds = 0

    for start_line, body in blocks:
        cmds = _normalise_continuations(body)
        for cmd in cmds:
            total_cmds += 1
            for rule in RULES:
                m = rule["match"].search(cmd)
                if not m:
                    continue
                flags = _extract_flags(cmd)
                for bad in rule.get("forbid", []):
                    if bad in flags:
                        findings.append({
                            "rule": rule["name"],
                            "kind": "forbidden_flag",
                            "flag": bad,
                            "command": cmd[:200],
                            "near_line": start_line,
                            "why": rule.get("why", ""),
                        })
                for req_group in rule.get("require_any", []):
                    if isinstance(req_group, str):
                        req_group = (req_group,)
                    if req_group and not any(r in flags for r in req_group):
                        findings.append({
                            "rule": rule["name"],
                            "kind": "missing_required_flag",
                            "flag": " | ".join(req_group),
                            "command": cmd[:200],
                            "near_line": start_line,
                            "why": rule.get("why", ""),
                        })
                if rule.get("needs_positional") and not _has_positional(cmd, m):
                    findings.append({
                        "rule": rule["name"],
                        "kind": "missing_positional",
                        "flag": "",
                        "command": cmd[:200],
                        "near_line": start_line,
                        "why": "Command requires a package name as a positional argument.",
                    })

    return {
        "ok": not findings,
        "missing": False,
        "findings": findings,
        "checked_commands": total_cmds,
    }


def _format_text(report: dict) -> str:
    if report.get("missing"):
        return "[install-md] ERROR: INSTALL.md not found.\n"
    if report["ok"]:
        return f"[install-md] OK: {report['checked_commands']} command(s) scanned, no issues.\n"
    lines = [
        "[install-md] Issues found in INSTALL.md command examples:",
        "",
    ]
    for f in report["findings"]:
        lines.append(f"  ~ line {f['near_line']}  [{f['rule']}] {f['kind']}: {f.get('flag','')}")
        lines.append(f"      cmd: {f['command']}")
        if f.get("why"):
            lines.append(f"      why: {f['why']}")
    lines.append("")
    lines.append("Rules live in scripts/check-install-md.py.")
    lines.append("This guard is part of ms-10 e-722 (doc & skill auto-sync).")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=USAGE)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--install-md", default=str(INSTALL_MD))
    args = parser.parse_args(argv)

    report = collect_findings(path=Path(args.install_md))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        sys.stdout.write(_format_text(report))

    if report.get("missing"):
        return 2
    if report["ok"]:
        return 0
    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
