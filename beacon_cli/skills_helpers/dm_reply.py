from __future__ import annotations

import json
import shlex
from typing import Any, Optional

from . import dm_send as _dm_send

def parse_inbox_events(raw: str) -> list[dict]:
    if not raw:
        return []
    text = raw.strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            data = json.loads(text)
            if isinstance(data, list):
                return [e for e in data if isinstance(e, dict)]
        except json.JSONDecodeError:
            pass
    events: list[dict] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(ev, dict):
            events.append(ev)
    return events


def build_inbox_rows(events: list[dict], limit: int = 10) -> list[dict]:
    def _key(e: dict) -> tuple[int, str]:
        ts = e.get("created_at") or ""
        return (1 if ts else 0, ts)

    ordered = sorted(events, key=_key, reverse=True)[:limit]
    rows: list[dict] = []
    for i, ev in enumerate(ordered, start=1):
        payload = ev.get("payload") or {}
        text = payload.get("text") or ""
        preview = text.replace("\n", " ").strip()
        if len(preview) > 80:
            preview = preview[:77] + "..."
        created = (ev.get("created_at") or "")[:19]
        rows.append({
            "index": i,
            "event_id": ev.get("event_id", ""),
            "from_session": ev.get("from_session", ""),
            "from_project": ev.get("from_project", ""),
            "channel": ev.get("channel", "dm"),
            "created_at": created,
            "text_preview": preview,
        })
    return rows


def render_inbox_line(row: dict) -> str:
    sender = (row.get("from_session") or "")[:8]
    chan = row.get("channel") or "dm"
    created = row.get("created_at") or ""
    bits = [f"{row['index']}.", f"[{created}]", f"from={sender}…", f"channel={chan}:"]
    preview = row.get("text_preview", "")
    if preview:
        bits.append(f"\"{preview}\"")
    return " ".join(bits)


def parse_budget_show(raw: str) -> dict:
    if not raw or not raw.strip():
        return {"armed": False}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {"armed": False}
    if not isinstance(data, dict):
        return {"armed": False}
    return data


def remaining_from_budget(budget: dict) -> int:
    if not budget.get("armed"):
        return 0
    if "remaining" in budget:
        try:
            return max(int(budget["remaining"]), 0)
        except (TypeError, ValueError):
            pass
    try:
        total = int(budget.get("total", 0))
        used = int(budget.get("used", 0))
    except (TypeError, ValueError):
        return 0
    return max(total - used, 0)


def needs_auto_grant(budget: dict) -> bool:
    return remaining_from_budget(budget) <= 0


def build_budget_grant_cmd(turns: int = 3) -> list[str]:
    if turns <= 0:
        raise ValueError("turns must be > 0")
    return ["beacon", "bus", "budget", "grant", "--turns", str(turns)]


def build_budget_show_cmd() -> list[str]:
    return ["beacon", "bus", "budget", "show", "--json"]


def build_reply_cmd(
    *,
    parent_event: dict,
    text: str,
    cwd_project_id: str = "",
    json_output: bool = True,
) -> list[str]:
    event_id = (parent_event.get("event_id") or "").strip()
    from_session = (parent_event.get("from_session") or "").strip()
    from_project = (parent_event.get("from_project") or "").strip()
    channel = (parent_event.get("channel") or "dm").strip() or "dm"

    if not event_id:
        raise ValueError("parent_event.event_id is required for a reply")
    if not from_session:
        raise ValueError("parent_event.from_session is required (cannot reply to broadcast)")
    if not isinstance(text, str):
        raise TypeError("text must be a string (will be JSON-encoded into payload.text)")

    project_id = ""
    if from_project and cwd_project_id and from_project != cwd_project_id:
        project_id = from_project

    return _dm_send.build_send_cmd(
        recipient_session_id=from_session,
        text=text,
        channel=channel,
        project_id=project_id,
        in_reply_to=event_id,
        json_output=json_output,
    )


def quote_argv(argv: list[str]) -> str:
    return " ".join(shlex.quote(a) for a in argv)


def build_inbox_listen_cmd(
    *,
    recipient: str = "",
    channel: str = "dm",
    project_id: str = "",
) -> list[str]:
    argv = ["beacon", "bus", "listen", "--once", "--channel", channel]
    if recipient:
        argv += ["--recipient", recipient]
    if project_id:
        argv += ["--project", project_id]
    return argv
