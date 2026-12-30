from __future__ import annotations

import datetime
from typing import Optional

SEND_NORMAL = "normal"
SEND_WEDGED = "wedged"
SEND_NOT_LIVE = "not_live"

STATE_RUNNING = "running"
STATE_IDLE = "idle"
STATE_AWAITING_HUMAN = "awaiting_human"
STATE_BLOCKED = "blocked"
STATE_TERMINATED = "terminated"
STATE_UNKNOWN = "unknown"
STATE_INTERRUPTED = "interrupted"

DECLARABLE_STATES = frozenset({
    STATE_RUNNING, STATE_IDLE, STATE_AWAITING_HUMAN, STATE_BLOCKED,
    STATE_TERMINATED,
})

ALL_STATES = DECLARABLE_STATES | frozenset({STATE_UNKNOWN, STATE_INTERRUPTED})


STATE_ORIGIN_DECLARED = "declared"
STATE_ORIGIN_STALE_RUNNING = "stale-running"
STATE_ORIGIN_NEVER_DECLARED = "never-declared"
STATE_ORIGIN_TRANSPORT_LOST = "transport-lost"
STATE_ORIGIN_NO_TRACE = "no-trace"

ALL_STATE_ORIGINS = frozenset({
    STATE_ORIGIN_DECLARED, STATE_ORIGIN_STALE_RUNNING,
    STATE_ORIGIN_NEVER_DECLARED, STATE_ORIGIN_TRANSPORT_LOST,
    STATE_ORIGIN_NO_TRACE,
})


WAIT_DETAIL_STATES = frozenset({STATE_AWAITING_HUMAN, STATE_BLOCKED})


def state_carries_wait_detail(state) -> bool:
    return str(state or "") in WAIT_DETAIL_STATES


def state_detail_for_declaration(declared_state, state_detail):
    if not declared_state:
        return None
    if not state_carries_wait_detail(declared_state):
        return ""
    return state_detail if isinstance(state_detail, str) else ""


def delivered_to_recipient(event, recipient_sid) -> bool:
    if not recipient_sid or not isinstance(event, dict):
        return False
    if not event.get("delivered_at"):
        return False
    return str(event.get("delivered_by") or "") == str(recipient_sid)


def derive_draining(oldest_unread_created_at, now, window_seconds) -> Optional[bool]:
    if not oldest_unread_created_at:
        return None
    try:
        oldest = datetime.datetime.fromisoformat(
            str(oldest_unread_created_at).replace("Z", "+00:00"))
        if oldest.tzinfo is None:
            oldest = oldest.replace(tzinfo=datetime.timezone.utc)
    except (ValueError, AttributeError, TypeError):
        return None
    age = (now - oldest).total_seconds()
    return age <= window_seconds


def is_reachable(live, draining) -> bool:
    return bool(live) and (draining is not False)


def classify_send_delivery(live, draining) -> str:
    if not live:
        return SEND_NOT_LIVE
    if draining is False:
        return SEND_WEDGED
    return SEND_NORMAL


def parse_iso8601(stamp) -> Optional[datetime.datetime]:
    if not stamp:
        return None
    try:
        parsed = datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (ValueError, AttributeError, TypeError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


def iso_age_seconds(stamp, now) -> Optional[float]:
    parsed = parse_iso8601(stamp)
    if parsed is None:
        return None
    return (now - parsed).total_seconds()


def _declaration_is_stale(declared_at, now, stale_after_seconds) -> bool:
    stamped = parse_iso8601(declared_at)
    if stamped is None:
        return True
    return (now - stamped).total_seconds() > stale_after_seconds


WS_SUPPRESS_POLL_STALE = "ws-zombie-poll-stale"
WS_SUPPRESS_NO_EVIDENCE = "ws-zombie-no-liveness-evidence"


def ws_only_liveness_suppression(*, ws_live, poll_healthy, has_poll_history,
                                 evidence_ages_seconds, max_age_seconds,
                                 max_age_seconds_no_history=None,
                                 session_age_seconds=None):
    if ws_live is not True or poll_healthy:
        return None
    limit = max_age_seconds if has_poll_history else (
        max_age_seconds_no_history if max_age_seconds_no_history is not None
        else max_age_seconds)
    if limit is None or limit <= 0:
        return None
    if session_age_seconds is not None and session_age_seconds <= limit:
        return None
    ages = [a for a in (evidence_ages_seconds or ()) if a is not None]
    if any(a <= limit for a in ages):
        return None
    return WS_SUPPRESS_POLL_STALE if has_poll_history else WS_SUPPRESS_NO_EVIDENCE


def derive_state(declared_state, declared_at, live, now,
                 stale_after_seconds, *,
                 running_stale_after_seconds=None) -> str:
    return derive_state_with_origin(
        declared_state, declared_at, live, now, stale_after_seconds,
        running_stale_after_seconds=running_stale_after_seconds)[0]


def derive_state_with_origin(declared_state, declared_at, live, now,
                             stale_after_seconds, *,
                             running_stale_after_seconds=None):
    if declared_state == STATE_TERMINATED:
        return STATE_TERMINATED, STATE_ORIGIN_DECLARED

    if declared_state in DECLARABLE_STATES:
        if live:
            if (declared_state == STATE_RUNNING
                    and running_stale_after_seconds is not None
                    and running_stale_after_seconds > 0
                    and _declaration_is_stale(
                        declared_at, now, running_stale_after_seconds)):
                return STATE_UNKNOWN, STATE_ORIGIN_STALE_RUNNING
            return declared_state, STATE_ORIGIN_DECLARED
        if not _declaration_is_stale(declared_at, now, stale_after_seconds):
            return declared_state, STATE_ORIGIN_DECLARED
        return STATE_INTERRUPTED, STATE_ORIGIN_TRANSPORT_LOST

    if live:
        return STATE_UNKNOWN, STATE_ORIGIN_NEVER_DECLARED
    return STATE_TERMINATED, STATE_ORIGIN_NO_TRACE
