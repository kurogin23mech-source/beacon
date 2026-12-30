from __future__ import annotations

import re

import deliverable_changelog as _dc
import occupation as _occ


_DEV_CATEGORY_HEADINGS = {
    "feature-map": "機能 — 何ができるか",
}

_WEDGE_TAG_RE = re.compile(r"^(" + "|".join(_dc.WEDGE_SURFACE_TYPES) + r"):")


def _entry_wedges(entry: dict) -> list:
    return [t for t in (entry.get("tags") or [])
            if isinstance(t, str) and _WEDGE_TAG_RE.match(t)]


def _entry_area(entry: dict) -> str:
    for t in (entry.get("tags") or []):
        if isinstance(t, str) and t.startswith(_dc.AREA_TAG_PREFIX):
            return t[len(_dc.AREA_TAG_PREFIX):].strip()
    return ""


def _is_auto_completion(entry: dict) -> bool:
    return _dc.AUTO_COMPLETION_TAG in (entry.get("tags") or [])


def summarize_map(data: dict) -> dict:
    active = _dc.active_deliverables(data)
    order: list = []
    buckets: dict = {}
    for entry in active:
        cat = entry.get("category") or ""
        if cat not in buckets:
            buckets[cat] = []
            order.append(cat)
        buckets[cat].append(entry)
    return {
        "profession": _occ.resolve_profession(data),
        "categories": [
            {"category": cat, "count": len(buckets[cat]), "entries": buckets[cat]}
            for cat in order
        ],
        "total": len(active),
    }


def render_map(data: dict, *, profession: str | None = None) -> str:
    summary = summarize_map(data)
    prof = (profession or summary["profession"] or "dev").strip().lower()
    if prof == "dev":
        return _render_dev(summary)
    return _render_generic(summary, prof)


def _render_dev(summary: dict) -> str:
    lines = ["# アプリケーション全貌マップ（deliverable-changelog 導出）", ""]
    if summary["total"] == 0:
        lines.append("_(まだ記録された成果がありません — milestone を完遂すると"
                     "ここに積み上がります)_")
        return "\n".join(lines)
    completions: list = []
    current_area = None
    for group in summary["categories"]:
        surface = [e for e in group["entries"] if not _is_auto_completion(e)]
        completions.extend(e for e in group["entries"] if _is_auto_completion(e))
        if not surface:
            continue
        area = _entry_area(surface[0])
        if area != current_area:
            current_area = area
            if area:
                lines.append(f"## {area}")
                lines.append("")
        heading = _DEV_CATEGORY_HEADINGS.get(group["category"], group["category"])
        lines.append(f"### {heading}" if current_area else f"## {heading}")
        for e in surface:
            summary_text = e.get("summary") or e.get("title") or ""
            ref = e.get("ref") or ""
            ref_str = f" `→ {ref}`" if ref else ""
            wedges = _entry_wedges(e)
            wedge_str = ("  " + " ".join(f"`{w}`" for w in wedges)) if wedges else ""
            lines.append(f"- {summary_text}{ref_str}{wedge_str}")
        lines.append("")
    if completions:
        lines.append("## 🔧 未 index 化の完遂（`beacon deliverable add` で surface 化）")
        for e in completions:
            src = (e.get("source") or {}).get("target_id") or ""
            tag = f" ({src})" if src else ""
            lines.append(f"- {e.get('summary') or e.get('title') or ''}{tag}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _render_generic(summary: dict, profession: str) -> str:
    lines = [f"# 現在地マップ（{profession} / 汎用 render）", ""]
    if summary["total"] == 0:
        lines.append("_(まだ記録された成果がありません)_")
        return "\n".join(lines)
    for group in summary["categories"]:
        lines.append(f"## {group['category']} ({group['count']})")
        for e in group["entries"]:
            lines.append(f"- {e.get('title') or ''}: {e.get('summary') or ''}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
