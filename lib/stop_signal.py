from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

STOP_CHANNEL = "stop-signal"

PAYLOAD_KIND_STOP = "stop"
PAYLOAD_KIND_RESUME = "resume"

SCOPE_SCOPED = "scoped"
SCOPE_GLOBAL = "global"
_VALID_SCOPES = frozenset({SCOPE_SCOPED, SCOPE_GLOBAL})

TARGET_MS = "ms"
TARGET_TASK = "task"
TARGET_SESSION = "session"
_VALID_TARGET_KINDS = frozenset({TARGET_MS, TARGET_TASK, TARGET_SESSION})

REASON_KINDS = (
    "manual",
    "build_fail",
    "deploy_fail",
    "test_fail",
    "approved_actions_violation",
    "stuck",
    "other",
)
_VALID_REASON_KINDS = frozenset(REASON_KINDS)


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_stop_payload(
    *,
    scope: str,
    issued_by_session_id: str,
    reason: str = "",
    reason_kind: str = "manual",
    target_kind: Optional[str] = None,
    target_id: Optional[str] = None,
    machine_reason: Optional[dict] = None,
    issued_at: Optional[str] = None,
) -> dict:
    if scope not in _VALID_SCOPES:
        raise ValueError(
            f"scope must be one of {sorted(_VALID_SCOPES)}, got {scope!r}"
        )
    if not issued_by_session_id:
        raise ValueError("issued_by_session_id is required")
    if reason_kind not in _VALID_REASON_KINDS:
        raise ValueError(
            f"reason_kind must be one of {sorted(_VALID_REASON_KINDS)}, "
            f"got {reason_kind!r}"
        )

    payload: dict[str, Any] = {
        "kind": PAYLOAD_KIND_STOP,
        "scope": scope,
        "reason": reason or "",
        "reason_kind": reason_kind,
        "issued_by_session_id": issued_by_session_id,
        "issued_at": issued_at or _utcnow_iso(),
    }

    if scope == SCOPE_SCOPED:
        if not target_kind or not target_id:
            raise ValueError(
                "scope=scoped requires target_kind and target_id "
                "(use scope=global for project-wide halt)"
            )
        if target_kind not in _VALID_TARGET_KINDS:
            raise ValueError(
                f"target_kind must be one of {sorted(_VALID_TARGET_KINDS)}, "
                f"got {target_kind!r}"
            )
        payload["target"] = {"kind": target_kind, "id": target_id}
    else:
        if target_kind or target_id:
            raise ValueError(
                "scope=global must not carry target_kind/target_id"
            )

    if machine_reason is not None:
        if not isinstance(machine_reason, dict):
            raise ValueError("machine_reason must be a dict if provided")
        payload["machine_reason"] = machine_reason

    return payload


def build_resume_payload(
    *,
    scope: str,
    issued_by_session_id: str,
    reason: str = "",
    target_kind: Optional[str] = None,
    target_id: Optional[str] = None,
    issued_at: Optional[str] = None,
) -> dict:
    if scope not in _VALID_SCOPES:
        raise ValueError(
            f"scope must be one of {sorted(_VALID_SCOPES)}, got {scope!r}"
        )
    if not issued_by_session_id:
        raise ValueError("issued_by_session_id is required")

    payload: dict[str, Any] = {
        "kind": PAYLOAD_KIND_RESUME,
        "scope": scope,
        "reason": reason or "",
        "issued_by_session_id": issued_by_session_id,
        "issued_at": issued_at or _utcnow_iso(),
    }
    if scope == SCOPE_SCOPED:
        if not target_kind or not target_id:
            raise ValueError(
                "scope=scoped requires target_kind and target_id"
            )
        if target_kind not in _VALID_TARGET_KINDS:
            raise ValueError(
                f"target_kind must be one of {sorted(_VALID_TARGET_KINDS)}, "
                f"got {target_kind!r}"
            )
        payload["target"] = {"kind": target_kind, "id": target_id}
    else:
        if target_kind or target_id:
            raise ValueError(
                "scope=global must not carry target_kind/target_id"
            )
    return payload


