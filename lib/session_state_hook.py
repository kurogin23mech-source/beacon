from __future__ import annotations

from typing import Optional

import bus_liveness

_EVENT_STATE_MAP = {
    "UserPromptSubmit": bus_liveness.STATE_RUNNING,
    "PreToolUse": bus_liveness.STATE_RUNNING,
    "PostToolUse": bus_liveness.STATE_RUNNING,
    "Notification": bus_liveness.STATE_AWAITING_HUMAN,
    "Stop": bus_liveness.STATE_IDLE,
    "SessionEnd": bus_liveness.STATE_TERMINATED,
}


def event_to_declared_state(event_name) -> Optional[str]:
    if not event_name:
        return None
    return _EVENT_STATE_MAP.get(str(event_name))


_IDLE_NOTIFICATION_MARKER = "waiting for your input"

ASK_TOOL_NAME = "AskUserQuestion"


def is_idle_notification(message) -> bool:
    return _IDLE_NOTIFICATION_MARKER in str(message or "").lower()


def is_genuine_awaiting_human(marker) -> bool:
    if not isinstance(marker, dict):
        return False
    if marker.get("declared_state") != bus_liveness.STATE_AWAITING_HUMAN:
        return False
    return not is_idle_notification(marker.get("state_detail"))


def is_contaminated_awaiting_human(marker) -> bool:
    if not isinstance(marker, dict):
        return False
    if marker.get("declared_state") != bus_liveness.STATE_AWAITING_HUMAN:
        return False
    return is_idle_notification(marker.get("state_detail"))


def repair_contaminated_marker(marker) -> Optional[dict]:
    if not is_contaminated_awaiting_human(marker):
        return None
    repaired = dict(marker)
    repaired["declared_state"] = bus_liveness.STATE_IDLE
    repaired.pop("state_detail", None)
    repaired["source_event"] = "beacon-repair-e6582"
    return repaired


def ask_question_detail(tool_input) -> str:
    try:
        questions = (tool_input or {}).get("questions") or []
        q = str((questions[0] or {}).get("question") or "").strip()
        return q[:200]
    except Exception:
        return ""


def build_state_marker(event_name, now_iso, prev_marker=None, *, detail="",
                       tool_name="") -> Optional[dict]:
    state = event_to_declared_state(event_name)
    if state is None:
        return None
    if (str(event_name) == "PreToolUse"
            and str(tool_name or "") == ASK_TOOL_NAME):
        state = bus_liveness.STATE_AWAITING_HUMAN
    if str(event_name) == "Notification" and is_idle_notification(detail):
        prev = prev_marker if isinstance(prev_marker, dict) else {}
        if is_genuine_awaiting_human(prev):
            return None
        state = bus_liveness.STATE_IDLE
        detail = ""
    state_since = now_iso
    if isinstance(prev_marker, dict) and prev_marker.get("declared_state") == state:
        state_since = prev_marker.get("state_since") or now_iso
    marker = {
        "declared_state": state,
        "declared_at": now_iso,
        "state_since": state_since,
        "source_event": str(event_name),
    }
    clean_detail = detail.strip() if isinstance(detail, str) else ""
    if state == bus_liveness.STATE_AWAITING_HUMAN and clean_detail:
        marker["state_detail"] = clean_detail
    return marker
