from __future__ import annotations

import datetime
from typing import Optional

DEFAULT_CADENCE_MINUTES = 60


def _parse_dt(value) -> Optional[datetime.datetime]:
    if not value or not str(value).strip():
        return None
    txt = str(value).strip().replace("Z", "+00:00")
    try:
        dt = datetime.datetime.fromisoformat(txt)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


FAILURE_BACKOFF_CAP_MINUTES = 60


def _backoff_minutes(failures: int) -> int:
    if failures <= 0:
        return 0
    return min(2 ** (failures - 1), FAILURE_BACKOFF_CAP_MINUTES)


def failure_backoff_active(meta: dict, now, *, key: str = "fire") -> bool:
    meta = meta or {}
    failures = 0
    try:
        failures = int(meta.get(f"{key}_failures") or 0)
    except (TypeError, ValueError):
        return False
    if failures <= 0:
        return False
    last = _parse_dt(meta.get(f"{key}_last_failed_at"))
    if last is None:
        return False
    now_dt = now if isinstance(now, datetime.datetime) else _parse_dt(now)
    if now_dt is None:
        return False
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=datetime.timezone.utc)
    wait = datetime.timedelta(minutes=_backoff_minutes(failures))
    return now_dt < last + wait


def record_failure(meta: dict, now_iso: str, *, key: str = "fire") -> int:
    try:
        failures = int(meta.get(f"{key}_failures") or 0)
    except (TypeError, ValueError):
        failures = 0
    failures += 1
    meta[f"{key}_failures"] = failures
    meta[f"{key}_last_failed_at"] = now_iso
    return failures


def clear_failure(meta: dict, *, key: str = "fire") -> None:
    meta.pop(f"{key}_failures", None)
    meta.pop(f"{key}_last_failed_at", None)


ENVELOPE_PRESENT = "present"
ENVELOPE_ABSENT = "absent"
ENVELOPE_UNKNOWN = "unknown"


def firing_blockers(*, status: str, server_tick, envelope_state: str) -> tuple:
    blockers = []
    undetermined = []
    if (status or "") != "open":
        blockers.append(
            f"status が open ではありません (いまは {status or '(不明)'})。"
            f"`beacon operation activate <op-id>` で open にしてください")
    if not truthy(server_tick):
        blockers.append(
            "server_tick が off です。"
            "`beacon operation server-tick <op-id> --on` で opt-in してください")
    if envelope_state == ENVELOPE_ABSENT:
        blockers.append(
            "active な envelope (事前承認) が在りません。"
            "`beacon operation approve <op-id> --spec <doc-id>` で発行してください")
    elif envelope_state != ENVELOPE_PRESENT:
        undetermined.append(
            "envelope の有無を確認できませんでした (local モード / 認証 / サーバ未到達)。"
            "cloud モードで `beacon operation show <op-id>` を見てください")
    return (blockers, undetermined)


def validate_cadence_minutes(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(
            f"cadence_minutes must be int, got {type(value).__name__}")
    if value <= 0:
        raise ValueError(f"cadence_minutes must be > 0, got {value}")
    return value


def cadence_minutes(descriptor: dict,
                    default: int = DEFAULT_CADENCE_MINUTES) -> int:
    raw = (descriptor or {}).get("cadence_minutes")
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return default
    return val if val > 0 else default


def is_due(descriptor: dict, now,
           default_cadence: int = DEFAULT_CADENCE_MINUTES) -> bool:
    descriptor = descriptor or {}
    if not descriptor.get("enabled"):
        return False
    now_dt = now if isinstance(now, datetime.datetime) else _parse_dt(now)
    if now_dt is None:
        return False
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=datetime.timezone.utc)
    last = _parse_dt(descriptor.get("last_fired_at"))
    if last is None:
        return True
    elapsed = now_dt - last
    return elapsed >= datetime.timedelta(minutes=cadence_minutes(descriptor, default_cadence))


def select_due(descriptors: list, now,
               default_cadence: int = DEFAULT_CADENCE_MINUTES) -> list:
    return [d for d in (descriptors or []) if is_due(d, now, default_cadence)]


def truthy(value) -> bool:
    return value is True or (isinstance(value, str)
                             and value.strip().lower() in ("1", "true", "yes"))
