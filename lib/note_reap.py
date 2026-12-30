from __future__ import annotations

REFUSE_SERVER_UNREADABLE = "server-unreadable"
REFUSE_BRIDGE_UNREADABLE = "bridge-unreadable"


def resolve_live_ids(
    *,
    current_sid: str = "",
    session_json_sid: str = "",
    bridge_sids=(),
    bridge_error: str = "",
    server_sids=None,
    server_error: str = "",
    cloud_mode: bool = False,
):
    if cloud_mode and (server_error or server_sids is None):
        return set(), REFUSE_SERVER_UNREADABLE
    if not cloud_mode and bridge_error:
        return set(), REFUSE_BRIDGE_UNREADABLE

    live = set()
    for sid in (current_sid, session_json_sid):
        cleaned = (sid or "").strip()
        if cleaned:
            live.add(cleaned)
    for sid in bridge_sids or ():
        cleaned = (sid or "").strip()
        if cleaned:
            live.add(cleaned)
    for sid in server_sids or ():
        cleaned = (sid or "").strip()
        if cleaned:
            live.add(cleaned)
    return live, ""


def classify(notes, live_ids, *, include_untagged: bool = False) -> dict:
    orphans, untagged, kept = [], [], []
    for note in notes:
        sid = (note.get("session_id") or "").strip()
        if not sid:
            untagged.append(note)
        elif sid in live_ids:
            kept.append(note)
        else:
            orphans.append(note)

    by_session = {}
    for note in orphans:
        sid = (note.get("session_id") or "").strip()
        by_session[sid] = by_session.get(sid, 0) + 1

    doomed = list(orphans)
    if include_untagged:
        doomed.extend(untagged)

    return {
        "orphans": orphans,
        "untagged": untagged,
        "kept": kept,
        "doomed": doomed,
        "by_session": by_session,
    }


def is_doomed(note, live_ids, *, include_untagged: bool = False) -> bool:
    sid = (note.get("session_id") or "").strip()
    if not sid:
        return bool(include_untagged)
    return sid not in live_ids
