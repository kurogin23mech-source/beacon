import difflib
import json
import os
import re
import time
from typing import Optional

IMPLEMENTATION_REASON = "implementation-reason"
FILE_TAG = "file:"
SUPERSEDES_TAG = "supersedes:"
SHORT_LENGTH = 8
_MIN_PREFIX = 6
READ_LIMIT = 5000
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
    base = os.environ.get("BEACON_INVOCATION_CWD") or os.getcwd()
    absolute = os.path.realpath(os.path.join(base, path))
    relative = os.path.relpath(absolute, os.path.realpath(root))
    if relative.startswith(".."):
        raise ValueError(f"プロジェクトの外のファイルです: {path}")
    return relative.replace(os.sep, "/")


def existing_file(path: str, root: str) -> str:
    relative = normalize_path(path, root)
    if not os.path.isfile(os.path.join(root, relative)):
        folder = os.path.join(root, os.path.dirname(relative))
        names = os.listdir(folder) if os.path.isdir(folder) else []
        near = difflib.get_close_matches(os.path.basename(relative), names, n=3)
        hint = f" (近い名前: {', '.join(near)})" if near else ""
        raise ValueError(f"ファイルがありません: {relative}{hint}")
    return relative


def _superseded(rows: list) -> set:
    return {e[len(SUPERSEDES_TAG):] for r in rows for e in (r.get("evidence") or [])
            if e.startswith(SUPERSEDES_TAG)}


def for_file(rows: list, path: str) -> list:
    old = _superseded(rows)
    return [r for r in rows if FILE_TAG + path in (r.get("evidence") or []) and r.get("decision_id") not in old]


def lost_files(rows: list, root: str) -> list:
    old = _superseded(rows)
    return [(r, e[len(FILE_TAG):]) for r in rows if r.get("decision_id") not in old
            for e in (r.get("evidence") or [])
            if e.startswith(FILE_TAG) and not os.path.exists(os.path.join(root, e[len(FILE_TAG):]))]


def replacement_of(rows: list, decision_id: str) -> Optional[dict]:
    return next((r for r in rows if SUPERSEDES_TAG + decision_id in (r.get("evidence") or [])), None)


def fetch(client, project_id: str, *, kind: str = "") -> list:
    result = client.list_decisions(project_id, kind=kind, limit=READ_LIMIT)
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
