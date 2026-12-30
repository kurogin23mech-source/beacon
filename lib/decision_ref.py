import json
import os
import re
import time
from typing import Optional

IMPLEMENTATION_REASON = "implementation-reason"
FILE_TAG = "file:"
SHORT_LENGTH = 8
_MIN_PREFIX = 6
_READ_LIMIT = 5000
_CACHE_NAME = "implementation-reasons.json"
_CACHE_SECONDS = 600


def short_ref(decision_id: str) -> str:
    return f"dec-{str(decision_id).removeprefix('dec-')[:SHORT_LENGTH]}"


def test_name(decision_id: str) -> str:
    return "test_" + short_ref(decision_id).replace("-", "_") + "_"


def parse_ref(text: str) -> str:
    found = re.search(r"(?:^|[^0-9a-z])dec[-_]([0-9a-f]+)", str(text).strip().lower())
    digits = found.group(1) if found else str(text).strip().lower()
    if not re.fullmatch(r"[0-9a-f]+", digits) or len(digits) < _MIN_PREFIX:
        raise ValueError(f"決定の ID に見えません: {text!r} (例: dec-1a2b3c4d、test_dec_1a2b3c4d_…)")
    return digits


def find(rows: list, ref: str) -> list:
    digits = parse_ref(ref)
    return [r for r in rows if str(r.get("decision_id") or "").removeprefix("dec-").startswith(digits)]


def normalize_path(path: str, root: str) -> str:
    absolute = os.path.realpath(path if os.path.isabs(path) else os.path.join(os.getcwd(), path))
    relative = os.path.relpath(absolute, os.path.realpath(root))
    if relative.startswith(".."):
        raise ValueError(f"プロジェクトの外のファイルです: {path}")
    return relative.replace(os.sep, "/")


def for_file(rows: list, path: str) -> list:
    return [r for r in rows if FILE_TAG + path in (r.get("evidence") or [])]


def fetch(client, project_id: str, *, kind: str = "") -> list:
    result = client.list_decisions(project_id, kind=kind, limit=_READ_LIMIT)
    return result.get("decisions") or []


def describe(row: dict) -> str:
    text = f"[{short_ref(row.get('decision_id') or '')}] {row.get('decision') or ''}"
    if row.get("rationale"):
        text += f"\n    なぜ: {row['rationale']}"
    return text


def _cache_path(root: str) -> str:
    return os.path.join(root, ".beacon", _CACHE_NAME)


def forget_cache(root: str) -> None:
    try:
        os.remove(_cache_path(root))
    except OSError:
        pass


def cached_reasons(root: str, load, *, now: Optional[float] = None) -> list:
    path = _cache_path(root)
    now = time.time() if now is None else now
    try:
        with open(path, encoding="utf-8") as f:
            cached = json.load(f)
    except (OSError, ValueError):
        cached = None
    if cached and now - cached["at"] < _CACHE_SECONDS:
        return cached["rows"]
    try:
        rows = load()
    except Exception:
        if cached:
            return cached["rows"]
        raise
    if os.path.isdir(os.path.dirname(path)):
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"at": now, "rows": rows}, f, ensure_ascii=False)
    return rows
