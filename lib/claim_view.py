from __future__ import annotations

from typing import Iterable, Optional

import occupation
import work_model


def _split_assignees(value) -> list[str]:
    if not value:
        return []
    items = value if isinstance(value, list) else str(value).split(",")
    return [s.strip() for s in items if s and s.strip()]


def _norm_identities(identities: Iterable[str]) -> set[str]:
    out: set[str] = set()
    for ident in identities or ():
        s = (ident or "").strip().lower()
        if s:
            out.add(s)
    return out


def build_claim_view(
    target: dict,
    *,
    live_session_ids: Optional[Iterable[str]] = None,
    focus_sessions: Optional[Iterable[dict]] = None,
    my_session_id: str = "",
    my_identities: Iterable[str] = (),
    exists: bool = True,
) -> dict:
    if not isinstance(target, dict):
        target = {}

    target_id = target.get("id") or ""
    kind = work_model.target_kind(target_id)
    label = work_model.target_label(target)

    verified = live_session_ids is not None
    healthy_set = {s for s in (live_session_ids or []) if s}
    me_sid = (my_session_id or "").strip()
    me_idents = _norm_identities(my_identities)

    def _healthy(sid: str):
        return (sid in healthy_set) if verified else None

    live: list[dict] = []
    by_sid: dict[str, int] = {}
    occ = target.get("occupation")
    if isinstance(occ, dict) and occ.get("session_id"):
        sid = occ.get("session_id") or ""
        live.append({
            "session_id": sid,
            "machine": occ.get("machine") or "",
            "agent": occ.get("agent") or "",
            "as_of": occ.get("claimed_at") or "",
            "source": "occupation",
            "healthy": _healthy(sid),
            "is_me": bool(me_sid) and sid == me_sid,
        })
        by_sid[sid] = len(live) - 1

    for fs in focus_sessions or ():
        if not isinstance(fs, dict):
            continue
        sid = (fs.get("session_id") or "").strip()
        if not sid or sid in by_sid:
            continue
        live.append({
            "session_id": sid,
            "machine": fs.get("machine") or "",
            "agent": fs.get("agent") or "",
            "as_of": fs.get("focused_at") or "",
            "source": "focus",
            "healthy": _healthy(sid),
            "is_me": bool(me_sid) and sid == me_sid,
        })
        by_sid[sid] = len(live) - 1

    def _counts(entry: dict) -> bool:
        return entry["healthy"] is not False

    live_by_me = any(e["is_me"] and _counts(e) for e in live)
    live_by_others = any((not e["is_me"]) and _counts(e) for e in live)
    any_live = live_by_me or live_by_others

    assignees = _split_assignees(target.get("assignee"))
    assigned = bool(assignees)
    assigned_to_me = any(a.strip().lower() in me_idents for a in assignees) \
        if me_idents else False
    assigned_to_others = any(a.strip().lower() not in me_idents for a in assignees)

    return {
        "target_id": target_id,
        "target_kind": kind,
        "label": label,
        "exists": bool(exists),
        "live": live,
        "assignees": assignees,
        "flags": {
            "live": any_live,
            "live_by_me": live_by_me,
            "live_by_others": live_by_others,
            "assigned": assigned,
            "assigned_to_me": assigned_to_me,
            "assigned_to_others": assigned_to_others,
            "unclaimed": bool(exists) and (not any_live) and (not assigned),
        },
    }


def build_claim_views(
    data: dict,
    *,
    live_session_ids: Optional[Iterable[str]] = None,
    focus_directory: Optional[dict] = None,
    my_session_id: str = "",
    my_identities: Iterable[str] = (),
) -> dict[str, dict]:
    focus_directory = focus_directory or {}
    views: dict[str, dict] = {}
    for coll in occupation.claim_target_collections(data):
        for target in data.get(coll, []) or []:
            tid_raw = (target or {}).get("id") if isinstance(target, dict) else ""
            view = build_claim_view(
                target,
                live_session_ids=live_session_ids,
                focus_sessions=focus_directory.get(tid_raw or ""),
                my_session_id=my_session_id,
                my_identities=my_identities,
            )
            tid = view["target_id"]
            if tid:
                views[tid] = view
    return views


def format_claim_line(view: dict) -> str:
    if not isinstance(view, dict):
        return ""
    flags = view.get("flags") or {}
    parts: list[str] = []

    if flags.get("live_by_me"):
        parts.append("🟢 LIVE: あなたが作業中")
    elif flags.get("live_by_others"):
        who = ""
        for e in view.get("live") or []:
            if not e.get("is_me") and e.get("healthy") is not False:
                tag = "/".join(x for x in (e.get("machine"), e.get("agent")) if x)
                verified = e.get("healthy") is True
                who = f" ({tag})" if tag else ""
                if not verified:
                    parts.append(f"⚠ LIVE: 別セッションが作業中の可能性{who} (liveness 未確認)")
                else:
                    parts.append(f"🔴 LIVE: 別セッションが作業中{who}")
                break

    if flags.get("assigned"):
        assignees = ", ".join(view.get("assignees") or [])
        if flags.get("assigned_to_me") and not flags.get("assigned_to_others"):
            parts.append(f"担当 {assignees} (あなた)")
        else:
            note = "" if flags.get("live") else " (LIVE claimer なし)"
            parts.append(f"担当 {assignees}{note}")

    return " · ".join(parts)


def claim_warns_collision(view: dict) -> bool:
    if not isinstance(view, dict):
        return False
    flags = view.get("flags") or {}
    return bool(flags.get("live_by_others") or (
        flags.get("assigned_to_others") and not flags.get("assigned_to_me")
    ))
