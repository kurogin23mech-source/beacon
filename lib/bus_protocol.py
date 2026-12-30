from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone


DEFAULT_ALLOWED_CHANNELS = (
    "dm",
    "operation-trigger",
)

STOP_SIGNAL_CHANNEL = "stop-signal"


WS_STATE_POLL_ONLY = "poll-only"
WS_STATE_VALUES = (
    "open",
    "reconnecting",
    "connecting",
    "disabled",
    WS_STATE_POLL_ONLY,
)


def heartbeat_body(
    now_iso: str,
    *,
    poll_interval_ms: int,
    shutdown: bool = False,
    transport: dict | None = None,
    context_pct: int | None = None,
    where: dict | None = None,
) -> dict:
    body = {
        "last_active": now_iso,
        "last_poll_at": now_iso,
        "poll_interval_ms": int(poll_interval_ms),
        "shutdown": bool(shutdown),
    }
    if transport is not None:
        body["transport"] = transport
    if context_pct is not None:
        body["context_pct"] = int(context_pct)
    if isinstance(where, dict):
        if where.get("cwd"):
            body["cwd"] = where["cwd"]
        g = where.get("git")
        if (isinstance(g, dict) and g.get("branch")
                and g.get("head_short") and g.get("head_subject")):
            body["git"] = g
    return body


def heartbeat_path(project_id: str, session_id: str) -> str:
    return f"/api/projects/{project_id}/sessions/{session_id}"


def initial_watermark_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def poll_unread_path(project_id: str, recipient_session_id: str, since: str) -> str:
    return (
        f"/api/projects/{project_id}/bus/unread"
        f"?recipient_id={recipient_session_id}"
        f"&since={since or ''}"
    )


@dataclass(frozen=True)
class FilterConfig:
    our_session_id: str
    allowed_channels: tuple = DEFAULT_ALLOWED_CHANNELS
    watermark: str = ""


FILTER_KEEP = "keep"
FILTER_DROP_WATERMARK = "drop:watermark"
FILTER_DROP_SELF = "drop:self-sent"
FILTER_DROP_RECIPIENT_MISMATCH = "drop:recipient-mismatch"
FILTER_DROP_DM_UNADDRESSED = "drop:dm-unaddressed"
FILTER_DROP_CHANNEL = "drop:channel-not-allowed"


def filter_event(event: dict, config: FilterConfig) -> str:
    if not isinstance(event, dict):
        return FILTER_DROP_RECIPIENT_MISMATCH

    created_at = str(event.get("created_at") or "")
    if config.watermark and created_at and created_at <= config.watermark:
        return FILTER_DROP_WATERMARK

    sender = str(event.get("sender_session_id") or "")
    if sender == config.our_session_id:
        return FILTER_DROP_SELF

    channel = str(event.get("channel") or "")
    payload = event.get("payload") or {}
    intended = str(
        (payload.get("recipient_session_id") if isinstance(payload, dict) else "") or ""
    ).strip()

    is_dm = channel == "dm"

    if intended and intended != config.our_session_id:
        return FILTER_DROP_RECIPIENT_MISMATCH

    if is_dm and not intended:
        return FILTER_DROP_DM_UNADDRESSED

    if channel == STOP_SIGNAL_CHANNEL:
        return FILTER_KEEP

    if channel and channel not in config.allowed_channels:
        return FILTER_DROP_CHANNEL

    return FILTER_KEEP


ACK_STAGE_DELIVERED = "delivered"
ACK_STAGE_OPENED = "opened"


def ack_path(project_id: str, event_id: str) -> str:
    return f"/api/projects/{project_id}/bus/{event_id}/ack"


def ack_body(stage: str, recipient_session_id: str) -> dict:
    if stage not in (ACK_STAGE_DELIVERED, ACK_STAGE_OPENED):
        raise ValueError(f"unknown ack stage: {stage!r}")
    return {"stage": stage, "recipient_session_id": recipient_session_id}


__all__ = [
    "ACK_STAGE_DELIVERED",
    "ACK_STAGE_OPENED",
    "DEFAULT_ALLOWED_CHANNELS",
    "STOP_SIGNAL_CHANNEL",
    "FILTER_DROP_CHANNEL",
    "FILTER_DROP_DM_UNADDRESSED",
    "FILTER_DROP_RECIPIENT_MISMATCH",
    "FILTER_DROP_SELF",
    "FILTER_DROP_WATERMARK",
    "FILTER_KEEP",
    "FilterConfig",
    "ack_body",
    "ack_path",
    "filter_event",
    "heartbeat_body",
    "heartbeat_path",
    "initial_watermark_now",
    "poll_unread_path",
]
