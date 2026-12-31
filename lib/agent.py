from __future__ import annotations

import json
import os
import socket
from pathlib import Path
from typing import Optional


_AGENT_JSON_RELATIVE = Path(".beacon") / "agent.json"


def _agent_json_path() -> Path:
    return Path.cwd() / _AGENT_JSON_RELATIVE


def get_machine() -> str:
    return socket.gethostname() or "unknown"


def read_agent_config() -> dict:
    path = _agent_json_path()
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    return data


_KNOWN_KINDS = ("claude", "codex")


def _kind_from_env() -> str:
    v = os.environ.get("BEACON_AGENT_KIND", "").strip().lower()
    return v if v in _KNOWN_KINDS else ""


def _kind_from_config(cfg: dict) -> str:
    v = str((cfg or {}).get("kind") or "").strip().lower()
    return v if v in _KNOWN_KINDS else ""


def _kind_from_runtime_markers() -> str:
    env = os.environ
    if env.get("CLAUDECODE") or env.get("CLAUDE_CODE_ENTRYPOINT"):
        return "claude"
    if env.get("CODEX_HOME") or any(k.startswith("CODEX_") for k in env):
        return "codex"
    return ""


def _resolve_kind(cfg: dict) -> str:
    return _kind_from_env() or _kind_from_config(cfg) or _kind_from_runtime_markers()


def persist_agent_kind(kind: str, *, source: str = "manual") -> bool:
    kind = str(kind or "").strip().lower()
    if kind not in _KNOWN_KINDS:
        return False
    cfg = read_agent_config()
    cfg["kind"] = kind
    cfg["kind_source"] = source
    path = _agent_json_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        return True
    except OSError:
        return False


def _base_agent_name() -> str:
    cfg = read_agent_config()
    name = cfg.get("name")
    if isinstance(name, str) and name.strip():
        return name.strip()
    kind = _resolve_kind(cfg)
    if kind:
        return f"{get_machine()}-{kind}"
    return get_machine()


def _child_suffix() -> Optional[str]:
    parent = os.environ.get("BEACON_AGENT_PARENT", "").strip()
    if not parent:
        return None
    child_id = os.environ.get("BEACON_AGENT_CHILD_ID", "").strip()
    if child_id:
        return child_id
    return f"dispatch-{os.getpid()}"


def get_agent() -> str:
    suffix = _child_suffix()
    if suffix is not None:
        parent = os.environ.get("BEACON_AGENT_PARENT", "").strip()
        return f"{parent}.{suffix}"
    return _base_agent_name()


def get_actor() -> dict:
    return {"machine": get_machine(), "agent": get_agent()}


__all__ = [
    "get_actor",
    "get_agent",
    "get_machine",
    "persist_agent_kind",
    "read_agent_config",
]
