from __future__ import annotations

import datetime as _dt


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def current_actor() -> str:
    import os as _os
    if _os.environ.get("BEACON_CLAUDE_CODE") == "1":
        return "claude"
    try:
        import subprocess
        r = subprocess.run(["git", "config", "user.email"],
                           capture_output=True, text=True, timeout=2)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except Exception:
        pass
    return _os.environ.get("USER", _os.environ.get("USERNAME", "unknown"))


def next_suffixed_id(existing_ids, prefix: str) -> str:
    if not prefix:
        raise ValueError("prefix must be a non-empty string")
    plen = len(prefix)
    max_id = 0
    for raw in existing_ids:
        if isinstance(raw, str) and raw.startswith(prefix):
            try:
                max_id = max(max_id, int(raw[plen:]))
            except ValueError:
                pass
    return f"{prefix}{max_id + 1}"


CANCELLED_STATUS = "cancelled"


def stamp_cancel(record: dict, *, reason: str = "", actor: str = "",
                 at: str = "", outcome: str = "",
                 acknowledge: bool = False, exempt: str = "",
                 verb: str = "cancel") -> dict:
    import terminal_gate
    reason = terminal_gate.require_audit(
        verb, reason=reason, acknowledge=acknowledge, exempt=exempt)
    record["status"] = CANCELLED_STATUS
    meta = record.setdefault("meta", {})
    meta["cancelled_at"] = at or now_iso()
    meta["cancelled_by"] = actor or current_actor()
    meta["cancel_reason"] = reason
    if outcome:
        meta["cancel_outcome"] = outcome
    return record


def record_audit_event(log: list, *, kind: str, reason: str = "",
                       actor: str = "", at: str = "", **fields) -> dict:
    if not kind:
        raise ValueError("kind must be a non-empty string")
    event = {
        "kind": kind,
        "actor": actor or current_actor(),
        "at": at or now_iso(),
    }
    if reason:
        event["reason"] = reason
    event.update(fields)
    log.append(event)
    return event
