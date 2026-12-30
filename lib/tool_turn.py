from __future__ import annotations

import json
import os
from typing import Optional

TURN_FILENAME = "tool-turn.json"

MAX_SESSIONS = 50


def turn_path(beacon_dir: str) -> str:
    return os.path.join(str(beacon_dir), TURN_FILENAME)


def _read(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _write(path: str, data: dict) -> bool:
    try:
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, path)
        return True
    except Exception:
        return False


def begin_turn(path: str, session_key: str, at: str = "") -> int:
    key = str(session_key or "").strip()
    if not key:
        return 0
    data = _read(path)
    sessions = data.get("sessions")
    if not isinstance(sessions, dict):
        sessions = {}
    entry = sessions.get(key) if isinstance(sessions.get(key), dict) else {}
    epoch = int(entry.get("epoch") or 0) + 1
    sessions[key] = {"epoch": epoch, "at": at, "folded": []}
    if len(sessions) > MAX_SESSIONS:
        ordered = sorted(sessions.items(),
                         key=lambda kv: int((kv[1] or {}).get("epoch") or 0),
                         reverse=True)
        keep = dict(ordered[:MAX_SESSIONS])
        keep[key] = sessions[key]
        sessions = keep
    data["sessions"] = sessions
    return epoch if _write(path, data) else 0


def current_epoch(path: str, session_key: str) -> Optional[int]:
    key = str(session_key or "").strip()
    if not key:
        return None
    sessions = _read(path).get("sessions")
    if not isinstance(sessions, dict):
        return None
    entry = sessions.get(key)
    if not isinstance(entry, dict):
        return None
    epoch = entry.get("epoch")
    try:
        epoch = int(epoch)
    except Exception:
        return None
    return epoch if epoch > 0 else None


def claim_fold(path: str, session_key: str, tool_name: str) -> bool:
    key = str(session_key or "").strip()
    tool = str(tool_name or "").strip()
    if not key or not tool:
        return True
    data = _read(path)
    sessions = data.get("sessions")
    if not isinstance(sessions, dict):
        return True
    entry = sessions.get(key)
    if not isinstance(entry, dict):
        return True
    folded = entry.get("folded")
    if not isinstance(folded, list):
        folded = []
    if tool in folded:
        return False
    folded.append(tool)
    entry["folded"] = folded
    sessions[key] = entry
    data["sessions"] = sessions
    _write(path, data)
    return True


def note_degraded(path: str, tool_name: str, at: str = "") -> bool:
    tool = str(tool_name or "").strip()
    if not tool:
        return False
    try:
        data = _read(path)
        degraded = data.get("degraded")
        if not isinstance(degraded, dict):
            degraded = {}
        row = degraded.get(tool) if isinstance(degraded.get(tool), dict) else {}
        degraded[tool] = {"count": int(row.get("count") or 0) + 1,
                          "last_seen": at or row.get("last_seen") or ""}
        data["degraded"] = degraded
        return _write(path, data)
    except Exception:
        return False


def degraded_tools(path: str) -> list:
    degraded = _read(path).get("degraded")
    if not isinstance(degraded, dict):
        return []
    rows = [{"name": name, "count": int((v or {}).get("count") or 0),
             "last_seen": str((v or {}).get("last_seen") or "")}
            for name, v in degraded.items()
            if isinstance(v, dict) and name]
    rows.sort(key=lambda r: r["last_seen"], reverse=True)
    return rows


__all__ = ["TURN_FILENAME", "MAX_SESSIONS", "turn_path", "begin_turn",
           "current_epoch", "claim_fold", "note_degraded", "degraded_tools"]
