from __future__ import annotations

from typing import Optional


OK = "ok"
DEPLOYING = "deploying"
LAGGING = "lagging"
UNREACHABLE = "unreachable"
AHEAD = "ahead"
NO_TARGET = "no_target"

ALERT_STATUSES = frozenset({LAGGING, UNREACHABLE})

ANCESTRY_BEHIND = "behind"
ANCESTRY_AHEAD = "ahead"
ANCESTRY_UNKNOWN = "unknown"


def evaluate_deploy_health(
    reachable: bool,
    prod_rev: str,
    target_rev: str,
    target_age_seconds: Optional[float],
    grace_seconds: float = 900.0,
    prod_ancestry: str = ANCESTRY_UNKNOWN,
) -> dict:
    if not reachable:
        return {"status": UNREACHABLE, "prod_rev": prod_rev, "target_rev": target_rev}

    if not (target_rev or "").strip():
        return {"status": NO_TARGET, "prod_rev": prod_rev, "target_rev": target_rev}

    if _rev_matches(prod_rev, target_rev):
        return {"status": OK, "prod_rev": prod_rev, "target_rev": target_rev}

    within_grace = (
        target_age_seconds is not None
        and target_age_seconds < grace_seconds
    )
    if within_grace:
        status = DEPLOYING
    elif prod_ancestry == ANCESTRY_AHEAD:
        status = AHEAD
    else:
        status = LAGGING
    return {
        "status": status,
        "prod_rev": prod_rev,
        "target_rev": target_rev,
        "target_age_seconds": target_age_seconds,
        "grace_seconds": grace_seconds,
        "prod_ancestry": prod_ancestry,
    }


def _rev_matches(a: str, b: str) -> bool:
    a = (a or "").strip()
    b = (b or "").strip()
    if not a or not b:
        return False
    n = min(len(a), len(b))
    if n < 7:
        return a == b
    return a[:n] == b[:n]


def resolve_alert_recipient(
    live_sessions: list,
    target_rev: str,
    owner_user_id: str,
) -> dict:
    live = [s for s in (live_sessions or []) if s.get("live", True)]

    def _most_recent(rows):
        return sorted(rows, key=lambda s: s.get("last_active") or "",
                      reverse=True)[0]

    at_rev = [
        s for s in live
        if _rev_matches(str((s.get("git") or {}).get("head_short", "")), target_rev)
    ]
    if at_rev:
        top = _most_recent(at_rev)
        return {
            "mode": "session",
            "session_id": top.get("session_id", ""),
            "user_id": top.get("user_id", ""),
            "reason": "live session at the deployed revision",
        }

    owner_live = [
        s for s in live if owner_user_id and s.get("user_id") == owner_user_id
    ]
    if owner_live:
        top = _most_recent(owner_live)
        return {
            "mode": "session",
            "session_id": top.get("session_id", ""),
            "user_id": top.get("user_id", ""),
            "reason": "owner has a live session (not at the deployed rev)",
        }

    return {
        "mode": "user",
        "user_id": owner_user_id,
        "reason": "owner has no live session; nothing to unicast to",
    }
