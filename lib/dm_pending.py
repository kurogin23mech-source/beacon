from __future__ import annotations

from typing import Iterable


PENDING_DM_HEADER = "保留中 DM action:"
PENDING_DM_DETAIL_HINT = (
    "  ※ 詳細は `beacon dm show <event_id>` で envelope を展開できます "
    "(= e-1716 で primitive 化予定)。各 envelope は終端で "
    "`beacon dm respond approve|deny <event_id>` で決定してください。"
)

BANNER_PREFIX = "[DM-PENDING-APPROVAL]"
BANNER_SUFFIX = "ask user before acting"


def _is_pending(row: dict) -> bool:
    return (row or {}).get("approval_status") == "pending"


def filter_pending_only(rows: Iterable[dict]) -> list[dict]:
    return [r for r in rows if _is_pending(r)]


def _format_one_row(row: dict) -> str:
    event_id = row.get("event_id") or "(unknown)"
    sender = row.get("sender_user_id") or "(unknown sender)"
    created_at = row.get("created_at") or "(unknown time)"
    return f"  - {event_id} from {sender} at {created_at}"


def format_pending_dm_summary(rows: Iterable[dict] | None,
                              *, detail_hint: bool = True) -> str:
    if not rows:
        return ""
    pending = filter_pending_only(rows)
    if not pending:
        return ""
    n = len(pending)
    lines = [f"{PENDING_DM_HEADER} {n} 件"]
    for r in pending:
        lines.append(_format_one_row(r))
    if detail_hint:
        lines.append(PENDING_DM_DETAIL_HINT)
    return "\n".join(lines)


def format_inline_dm_banner(event_id: str,
                            sender_user_id: str = "",
                            created_at: str = "") -> str:
    eid = event_id or "(unknown)"
    sender = sender_user_id or "(unknown)"
    ts = created_at or "(unknown)"
    return (
        f"{BANNER_PREFIX} event_id={eid} from={sender} at={ts} "
        f"-- {BANNER_SUFFIX}"
    )


USER_SCOPED_CATCHUP_HEADER = "留守中に届いた DM (user-scoped catch-up):"


def filter_user_scoped_catchup(events: Iterable[dict] | None,
                               user_id: str) -> list[dict]:
    rows: list[dict] = []
    for ev in events or []:
        p = ev.get("payload") or {}
        if not isinstance(p, dict):
            continue
        r_uid = str(p.get("recipient_user_id") or "")
        r_sid = str(p.get("recipient_session_id") or "")
        if r_uid == user_id and not r_sid:
            rows.append({
                "event_id": ev.get("event_id", ""),
                "sender_session_id": ev.get("sender_session_id", ""),
                "created_at": ev.get("created_at", ""),
                "text_preview": (p.get("text") or "")[:80],
                "opened_at": ev.get("opened_at", ""),
            })
    return rows


def format_user_scoped_catchup(rows: Iterable[dict] | None) -> str:
    rows = list(rows or [])
    if not rows:
        return ""
    lines = [USER_SCOPED_CATCHUP_HEADER]
    for r in rows[:5]:
        opened = " (既読)" if r.get("opened_at") else ""
        eid = str(r.get("event_id") or "")[:12]
        sender = str(r.get("sender_session_id") or "")[:12]
        created = str(r.get("created_at") or "")[:19]
        preview = r.get("text_preview") or ""
        lines.append(f'  [{eid}] from {sender} at {created}{opened}')
        lines.append(f'    {preview}...')
    if len(rows) > 5:
        lines.append(
            f'  … 他 {len(rows) - 5} 件 (`beacon bus receive --channel dm` で全文)'
        )
    return "\n".join(lines)


def build_pending_lookup(rows: Iterable[dict] | None) -> dict:
    if not rows:
        return {}
    out: dict = {}
    for r in rows:
        if not _is_pending(r):
            continue
        eid = (r or {}).get("event_id")
        if not eid:
            continue
        out[eid] = r
    return out
