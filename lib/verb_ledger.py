from __future__ import annotations

from typing import Optional

import cli_surface


CLASSES = {
    "Q": "参照系 (read-only query)",
    "R": "報告系 (ledger append — report primitive target)",
    "B": "バックエンド操作系 (machinery — server-owned)",
    "C": "クライアント操作系 (human / outward / local)",
}


from verb_ledger_data import VERB_LEDGER


def _check_class(cls: str) -> str:
    c = (cls or "").strip()
    if c not in CLASSES:
        raise ValueError(
            f"未知の class '{cls}' です (有効: {' / '.join(CLASSES)})")
    return c


def _copy_entry(entry: dict) -> dict:
    out = dict(entry)
    out["secondary"] = list(entry.get("secondary", []))
    return out


def classify(verb_key: str) -> Optional[dict]:
    entry = VERB_LEDGER.get((verb_key or "").strip())
    return _copy_entry(entry) if entry is not None else None


def verbs_in_class(cls: str) -> list:
    c = _check_class(cls)
    return sorted(k for k, v in VERB_LEDGER.items() if v.get("cls") == c)


def verbs_involving(cls: str) -> list:
    c = _check_class(cls)
    return sorted(k for k, v in VERB_LEDGER.items()
                  if v.get("cls") == c or c in (v.get("secondary") or []))


def fusion_seams() -> list:
    out = []
    for verb in sorted(VERB_LEDGER):
        entry = VERB_LEDGER[verb]
        if entry.get("secondary"):
            out.append({
                "verb": verb,
                "cls": entry.get("cls", ""),
                "secondary": list(entry.get("secondary", [])),
                "note": entry.get("note", ""),
            })
    return out


def summary() -> dict:
    per_class = {c: 0 for c in CLASSES}
    fused = post_memo = 0
    for v in VERB_LEDGER.values():
        per_class[v.get("cls", "")] = per_class.get(v.get("cls", ""), 0) + 1
        if v.get("secondary"):
            fused += 1
        if (v.get("note") or "").startswith("[post-memo]"):
            post_memo += 1
    return {
        "total": len(VERB_LEDGER),
        "per_class": per_class,
        "fused": fused,
        "post_memo": post_memo,
    }


def enumerate_live_verbs(commands_path: str = "") -> set:
    return cli_surface.enumerate_cli_verbs(commands_path)


def reconcile(live: Optional[set] = None) -> dict:
    live = enumerate_live_verbs() if live is None else live
    ledger = set(VERB_LEDGER)
    return {
        "unclassified": sorted(live - ledger),
        "stale": sorted(ledger - live),
    }
