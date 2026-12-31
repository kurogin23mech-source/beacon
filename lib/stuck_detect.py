from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

import stop_signal as _stop


DEFAULT_TIMEOUT_MINUTES = 30


def _parse_iso(ts: str) -> Optional[datetime]:
    if not ts:
        return None
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except (ValueError, TypeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


@dataclass
class SessionTelemetry:
    session_id: str
    last_active: str = ""
    ms_id: str = ""
    task_id: str = ""
    ignore: bool = False


def find_stuck_sessions(
    telemetry: list[SessionTelemetry],
    *,
    now: datetime,
    timeout_minutes: int = DEFAULT_TIMEOUT_MINUTES,
) -> list[SessionTelemetry]:
    if timeout_minutes <= 0:
        raise ValueError("timeout_minutes must be > 0")

    threshold = now - timedelta(minutes=timeout_minutes)
    out: list[SessionTelemetry] = []
    for t in telemetry:
        if t.ignore:
            continue
        if not t.session_id:
            continue
        dt = _parse_iso(t.last_active)
        if dt is None:
            continue
        if dt > now:
            continue
        if dt <= threshold:
            out.append(t)
    return out


def build_stuck_signal(
    telemetry: SessionTelemetry,
    *,
    issued_by_session_id: str,
    now: Optional[datetime] = None,
    timeout_minutes: int = DEFAULT_TIMEOUT_MINUTES,
) -> dict:
    if not issued_by_session_id:
        raise ValueError("issued_by_session_id is required")
    if not telemetry or not telemetry.session_id:
        raise ValueError("telemetry must include session_id")

    now = now or datetime.now(timezone.utc)
    last_dt = _parse_iso(telemetry.last_active)
    idle_seconds = (
        int((now - last_dt).total_seconds()) if last_dt else -1
    )

    machine_reason = {
        "detector": "stuck",
        "timeout_minutes": timeout_minutes,
        "last_active": telemetry.last_active or "",
        "idle_seconds": idle_seconds,
    }
    if telemetry.ms_id:
        machine_reason["ms_id"] = telemetry.ms_id
    if telemetry.task_id:
        machine_reason["task_id"] = telemetry.task_id

    reason = (
        f"session idle > {timeout_minutes} min "
        f"(last_active={telemetry.last_active or '?'})"
    )

    return _stop.build_stop_payload(
        scope=_stop.SCOPE_SCOPED,
        issued_by_session_id=issued_by_session_id,
        target_kind=_stop.TARGET_SESSION,
        target_id=telemetry.session_id,
        reason=reason,
        reason_kind="stuck",
        machine_reason=machine_reason,
        issued_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
