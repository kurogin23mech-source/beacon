from __future__ import annotations

import re

REQUIRED_HEADING = "次セッション最優先"

OPTIONAL_HEADINGS = ("次にやること",)

_HEADING_RE = re.compile(r"^(#{1,3})\s*(.+?)\s*$")

_FENCE_RE = re.compile(r"^\s*(```|~~~)")


def _heading_matches(title: str, wanted: str) -> bool:
    t = title.strip()
    if t == wanted:
        return True
    if not t.startswith(wanted):
        return False
    rest = t[len(wanted):]
    return bool(rest) and not rest[0].isalnum()


def _sections(text: str) -> "list[tuple[int, str, str]]":
    lines = (text or "").splitlines()
    fenced = False
    marks: list[tuple[int, int, str]] = []
    for i, ln in enumerate(lines):
        if _FENCE_RE.match(ln):
            fenced = not fenced
            continue
        if fenced:
            continue
        m = _HEADING_RE.match(ln)
        if m:
            marks.append((i, len(m.group(1)), m.group(2).strip()))

    out: list[tuple[int, str, str]] = []
    for idx, (line_no, level, title) in enumerate(marks):
        end = len(lines)
        for nxt_line, nxt_level, _t in marks[idx + 1:]:
            if nxt_level <= level:
                end = nxt_line
                break
        body = "\n".join(lines[line_no + 1:end]).strip("\n")
        out.append((level, title, body))
    return out


def extract_handoff(summary: str) -> dict:
    secs = _sections(summary)

    def _collect(wanted: str):
        bodies = [b for _lvl, t, b in secs if _heading_matches(t, wanted)]
        if not bodies:
            return None
        return {"heading": wanted, "body": "\n\n".join(bodies),
                "occurrences": len(bodies)}

    req = _collect(REQUIRED_HEADING)
    missing: list[str] = [] if req else [REQUIRED_HEADING]
    optional = [s for s in (_collect(h) for h in OPTIONAL_HEADINGS) if s]

    near_miss: list[str] = []
    if not req:
        near_miss = [t for _lvl, t, _b in secs
                     if REQUIRED_HEADING in t and not _heading_matches(
                         t, REQUIRED_HEADING)]
    return {"required": req, "optional": optional, "missing": missing,
            "near_miss": near_miss}


def format_handoff(entry: dict, extracted: dict) -> str:
    sid = entry.get("session_id", "?")
    when = entry.get("last_aggregated_at", "") or "?"
    lines = [f"前セッションの引き継ぎ ({sid} / {when}):", ""]
    req = extracted.get("required")
    if req:
        lines.append(f"## {req['heading']}")
        if req.get("occurrences", 1) > 1:
            lines.append(f"(この見出しは {req['occurrences']} 回現れたので、"
                         f"全部を順に並べています)")
        lines.append(req["body"])
    elif extracted.get("near_miss"):
        lines.append(f"⚠ 「{REQUIRED_HEADING}」の節を読めませんでした "
                     f"(書かれてはいますが、見出しの書式が想定と違います)。")
        for t in extracted["near_miss"]:
            lines.append(f"    実際の見出し: ## {t}")
        lines.append(f"  → 本文は `beacon session log show {sid}` で読めます。")
    else:
        for h in extracted.get("missing", []):
            lines.append(f"⚠ この引き継ぎに「{h}」節がありません "
                         f"(見出しの語も見当たりません —— 前セッションが"
                         f"書き残していない可能性が高いですが、"
                         f"`beacon session log show {sid}` で本文を確かめられます)。")
    for sec in extracted.get("optional", []):
        lines.append("")
        lines.append(f"## {sec['heading']}")
        lines.append(sec["body"])
    return "\n".join(lines)