def parse_stop_event(event: dict) -> Optional[dict]:
    if not isinstance(event, dict):
        return None
    if event.get("channel") != STOP_CHANNEL:
        return None
    payload = event.get("payload") or {}
    if not isinstance(payload, dict):
        return None
    if payload.get("kind") != PAYLOAD_KIND_STOP:
        return None
    scope = payload.get("scope")
    if scope not in _VALID_SCOPES:
        return None
    issued_by = payload.get("issued_by_session_id") or ""
    if not issued_by:
        return None

    record: dict[str, Any] = {
        "scope": scope,
        "reason": payload.get("reason") or "",
        "reason_kind": payload.get("reason_kind") or "other",
        "issued_by_session_id": issued_by,
        "issued_at": payload.get("issued_at") or "",
        "event_id": event.get("event_id") or "",
        "raw_event": event,
    }

    if scope == SCOPE_SCOPED:
        target = payload.get("target") or {}
        if not isinstance(target, dict):
            return None
        tk = target.get("kind")
        ti = target.get("id")
        if tk not in _VALID_TARGET_KINDS or not ti:
            return None
        record["target"] = {"kind": tk, "id": ti}

    if isinstance(payload.get("machine_reason"), dict):
        record["machine_reason"] = payload["machine_reason"]

    return record


def parse_resume_event(event: dict) -> Optional[dict]:
    if not isinstance(event, dict):
        return None
    if event.get("channel") != STOP_CHANNEL:
        return None
    payload = event.get("payload") or {}
    if not isinstance(payload, dict):
        return None
    if payload.get("kind") != PAYLOAD_KIND_RESUME:
        return None
    scope = payload.get("scope")
    if scope not in _VALID_SCOPES:
        return None
    issued_by = payload.get("issued_by_session_id") or ""
    if not issued_by:
        return None
    record: dict[str, Any] = {
        "scope": scope,
        "reason": payload.get("reason") or "",
        "issued_by_session_id": issued_by,
        "issued_at": payload.get("issued_at") or "",
        "event_id": event.get("event_id") or "",
        "raw_event": event,
    }
    if scope == SCOPE_SCOPED:
        target = payload.get("target") or {}
        if not isinstance(target, dict):
            return None
        tk = target.get("kind")
        ti = target.get("id")
        if tk not in _VALID_TARGET_KINDS or not ti:
            return None
        record["target"] = {"kind": tk, "id": ti}
    return record


def stop_applies_to_session(
    stop_record: dict,
    *,
    my_session_id: str,
    my_ms_id: Optional[str] = None,
    my_task_id: Optional[str] = None,
) -> bool:
    if not isinstance(stop_record, dict):
        return False
    scope = stop_record.get("scope")
    if scope == SCOPE_GLOBAL:
        return True
    if scope != SCOPE_SCOPED:
        return False
    target = stop_record.get("target") or {}
    tk = target.get("kind")
    ti = target.get("id")
    if not tk or not ti:
        return False
    if tk == TARGET_SESSION:
        return bool(my_session_id) and my_session_id == ti
    if tk == TARGET_MS:
        return bool(my_ms_id) and my_ms_id == ti
    if tk == TARGET_TASK:
        return bool(my_task_id) and my_task_id == ti
    return False


def latest_active_stops(events: list[dict]) -> list[dict]:
    state: dict[tuple, dict] = {}

    sorted_events = sorted(
        (e for e in events if isinstance(e, dict)),
        key=lambda e: e.get("created_at") or "",
    )

    for ev in sorted_events:
        if ev.get("channel") != STOP_CHANNEL:
            continue
        stop = parse_stop_event(ev)
        resume = None if stop else parse_resume_event(ev)
        record = stop or resume
        if not record:
            continue

        scope = record.get("scope")
        if scope == SCOPE_GLOBAL:
            key: tuple = ("global", "")
        else:
            target = record.get("target") or {}
            key = (target.get("kind") or "", target.get("id") or "")

        if stop:
            state[key] = stop
        else:
            state.pop(key, None)

    return sorted(state.values(), key=lambda r: r.get("issued_at") or "")


HALT_REQUEST_FILENAME = "halt-request.json"


def halt_request_path(
    session_id: str,
    *,
    beacon_dir: Optional[str] = None,
) -> str:
    import os

    base = beacon_dir or os.environ.get("BEACON_DIR", "") or ".beacon"
    return os.path.join(base, "sessions", session_id, HALT_REQUEST_FILENAME)


