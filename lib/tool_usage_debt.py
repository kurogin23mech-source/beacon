from __future__ import annotations

import json
import os
from typing import Optional

DEBT_FILENAME = "tool-unregistered.json"

MAX_ROWS = 500


REASON_UNREGISTERED = "unregistered"
REASON_UNDECIDED = "undecided"
REASON_WRITE_FAILED = "write-failed"
REASONS = (REASON_UNREGISTERED, REASON_UNDECIDED, REASON_WRITE_FAILED)


REASON_DISPLAY = {
    REASON_UNREGISTERED: {
        "label": "台帳に無い",
        "action": "`beacon tool add <道具名> ...` で登録して閉じる",
    },
    REASON_UNDECIDED: {
        "label": "記録先が未判断",
        "action": "台帳に在るが記録するかを誰も判断していない。"
                  "`--record <recorder>` か `--no-record \"<理由>\"` で閉じる",
    },
    REASON_WRITE_FAILED: {
        "label": "記録すると決めたのに書けなかった",
        "action": "台帳の約束が破れた分。原因を見てください",
    },
}


def debt_path(beacon_dir: str) -> str:
    return os.path.join(str(beacon_dir), DEBT_FILENAME)


def load_debt(path: str) -> list:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return []
    rows = data.get("unregistered") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    clean = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("name"):
            continue
        if row.get("reason") not in REASONS:
            row = dict(row, reason=REASON_UNREGISTERED)
        clean.append(row)
    clean.sort(key=lambda r: str(r.get("last_seen") or ""), reverse=True)
    return clean


def debt_by_reason(rows: list, reason: str) -> list:
    return [r for r in rows if r.get("reason") == reason]


def record_no_record_use(path: str, name: str, *, reason: str,
                         at: str = "", detail: str = "") -> Optional[dict]:
    tool = str(name or "").strip()
    if not tool or reason not in REASONS:
        return None
    try:
        rows = load_debt(path)
        by_name = {str(r.get("name")): r for r in rows}
        row = by_name.get(tool)
        if row is None:
            row = {"name": tool, "reason": reason, "count": 0,
                   "first_seen": at, "last_seen": at}
            rows.append(row)
        row["reason"] = reason
        if detail:
            row["detail"] = detail
        elif "detail" in row:
            del row["detail"]
        row["count"] = int(row.get("count") or 0) + 1
        row["last_seen"] = at or row.get("last_seen") or ""
        if not row.get("first_seen"):
            row["first_seen"] = row["last_seen"]
        rows.sort(key=lambda r: str(r.get("last_seen") or ""), reverse=True)
        _write(path, rows[:MAX_ROWS])
        return row
    except Exception:
        return None


def clear_debt(path: str) -> int:
    rows = load_debt(path)
    try:
        _write(path, [])
    except Exception:
        return 0
    return len(rows)


def _write(path: str, rows: list) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"unregistered": rows}, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def record_unregistered(path: str, name: str, at: str = "") -> Optional[dict]:
    return record_no_record_use(path, name, reason=REASON_UNREGISTERED, at=at)


__all__ = ["DEBT_FILENAME", "MAX_ROWS", "REASON_UNREGISTERED",
           "REASON_UNDECIDED", "REASON_WRITE_FAILED", "REASONS",
           "REASON_DISPLAY", "debt_path", "load_debt",
           "debt_by_reason", "record_no_record_use", "record_unregistered",
           "clear_debt"]
