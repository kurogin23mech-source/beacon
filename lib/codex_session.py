from __future__ import annotations

import hashlib
import json
import os
import secrets
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path


CODEX_SESSIONS_DIR_REL = Path(".beacon") / "codex" / "sessions"


@dataclass
class CodexSession:
    session_id: str
    project_id: str
    cwd: str
    pid: int
    parent_pid: int
    beacon_bin: str = ""
    agent_kind: str = "codex"
    created_at: str = ""
    last_active: str = ""
    closed: bool = False
    last_seen: str = ""


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _user_codex_root(home: str = "") -> Path:
    base = Path(home or os.path.expanduser("~"))
    return base / ".beacon" / "codex"


def codex_session_path(project_id: str, stable_instance_key: str, home: str = "") -> Path:
    return _user_codex_root(home) / "sessions" / project_id / f"{stable_instance_key}.json"


def derive_stable_instance_key(cwd: str, parent_pid: int) -> str:
    cwd_hash = hashlib.sha256(cwd.encode("utf-8")).hexdigest()[:16]
    return f"{cwd_hash}-{parent_pid}"


def _mint_codex_session_id() -> str:
    epoch_ms = int(time.time() * 1000)
    nonce = secrets.token_hex(4)
    return f"codex-{epoch_ms}-{nonce}"


def read_codex_session(path: Path) -> CodexSession | None:
    if not path.is_file():
        return None
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or "session_id" not in data:
        return None
    return CodexSession(
        session_id=data["session_id"],
        project_id=data.get("project_id", ""),
        cwd=data.get("cwd", ""),
        pid=int(data.get("pid", 0) or 0),
        parent_pid=int(data.get("parent_pid", 0) or 0),
        beacon_bin=data.get("beacon_bin", ""),
        agent_kind=data.get("agent_kind", "codex"),
        created_at=data.get("created_at", ""),
        last_active=data.get("last_active", ""),
        closed=bool(data.get("closed", False)),
        last_seen=data.get("last_seen", ""),
    )


def write_codex_session(path: Path, session: CodexSession) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(session)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def acquire_codex_session(
    *,
    project_id: str,
    cwd: str,
    parent_pid: int,
    pid: int,
    beacon_bin: str = "",
    home: str = "",
) -> CodexSession:
    key = derive_stable_instance_key(cwd, parent_pid)
    path = codex_session_path(project_id, key, home=home)
    now = _now_iso()

    existing = read_codex_session(path)
    if existing is not None and not existing.closed:
        existing.pid = pid
        existing.last_active = now
        if beacon_bin:
            existing.beacon_bin = beacon_bin
        write_codex_session(path, existing)
        return existing

    if existing is not None and existing.closed:
        archive = path.with_suffix(".json.closed")
        try:
            path.rename(archive)
        except OSError:
            pass

    session = CodexSession(
        session_id=_mint_codex_session_id(),
        project_id=project_id,
        cwd=cwd,
        pid=pid,
        parent_pid=parent_pid,
        beacon_bin=beacon_bin,
        agent_kind="codex",
        created_at=now,
        last_active=now,
        closed=False,
        last_seen="",
    )
    write_codex_session(path, session)
    return session


def heartbeat_codex_session(path: Path) -> None:
    existing = read_codex_session(path)
    if existing is None or existing.closed:
        return
    existing.last_active = _now_iso()
    write_codex_session(path, existing)


def close_codex_session(path: Path, *, reason: str = "shutdown") -> None:
    existing = read_codex_session(path)
    if existing is None:
        return
    existing.closed = True
    existing.last_seen = _now_iso()
    write_codex_session(path, existing)


__all__ = [
    "CodexSession",
    "acquire_codex_session",
    "close_codex_session",
    "codex_session_path",
    "derive_stable_instance_key",
    "heartbeat_codex_session",
    "read_codex_session",
    "write_codex_session",
]