def write_halt_request(
    stop_record: dict,
    *,
    session_id: str,
    beacon_dir: Optional[str] = None,
) -> str:
    import json as _json
    import os
    import tempfile

    if not session_id:
        raise ValueError("session_id is required")
    if not isinstance(stop_record, dict):
        raise TypeError("stop_record must be a dict")

    path = halt_request_path(session_id, beacon_dir=beacon_dir)
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)

    body = {
        k: v for k, v in stop_record.items()
        if k != "raw_event"
    }
    body.setdefault("received_at", _utcnow_iso())

    fd, tmp = tempfile.mkstemp(prefix=".halt-request.", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            _json.dump(body, f, ensure_ascii=False, indent=2, sort_keys=True)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def read_halt_request(
    session_id: str,
    *,
    beacon_dir: Optional[str] = None,
) -> Optional[dict]:
    import json as _json
    import os

    if not session_id:
        return None
    path = halt_request_path(session_id, beacon_dir=beacon_dir)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = _json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def acknowledge_halt_request(
    session_id: str,
    *,
    beacon_dir: Optional[str] = None,
    note: str = "",
) -> bool:
    import json as _json
    import os
    import tempfile

    data = read_halt_request(session_id, beacon_dir=beacon_dir)
    if data is None:
        return False
    data["acknowledged_at"] = _utcnow_iso()
    if note:
        data["acknowledgement_note"] = note

    path = halt_request_path(session_id, beacon_dir=beacon_dir)
    parent = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(prefix=".halt-request.", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            _json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True


def clear_halt_request(
    session_id: str,
    *,
    beacon_dir: Optional[str] = None,
) -> bool:
    import os

    if not session_id:
        return False
    path = halt_request_path(session_id, beacon_dir=beacon_dir)
    if not os.path.exists(path):
        return False
    try:
        os.unlink(path)
        return True
    except OSError:
        return False


def process_inbox_events(
    events: list[dict],
    *,
    session_id: str,
    ms_id: Optional[str] = None,
    task_id: Optional[str] = None,
    beacon_dir: Optional[str] = None,
) -> Optional[dict]:
    if not session_id:
        return None

    sorted_events = sorted(
        (e for e in events or [] if isinstance(e, dict)),
        key=lambda e: e.get("created_at") or "",
    )

    pending_stop: Optional[dict] = None
    cleared = False
    for ev in sorted_events:
        if ev.get("channel") != STOP_CHANNEL:
            continue
        stop = parse_stop_event(ev)
        if stop and stop_applies_to_session(
            stop, my_session_id=session_id,
            my_ms_id=ms_id, my_task_id=task_id,
        ):
            pending_stop = stop
            cleared = False
            continue
        resume = parse_resume_event(ev)
        if resume:
            scope = resume.get("scope")
            if scope == SCOPE_GLOBAL:
                pending_stop = None
                cleared = True
                continue
            target = resume.get("target") or {}
            if scope == SCOPE_SCOPED:
                pretend_stop = {
                    "scope": SCOPE_SCOPED,
                    "target": target,
                }
                if stop_applies_to_session(
                    pretend_stop, my_session_id=session_id,
                    my_ms_id=ms_id, my_task_id=task_id,
                ):
                    pending_stop = None
                    cleared = True

    if pending_stop is not None:
        write_halt_request(
            pending_stop, session_id=session_id, beacon_dir=beacon_dir,
        )
        return read_halt_request(session_id, beacon_dir=beacon_dir)
    if cleared:
        clear_halt_request(session_id, beacon_dir=beacon_dir)
    return None


def render_halt_inject(halt_request: dict) -> str:
    if not isinstance(halt_request, dict):
        return ""
    scope = halt_request.get("scope") or "?"
    reason = halt_request.get("reason") or "(no reason)"
    reason_kind = halt_request.get("reason_kind") or "other"
    sender = halt_request.get("issued_by_session_id") or "?"
    issued_at = halt_request.get("issued_at") or "?"
    received_at = halt_request.get("received_at") or "?"

    if scope == SCOPE_GLOBAL:
        target_line = "scope: GLOBAL (every active session is asked to halt)"
        resume_cmd = "beacon resume global"
    else:
        target = halt_request.get("target") or {}
        tk = target.get("kind", "?")
        ti = target.get("id", "?")
        target_line = f"scope: scoped → {tk}:{ti}"
        resume_cmd = f"beacon resume scoped --target {tk}:{ti}"

    lines = [
        "⚠ STOP SIGNAL — halt requested",
        "",
        target_line,
        f"reason_kind: {reason_kind}",
        f"reason: {reason}",
        f"from: {sender}",
        f"issued_at: {issued_at}",
        f"received_at: {received_at}",
        "",
        "Action: finish the current tool call cleanly, persist any in-progress",
        "work, then halt. Do not start new tool calls until the user clears",
        f"the halt with `{resume_cmd}` (or you explicitly override after",
        "explaining why).",
    ]
    return "\n".join(lines)


def halt_inject_needed(halt_request: Optional[dict]) -> bool:
    if not halt_request:
        return False
    return not halt_request.get("acknowledged_at")
