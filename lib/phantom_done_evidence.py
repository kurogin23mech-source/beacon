from __future__ import annotations

import re
from typing import Any


_STOP_TOKENS_EN = frozenset(
    {
        "the", "and", "for", "but", "not", "you", "are", "with", "this",
        "that", "from", "have", "has", "had", "was", "were", "will", "can",
        "may", "all", "any", "any", "such", "via", "use", "uses", "used",
        "using", "into", "onto", "out", "out_of", "off", "per",
        "fix", "add", "update", "remove", "change", "refactor", "test",
        "tests", "docs", "doc", "chore", "feat", "wip", "ci",
        "make", "made", "get", "got", "set", "run", "ran", "see", "saw",
    }
)

_STOP_TOKENS_JA = frozenset(
    {
        "こと", "もの", "ため", "よう", "とき", "そう", "それ", "これ", "あれ",
        "場合", "対応", "実装", "修正", "追加", "削除", "更新", "確認",
    }
)


def _tokenize(text: str) -> set[str]:
    if not text:
        return set()
    en_words = re.findall(r"[a-zA-Z][a-zA-Z_-]{2,}", text.lower())
    en_tokens = {w for w in en_words if w not in _STOP_TOKENS_EN}
    ja_text = re.sub(r"[a-zA-Z0-9_\s]+", " ", text)
    ja_chunks = re.split(r"[のをにはがでとからまでもへや、。・「」（）()【】\s]+", ja_text)
    ja_tokens = {c for c in ja_chunks if len(c) >= 2 and c not in _STOP_TOKENS_JA}
    return en_tokens | ja_tokens


_KEYWORD_FIELDS = ("description", "acceptance_criteria", "motivation", "behavior", "detail")


def extract_task_keywords(entry: dict) -> set[str]:
    if not isinstance(entry, dict):
        return set()
    parts: list[str] = []
    for field in _KEYWORD_FIELDS:
        v = entry.get(field)
        if isinstance(v, str) and v.strip():
            parts.append(v)
    if not parts:
        return set()
    return _tokenize(" ".join(parts))


DEFAULT_COMMIT_WINDOW = 10


def _iter_commit_entries(entries: list) -> list[dict]:
    out: list[dict] = []
    for e in entries or []:
        if not isinstance(e, dict):
            continue
        if e.get("type") == "commit":
            out.append(e)
        children = e.get("entries")
        if isinstance(children, list) and children:
            out.extend(_iter_commit_entries(children))
    return out


def collect_recent_commits(data: dict, *, limit: int = DEFAULT_COMMIT_WINDOW) -> list[dict]:
    if not isinstance(data, dict):
        return []
    import occupation
    rows: list[dict] = []
    for target_rec in occupation.iter_target_records(data):
        if not isinstance(target_rec, dict):
            continue
        target_id = target_rec.get("id", "")
        for c in _iter_commit_entries(target_rec.get("entries", [])):
            meta = c.get("meta", {}) or {}
            text = " ".join(
                [
                    str(c.get("description", "") or ""),
                    str(meta.get("message", "") or ""),
                ]
            ).strip()
            rows.append(
                {
                    "id": c.get("id", ""),
                    "text": text,
                    "created_at": c.get("created_at", "") or c.get("date", "") or "",
                    "target_id": target_id,
                    "hash": meta.get("hash", "") or "",
                }
            )
    rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
    return rows[:limit]


DEFAULT_OVERLAP_THRESHOLD = 0.3


def _id_matches_in_text(entry_id: str, text: str) -> bool:
    if not entry_id or not text:
        return False
    pattern = r"(?<![a-zA-Z0-9_-])" + re.escape(entry_id) + r"(?![a-zA-Z0-9_-])"
    return re.search(pattern, text) is not None


def evaluate_done_evidence(
    entry: dict,
    recent_commits: list[dict],
    *,
    threshold: float = DEFAULT_OVERLAP_THRESHOLD,
) -> dict:
    task_id = (entry.get("id", "") if isinstance(entry, dict) else "") or ""
    keywords = extract_task_keywords(entry)
    assessment: dict[str, Any] = {
        "task_id": task_id,
        "task_keywords": sorted(keywords),
        "matched_commits": [],
        "threshold": threshold,
        "window": len(recent_commits or []),
        "has_evidence": False,
        "match_type": "none",
    }

    if not keywords:
        assessment["match_type"] = "skip_no_keywords"
        assessment["has_evidence"] = True
        return assessment

    matches: list[dict] = []
    for c in recent_commits or []:
        text = c.get("text", "") or ""
        if not text:
            continue
        if task_id and _id_matches_in_text(task_id, text):
            matches.append(
                {
                    "id": c.get("id", ""),
                    "hash": c.get("hash", ""),
                    "score": 1.0,
                    "overlap": -1,
                    "by": "id_reference",
                }
            )
            continue
        commit_tokens = _tokenize(text)
        if not commit_tokens:
            continue
        overlap = len(keywords & commit_tokens)
        if overlap == 0:
            continue
        score = overlap / min(len(keywords), len(commit_tokens))
        if score >= threshold:
            matches.append(
                {
                    "id": c.get("id", ""),
                    "hash": c.get("hash", ""),
                    "score": round(score, 3),
                    "overlap": overlap,
                    "by": "keyword_overlap",
                }
            )

    if matches:
        matches.sort(
            key=lambda m: (0 if m["by"] == "id_reference" else 1, -m.get("score", 0.0))
        )
        assessment["matched_commits"] = matches
        assessment["has_evidence"] = True
        assessment["match_type"] = matches[0]["by"]
    else:
        assessment["match_type"] = "none"
        assessment["has_evidence"] = False
    return assessment


__all__ = [
    "DEFAULT_COMMIT_WINDOW",
    "DEFAULT_OVERLAP_THRESHOLD",
    "extract_task_keywords",
    "collect_recent_commits",
    "evaluate_done_evidence",
]
