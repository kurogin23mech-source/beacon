from __future__ import annotations

import json
import re
from pathlib import Path

try:
    import work_base
except Exception:
    work_base = None

STATE_RELPATH = (".beacon", "untrusted-turn.json")

_STALE_HOURS = 24

ASKED_MARKER = "asked_at"

SOURCE_KEYS = ("event_id", "sender", "preview")


def make_source(event_id: str = "", sender: str = "", preview: str = "") -> dict:
    return {
        "event_id": str(event_id or ""),
        "sender": str(sender or ""),
        "preview": str(preview or ""),
    }


class _ArmStatus(str):
    __slots__ = ()

    def __bool__(self) -> bool:
        return self == ARM_OK


ARM_OK = _ArmStatus("armed")
ARM_NOOP_NO_SESSION_KEY = _ArmStatus("noop_no_session_key")
ARM_WRITE_FAILED = _ArmStatus("write_failed")


def arm_succeeded(status) -> bool:
    return status == ARM_OK

_SAFE_KEY_RE = re.compile(r"[^A-Za-z0-9_.:-]")


def _now_iso() -> str:
    if work_base is not None:
        try:
            return work_base.now_iso()
        except Exception:
            pass
    return ""


def session_key_from_hook_input(hook_input: dict) -> str:
    if not isinstance(hook_input, dict):
        return ""
    raw = hook_input.get("session_id") or ""
    return _SAFE_KEY_RE.sub("", str(raw))[:128]


def resolve_session_key(root: "str | Path", hook_input: dict = None) -> str:
    try:
        sess = json.loads(
            (Path(root) / ".beacon" / "session.json").read_text(encoding="utf-8"))
        sid = sess.get("session_id") if isinstance(sess, dict) else ""
    except Exception:
        sid = ""
    if not sid and isinstance(hook_input, dict):
        sid = hook_input.get("session_id") or ""
    return _SAFE_KEY_RE.sub("", str(sid or ""))[:128]


def _state_path(root: "str | Path") -> Path:
    return Path(root).joinpath(*STATE_RELPATH)


def _read_all(root: "str | Path") -> dict:
    try:
        data = json.loads(_state_path(root).read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def state_file_health(root: "str | Path") -> str:
    path = _state_path(root)
    try:
        if not path.exists():
            return "absent"
    except Exception:
        return "corrupt"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return "corrupt"
    return "ok" if isinstance(data, dict) else "corrupt"


def _hours_between(a_iso: str, b_iso: str) -> float:
    from datetime import datetime
    try:
        a = datetime.fromisoformat(a_iso.replace("Z", "+00:00"))
        b = datetime.fromisoformat(b_iso.replace("Z", "+00:00"))
        return abs((b - a).total_seconds()) / 3600.0
    except Exception:
        return 0.0


def _entry_timestamp(v: dict) -> str:
    if not isinstance(v, dict):
        return ""
    pend = v.get("pending")
    pend_at = pend.get("armed_at", "") if isinstance(pend, dict) else ""
    return pend_at or v.get("armed_at", "")


def _write_all(root: "str | Path", state: dict) -> bool:
    now = _now_iso()
    if now:
        pruned = {}
        for k, v in state.items():
            ts = _entry_timestamp(v)
            if ts and _hours_between(ts, now) > _STALE_HOURS:
                continue
            pruned[k] = v
        state = pruned
    path = _state_path(root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        return True
    except Exception:
        return False


def _normalize_sources(sources, event_ids) -> list:
    out: list = []
    seen: set = set()
    for s in (sources or []):
        if not isinstance(s, dict):
            continue
        eid = str(s.get("event_id") or "")
        if not eid or eid in seen:
            continue
        seen.add(eid)
        out.append(make_source(
            event_id=eid, sender=s.get("sender"), preview=s.get("preview")))
    for raw in (event_ids or []):
        eid = str(raw or "")
        if not eid or eid in seen:
            continue
        seen.add(eid)
        out.append(make_source(event_id=eid))
    return out


def arm(root: "str | Path", session_key: str, *, event_ids=None, sources=None,
        at: str = "") -> str:
    if not session_key:
        return ARM_NOOP_NO_SESSION_KEY
    state = _read_all(root)
    entry = state.get(session_key)
    prev_pending = entry.get("pending") if isinstance(entry, dict) else None
    prev_sources = prev_pending.get("sources") if isinstance(prev_pending, dict) else None
    prev_norm = _normalize_sources(list(prev_sources or []), None)
    new_sources = _normalize_sources(sources, event_ids)
    merged = _normalize_sources(prev_norm + new_sources, None)
    pending = {"armed_at": at or _now_iso(), "sources": merged}
    prev_asked = prev_pending.get(ASKED_MARKER) if isinstance(prev_pending, dict) else ""
    if prev_asked and len(merged) == len(prev_norm):
        pending[ASKED_MARKER] = prev_asked
    entry = dict(entry) if isinstance(entry, dict) else {}
    entry["pending"] = pending
    state[session_key] = entry
    return ARM_OK if _write_all(root, state) else ARM_WRITE_FAILED


def record_asked(root: "str | Path", session_key: str, tool_name: str = "") -> None:
    if not session_key:
        return
    state = _read_all(root)
    entry = state.get(session_key)
    if not isinstance(entry, dict):
        return
    pending = entry.get("pending")
    if not isinstance(pending, dict):
        return
    pending = dict(pending)
    pending[ASKED_MARKER] = _now_iso()
    if tool_name:
        pending["asked_tool"] = str(tool_name)
    entry = dict(entry)
    entry["pending"] = pending
    state[session_key] = entry
    _write_all(root, state)


def was_asked(armed_state: dict) -> bool:
    return bool(isinstance(armed_state, dict) and armed_state.get(ASKED_MARKER))


def vet(root: "str | Path", session_key: str) -> None:
    if not session_key:
        return
    state = _read_all(root)
    if session_key in state:
        del state[session_key]
        _write_all(root, state)


def _quarantine_corrupt(root: "str | Path") -> None:
    if state_file_health(root) != "corrupt":
        return
    path = _state_path(root)
    stamp = _SAFE_KEY_RE.sub("", _now_iso()) or "backup"
    try:
        path.replace(path.with_suffix(path.suffix + f".corrupt-{stamp}"))
    except Exception:
        pass
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")
    except Exception:
        pass


def disarm(root: "str | Path", session_key: str) -> None:
    if not session_key:
        return
    _quarantine_corrupt(root)
    state = _read_all(root)
    if session_key in state:
        del state[session_key]
        _write_all(root, state)


def is_armed(root: "str | Path", session_key: str) -> "dict | None":
    if not session_key:
        return None
    entry = _read_all(root).get(session_key)
    if not isinstance(entry, dict):
        return None
    pending = entry.get("pending")
    if not isinstance(pending, dict):
        return None
    sources = [s for s in (pending.get("sources") or []) if isinstance(s, dict)]
    event_ids = [s.get("event_id") for s in sources if s.get("event_id")]
    return {
        "armed_at": pending.get("armed_at", ""),
        "sources": sources,
        "event_ids": event_ids,
        "asked_at": pending.get("asked_at", ""),
    }


__all__ = [
    "STATE_RELPATH",
    "session_key_from_hook_input",
    "resolve_session_key",
    "ASKED_MARKER",
    "SOURCE_KEYS",
    "make_source",
    "ARM_OK",
    "ARM_NOOP_NO_SESSION_KEY",
    "ARM_WRITE_FAILED",
    "arm_succeeded",
    "arm",
    "record_asked",
    "was_asked",
    "vet",
    "disarm",
    "is_armed",
    "state_file_health",
]
