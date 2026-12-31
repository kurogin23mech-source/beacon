from __future__ import annotations

import datetime
from typing import Optional

import bus_liveness

_ATTENTION_STATES = frozenset({
    bus_liveness.STATE_AWAITING_HUMAN,
    bus_liveness.STATE_BLOCKED,
})

_TERMINATED_DETAIL_KEYS = ("state_detail", "terminated_reason")
_FAILED_DETAIL = "failed"


def needs_attention(row: dict) -> bool:
    state = row.get("state") or ""
    if state in _ATTENTION_STATES:
        return True
    if state == bus_liveness.STATE_TERMINATED:
        for k in _TERMINATED_DETAIL_KEYS:
            if (row.get(k) or "") == _FAILED_DETAIL:
                return True
    return False


def _parse_iso(value) -> Optional[datetime.datetime]:
    if not value:
        return None
    try:
        dt = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, AttributeError, TypeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt


_FAR_FUTURE = datetime.datetime.max.replace(tzinfo=datetime.timezone.utc)


def attention_sort_key(row: dict):
    since = _parse_iso(row.get("state_since"))
    return (since is None, since or _FAR_FUTURE, row.get("session_id") or "")


def filter_attention(rows) -> list:
    items = [r for r in (rows or []) if needs_attention(r)]
    items.sort(key=attention_sort_key)
    return items


_ROSTER_STATE_ORDER = {
    bus_liveness.STATE_AWAITING_HUMAN: 0,
    bus_liveness.STATE_BLOCKED: 1,
    bus_liveness.STATE_INTERRUPTED: 2,
    bus_liveness.STATE_TERMINATED: 3,
    bus_liveness.STATE_RUNNING: 4,
    bus_liveness.STATE_IDLE: 5,
    bus_liveness.STATE_UNKNOWN: 6,
}

ATTENTION_SCOPES = frozenset({"self", "team"})


def row_identity(row: dict) -> str:
    return (row.get("user_id") or (row.get("actor") or {}).get("email") or "")


def scope_matches(row: dict, my_identity) -> bool:
    if not my_identity:
        return True
    if row_identity(row) == my_identity:
        return True
    return ((row.get("actor") or {}).get("email") or "") == my_identity


def root_of(row: dict) -> tuple:
    wt = row.get("working_target") or {}
    root = (wt.get("root") if isinstance(wt, dict) else None) or {}
    rid = root.get("id") or root.get("label") or ""
    label = root.get("label") or root.get("id") or "(no target)"
    return rid, label


def target_label(row: dict) -> str:
    wt = row.get("working_target") or {}
    tgt = (wt.get("target") if isinstance(wt, dict) else None) or {}
    ident = tgt.get("id") or ""
    if not ident:
        return "—"
    kind = tgt.get("kind") or ""
    return f"{kind}:{ident}" if kind else ident


def roster_sort_key(row: dict):
    order = _ROSTER_STATE_ORDER.get(row.get("state") or "", 9)
    since = _parse_iso(row.get("state_since"))
    return (order, since is None, since or _FAR_FUTURE, row.get("session_id") or "")


def filter_roster(rows, *, my_identity=None, scope="self",
                  attention_only=False, root_id=None) -> list:
    items = list(rows or [])
    if scope == "self":
        items = [r for r in items if scope_matches(r, my_identity)]
    if attention_only:
        items = [r for r in items if needs_attention(r)]
    if root_id:
        items = [r for r in items if root_of(r)[0] == root_id]
    return items


def group_by_root(rows) -> list:
    groups: dict = {}
    for r in rows or []:
        rid, label = root_of(r)
        groups.setdefault((rid, label), []).append(r)
    out = []
    for (_rid, label), items in groups.items():
        items.sort(key=roster_sort_key)
        out.append((label, items))
    out.sort(key=lambda g: roster_sort_key(g[1][0]))
    return out


def format_wait(state_since, now) -> str:
    since = _parse_iso(state_since)
    if since is None:
        return "?"
    secs = int((now - since).total_seconds())
    if secs < 60:
        return "just now"
    mins = secs // 60
    if mins < 60:
        return f"{mins}m"
    hours = mins // 60
    rem = mins % 60
    if hours < 24:
        return f"{hours}h{rem:02d}m"
    days = hours // 24
    return f"{days}d{hours % 24:02d}h"
