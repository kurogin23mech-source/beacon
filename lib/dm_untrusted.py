from __future__ import annotations

import json
import os
import re
from pathlib import Path

CACHE_DIRPARTS = (".beacon", "dm-untrusted")

_SAFE_ID_RE = re.compile(r"[^A-Za-z0-9_.:-]")

_STALE_DAYS = 14


def resolve_my_user_id() -> str:
    env = os.environ.get("BEACON_USER_ID", "").strip()
    if env:
        return env
    try:
        auth = json.loads(
            Path(os.path.expanduser("~/.beacon/auth.json")).read_text(encoding="utf-8"))
        return str(auth.get("user_id", "") or "")
    except Exception:
        return ""


def is_cross_user(event: dict, my_user_id: str) -> bool:
    if not isinstance(event, dict):
        return False
    if not my_user_id:
        return False
    sender = str(event.get("sender_user_id") or "")
    if not sender:
        return False
    return sender != my_user_id


def is_proven_same_user(event: dict, my_user_id: str) -> bool:
    if not isinstance(event, dict) or not my_user_id:
        return False
    sender = str(event.get("sender_user_id") or "")
    if not sender:
        return False
    return sender == my_user_id


PREVIEW_MAXLEN = 200

_WS_RE = re.compile(r"\s+")

_FENCE_RE = re.compile(r"[「」]")


def preview_text(event: dict, maxlen: int = PREVIEW_MAXLEN) -> str:
    collapsed = _WS_RE.sub(" ", _FENCE_RE.sub(" ", body_text(event))).strip()
    if len(collapsed) > maxlen:
        return collapsed[:maxlen] + "…"
    return collapsed


def sender_label(event: dict) -> str:
    return str((event or {}).get("sender_user_id")
               or (event or {}).get("sender_session_id") or "?")


def build_source(event: dict, maxlen: int = PREVIEW_MAXLEN) -> dict:
    import untrusted_turn as ut
    return ut.make_source(
        event_id=(event or {}).get("event_id"),
        sender=sender_label(event),
        preview=preview_text(event, maxlen),
    )


def _cache_path(root: "str | Path", event_id: str) -> Path:
    safe = _SAFE_ID_RE.sub("", str(event_id or ""))[:128] or "unknown"
    return Path(root).joinpath(*CACHE_DIRPARTS) / f"{safe}.json"


def _prune_stale(dir_path: Path) -> None:
    try:
        import time
        cutoff = time.time() - _STALE_DAYS * 86400
        for f in dir_path.glob("*.json"):
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
            except Exception:
                continue
    except Exception:
        pass


def cache_body(root: "str | Path", event: dict) -> "Path | None":
    event_id = (event or {}).get("event_id") or ""
    if not event_id:
        return None
    path = _cache_path(root, event_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _prune_stale(path.parent)
        path.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
        return path
    except Exception:
        return None


def read_cached_body(root: "str | Path", event_id: str) -> "dict | None":
    try:
        return json.loads(_cache_path(root, event_id).read_text(encoding="utf-8"))
    except Exception:
        return None


def body_text(event: dict) -> str:
    payload = (event or {}).get("payload") or {}
    if isinstance(payload, dict):
        text = payload.get("text")
        if isinstance(text, str) and text:
            return text
        return json.dumps(payload, ensure_ascii=False)
    return str(payload)


def format_cross_user_notice(event: dict) -> str:
    eid = (event or {}).get("event_id") or "?"
    sender = (event or {}).get("sender_user_id") or (event or {}).get("sender_session_id") or "?"
    channel = (event or {}).get("channel") or "dm"
    when = str((event or {}).get("created_at") or "")[:19]
    return (
        f"  - [{eid}] cross-user DM (channel={channel}) from user {sender} at {when}\n"
        f"    本文は自動表示していません (injection 対策 / ms-169 B)。読むには明示取得: "
        f"`beacon dm show {eid}`\n"
        f"    → 取得すると本文は「信頼できない外部データ」として提示され、以後この "
        f"ターンの副作用ツールは人間承認ゲートを通ります。"
    )


__all__ = [
    "CACHE_DIRPARTS",
    "PREVIEW_MAXLEN",
    "resolve_my_user_id",
    "is_cross_user",
    "is_proven_same_user",
    "preview_text",
    "sender_label",
    "build_source",
    "cache_body",
    "read_cached_body",
    "body_text",
    "format_cross_user_notice",
]
