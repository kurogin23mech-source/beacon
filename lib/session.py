from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import agent as _agent


ENV_SESSION_ID = "CLAUDE_CODE_SESSION_ID"

_SESSION_JSON_RELATIVE = Path(".beacon") / "session.json"
_CLOUD_JSON_RELATIVE = Path(".beacon") / "cloud.json"
_BRIDGES_DIR_RELATIVE = Path(".beacon") / "bridges"

def _beacon_dir() -> Path:
    override = os.environ.get("BEACON_PROJECT_FILE", "").strip()
    if override:
        return Path(override).expanduser().parent
    return Path.cwd() / ".beacon"



ENV_FORCE_MINT = "BEACON_FORCE_MINT"

_DEFAULT_FRESHNESS_SECONDS = 3600
_DEFAULT_CLOUD_DEBOUNCE_SECONDS = 30
_DEFAULT_CLOUD_MINT_TTL_SECONDS = 300

_SLUG_NORMALIZE_RE = re.compile(r"-{2,}")

_LOCAL_ONLY_FIELDS = ("cloud_synced_at",)


def _session_json_path() -> Path:
    return _beacon_dir() / _SESSION_JSON_RELATIVE.name


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _freshness_threshold() -> int:
    raw = os.environ.get("BEACON_SESSION_FRESH_SECONDS", "").strip()
    if raw:
        try:
            v = int(raw)
            if v > 0:
                return v
        except ValueError:
            pass
    return _DEFAULT_FRESHNESS_SECONDS


def _cloud_debounce_seconds() -> int:
    raw = os.environ.get("BEACON_SESSION_CLOUD_DEBOUNCE_SECONDS", "").strip()
    if raw:
        try:
            v = int(raw)
            if v >= 0:
                return v
        except ValueError:
            pass
    return _DEFAULT_CLOUD_DEBOUNCE_SECONDS


def _cloud_mint_cache_ttl_seconds() -> int:
    raw = os.environ.get("BEACON_SESSION_CLOUD_MINT_TTL_SECONDS", "").strip()
    if raw:
        try:
            v = int(raw)
            if v >= 0:
                return v
        except ValueError:
            pass
    return _DEFAULT_CLOUD_MINT_TTL_SECONDS


def _slugify(name: str) -> str:
    s = (name or "").lower().strip()
    cleaned = "".join(c if c.isalnum() else "-" for c in s)
    cleaned = _SLUG_NORMALIZE_RE.sub("-", cleaned).strip("-")
    return cleaned or "unknown"


def _detect_harness() -> str:
    if os.environ.get("CLAUDECODE") == "1":
        version = os.environ.get("AI_AGENT", "").strip()
        return version or "claude-code"
    term = os.environ.get("TERM_PROGRAM", "").strip().lower()
    if term:
        return f"shell-{term}"
    return "shell"


def _mint_session_id(actor: dict) -> str:
    agent_name = (actor or {}).get("agent") or (actor or {}).get("machine") or "unknown"
    slug = _slugify(agent_name)
    epoch_ms = int(time.time() * 1000)
    nonce = secrets.token_hex(4)
    return f"{slug}-{epoch_ms}-{nonce}"


def _is_cloud_mode() -> bool:
    if os.environ.get("BEACON_CLOUD") == "1":
        return True
    return (_beacon_dir() / _CLOUD_JSON_RELATIVE.name).exists()


def _should_cloud_sync(last_sync_iso: str) -> bool:
    if not last_sync_iso:
        return True
    last = _parse_iso_utc(last_sync_iso)
    if last is None:
        return True
    elapsed = (datetime.now(timezone.utc) - last).total_seconds()
    return elapsed >= _cloud_debounce_seconds()


def fork_idle_threshold_seconds() -> float:
    try:
        return float(os.environ.get("BEACON_FORK_IDLE_THRESHOLD_S") or 300)
    except ValueError:
        return 300.0


def _parse_iso_utc(raw: str):
    if not raw:
        return None
    try:
        stamp = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp


def _is_fresh(last_active_iso: str, now_iso: str, threshold_seconds: int) -> bool:
    if not last_active_iso:
        return False
    last = _parse_iso_utc(last_active_iso)
    now = _parse_iso_utc(now_iso)
    if last is None or now is None:
        return False
    delta = (now - last).total_seconds()
    return 0 <= delta <= threshold_seconds


def _env_session_id() -> str:
    raw = os.environ.get(ENV_SESSION_ID, "")
    stripped = raw.strip() if raw else ""
    return stripped


def read_session() -> dict:
    path = _session_json_path()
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


def write_session(data: dict) -> None:
    path = _session_json_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


ENV_USE_CLOUD_FIRST = "BEACON_USE_CLOUD_FIRST_SESSION"
ENV_PARENT_PID = "BEACON_PARENT_PID"

_in_cloud_first_mint: ContextVar[bool] = ContextVar(
    "_in_cloud_first_mint", default=False,
)

_MACHINE_JSON_REL = ".beacon/machine.json"


def _machine_json_path() -> Path:
    home = os.environ.get("HOME") or os.environ.get("USERPROFILE") or ""
    return Path(home) / _MACHINE_JSON_REL


def _read_machine_cache() -> dict:
    p = _machine_json_path()
    if not p.exists():
        return {}
    try:
        with p.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except (json.JSONDecodeError, OSError):
        pass
    return {}


def _write_machine_cache(machine_id: str, fingerprint: str) -> None:
    p = _machine_json_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(
            {
                "machine_id": machine_id,
                "fingerprint": fingerprint,
                "cached_at": _now_iso(),
            },
            f,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        f.write("\n")
    os.replace(tmp, p)


def _harness_session_anchor() -> int:
    raw = _env_session_id()
    if not raw:
        return 0
    digest = hashlib.sha256(raw.encode("utf-8")).digest()
    folded = int.from_bytes(digest[:4], "big") & 0x7FFFFFFF
    return folded | 0x40000000


def _resolve_parent_pid() -> int:
    raw = os.environ.get(ENV_PARENT_PID, "").strip()
    if raw:
        try:
            v = int(raw)
            if v > 0:
                return v
        except ValueError:
            pass
    anchor = _harness_session_anchor()
    if anchor:
        return anchor
    getsid = getattr(os, "getsid", None)
    if getsid is not None:
        try:
            sid = getsid(0)
            if sid > 0:
                return sid
        except OSError:
            pass
    return 0


def _cloud_mint_cache_hit(
    project_id: str, machine_id: str, parent_pid: int,
) -> Optional[dict]:
    ttl = _cloud_mint_cache_ttl_seconds()
    if ttl <= 0:
        return None
    existing = read_session()
    if not existing:
        return None
    sid = (existing.get("session_id") or "").strip()
    if not sid:
        return None
    if (existing.get("machine_id") or "") != machine_id:
        return None
    if int(existing.get("parent_pid") or 0) != parent_pid:
        return None
    if existing.get("source") != "server_minted":
        return None
    now = _now_iso()
    if not _is_fresh(existing.get("last_cloud_heartbeat_sent_at", ""), now, ttl):
        return None
    return {**existing, "last_active": now, "minted": False}


def get_or_mint_session_via_server() -> dict:
    _mint_guard_token = _in_cloud_first_mint.set(True)
    try:
        return _get_or_mint_session_via_server_impl()
    finally:
        _in_cloud_first_mint.reset(_mint_guard_token)


def _get_or_mint_session_via_server_impl() -> dict:
    cloud_path = _beacon_dir() / _CLOUD_JSON_RELATIVE.name
    if not cloud_path.exists():
        raise RuntimeError("cloud.json not found (local-mode project?)")
    with cloud_path.open("r", encoding="utf-8") as f:
        cloud_cfg = json.load(f)
    project_id = (cloud_cfg.get("project_id") or "").strip()
    if not project_id:
        raise RuntimeError("project_id missing from cloud.json")

    actor = _agent.get_actor()
    fingerprint = actor.get("machine") or actor.get("agent") or "unknown"

    cached_machine = _read_machine_cache()
    machine_id = (cached_machine.get("machine_id") or "").strip()
    parent_pid = _resolve_parent_pid()
    if parent_pid <= 0:
        raise RuntimeError("could not resolve parent_pid")

    if machine_id and cached_machine.get("fingerprint") == fingerprint:
        cached_sid = _cloud_mint_cache_hit(project_id, machine_id, parent_pid)
        if cached_sid is not None:
            return cached_sid

    import commands as _commands
    client, _config = _commands._get_api_client()

    if not machine_id or cached_machine.get("fingerprint") != fingerprint:
        resp = client.me_upsert_machine(
            fingerprint,
            hostname=actor.get("machine") or "",
            agent=actor.get("agent") or "",
        )
        machine_id = (resp.get("machine_id") or "").strip()
        if not machine_id:
            raise RuntimeError("server returned no machine_id")
        _write_machine_cache(machine_id, fingerprint)
        cached_sid = _cloud_mint_cache_hit(project_id, machine_id, parent_pid)
        if cached_sid is not None:
            return cached_sid

    heartbeat = client.me_heartbeat(
        project_id, machine_id, parent_pid,
        cwd=str(Path.cwd()),
        agent={"kind": "claude-code", "machine_id": machine_id},
    )
    sid = (heartbeat.get("session_id") or "").strip()
    if not sid:
        raise RuntimeError("server returned no session_id")

    now = _now_iso()
    payload = {
        "session_id": sid,
        "actor": actor,
        "created_at": heartbeat.get("created_at") or now,
        "last_active": now,
        "last_cloud_heartbeat_sent_at": now,
        "harness": _detect_harness(),
        "source": "server_minted",
        "machine_id": machine_id,
        "parent_pid": parent_pid,
    }
    write_session(payload)
    return {**payload, "minted": bool(heartbeat.get("minted"))}


def get_or_mint_session() -> dict:
    existing = read_session()
    now = _now_iso()
    actor = _agent.get_actor()

    if os.environ.get(ENV_USE_CLOUD_FIRST) == "1":
        try:
            return get_or_mint_session_via_server()
        except BaseException:
            if os.environ.get("BEACON_DEBUG") == "1":
                import traceback as _tb
                _tb.print_exc()

    if os.environ.get(ENV_FORCE_MINT) == "1":
        return mint_fresh_session()

    env_sid = _env_session_id()
    if env_sid:
        if existing and existing.get("session_id") == env_sid:
            return {**existing, "minted": False}
        payload = {
            "session_id": env_sid,
            "actor": actor,
            "created_at": now,
            "last_active": now,
            "harness": _detect_harness(),
            "source": "claude_code_env",
        }
        write_session(payload)
        return {**payload, "minted": True}

    claim = find_my_bridge_claim()
    if claim.get("session_id"):
        return {
            "session_id": claim["session_id"],
            "actor": actor,
            "created_at": claim.get("started_at", now),
            "last_active": now,
            "harness": _detect_harness(),
            "source": "bridges_pid_tree",
            "minted": False,
        }

    threshold = _freshness_threshold()
    if (
        existing
        and existing.get("session_id")
        and _is_fresh(existing.get("last_active", ""), now, threshold)
    ):
        return {**existing, "minted": False}

    payload = {
        "session_id": _mint_session_id(actor),
        "actor": actor,
        "created_at": now,
        "last_active": now,
        "harness": _detect_harness(),
        "source": "minted",
    }
    write_session(payload)
    return {**payload, "minted": True}


def mint_fresh_session() -> dict:
    if os.environ.get("BEACON_WARN_LEGACY_MINT") == "1":
        import warnings
        warnings.warn(
            "session.mint_fresh_session is scheduled for removal at v0.33.0"
            " hard cut (ms-62 e-1511). Enable BEACON_USE_CLOUD_FIRST_SESSION=1"
            " to migrate to the server-side identity tuple path.",
            DeprecationWarning,
            stacklevel=2,
        )
    now = _now_iso()
    actor = _agent.get_actor()
    payload = {
        "session_id": _mint_session_id(actor),
        "actor": actor,
        "created_at": now,
        "last_active": now,
        "harness": _detect_harness(),
        "source": "minted_fresh",
    }
    write_session(payload)
    return {**payload, "minted": True}


def _cloud_sync(payload: dict) -> bool:
    try:
        from auth import load_credentials
        if load_credentials() is None:
            return False
        import commands as _commands
        client, config = _commands._get_api_client()
        body = {k: v for k, v in payload.items() if k not in _LOCAL_ONLY_FIELDS and v is not None}
        client.upsert_session(config["project_id"], payload["session_id"], body)
        return True
    except BaseException:
        if os.environ.get("BEACON_DEBUG") == "1":
            import traceback as _tb
            _tb.print_exc()
        return False


def update_last_active() -> dict:
    import warnings
    warnings.warn(
        "session.update_last_active is deprecated post Option C (ms-54 e-1319);"
        " the bridge poll loop is the truth source for heartbeat. Use"
        " session.get_session_id() for a pure read.",
        DeprecationWarning,
        stacklevel=2,
    )
    session = get_or_mint_session()
    session.pop("minted", None)
    return session


def get_session_id() -> str:
    return get_or_mint_session()["session_id"]


_BRIDGE_CLAIM_RELATIVE = Path(".beacon") / "bridge.json"


def _bridge_claim_path() -> Path:
    return _beacon_dir() / _BRIDGE_CLAIM_RELATIVE.name


def _bridges_dir() -> Path:
    return _beacon_dir() / _BRIDGES_DIR_RELATIVE.name


def _pid_alive(pid: int) -> bool:
    from pid_liveness import pid_alive
    return pid_alive(pid)


def _get_ancestor_pids(start_pid: int | None = None, max_depth: int = 20) -> set:
    import subprocess
    if start_pid is None:
        start_pid = os.getpid()
    pids = {start_pid}
    pid = start_pid
    for _ in range(max_depth):
        try:
            result = subprocess.run(
                ["ps", "-o", "ppid=", "-p", str(pid)],
                capture_output=True, text=True, timeout=2,
            )
            ppid_str = result.stdout.strip()
            ppid = int(ppid_str) if ppid_str else 0
        except (subprocess.SubprocessError, ValueError, OSError):
            break
        if ppid <= 1:
            break
        pids.add(ppid)
        pid = ppid
    return pids


def _read_claims_from_dir(bridges_dir: Path) -> list:
    claims = []
    if bridges_dir.exists() and bridges_dir.is_dir():
        for f in sorted(bridges_dir.glob("*.json")):
            try:
                with f.open("r", encoding="utf-8") as fp:
                    data = json.load(fp)
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, dict) and data.get("session_id"):
                claims.append(data)
    return claims


def _in_linked_worktree() -> bool:
    try:
        return (Path.cwd() / ".git").is_file()
    except OSError:
        return False


def _sibling_worktree_bridges_dirs() -> list:
    import subprocess
    try:
        out = subprocess.run(
            ["git", "worktree", "list", "--porcelain"],
            capture_output=True, text=True, timeout=3,
        )
    except Exception:
        return []
    if out.returncode != 0:
        return []
    cwd = str(Path.cwd())
    dirs = []
    for line in out.stdout.splitlines():
        if line.startswith("worktree "):
            wt = line[len("worktree "):].strip()
            if wt and wt != cwd:
                dirs.append(Path(wt) / _BRIDGES_DIR_RELATIVE)
    return dirs


def _caller_agent_kind() -> str:
    sender = (os.environ.get("BEACON_BUS_SENDER") or "").strip()
    if sender.startswith("codex-"):
        return "codex"
    if os.environ.get("CLAUDECODE") == "1":
        return "claude-code"
    return ""


def _claim_kind_matches_caller(claim_kind: str, caller_kind: str) -> bool:
    if not claim_kind:
        return True
    if not caller_kind:
        return True
    return claim_kind == caller_kind


def _match_claim_by_pidtree(claims: list, ancestors: set, caller_kind: str = "") -> dict:
    for claim in claims:
        pid = claim.get("pid")
        if not isinstance(pid, int) or not _pid_alive(pid):
            continue
        parent_pid = claim.get("parent_pid")
        if not (isinstance(parent_pid, int) and parent_pid in ancestors):
            continue
        claim_kind = str(claim.get("agent_kind") or "").strip()
        if not _claim_kind_matches_caller(claim_kind, caller_kind):
            continue
        return claim
    return {}


def read_all_bridge_claims() -> list:
    claims = _read_claims_from_dir(_bridges_dir())
    legacy = _bridge_claim_path()
    if legacy.exists():
        try:
            with legacy.open("r", encoding="utf-8") as fp:
                data = json.load(fp)
        except (OSError, json.JSONDecodeError):
            data = None
        if isinstance(data, dict) and data.get("session_id"):
            existing_sids = {c.get("session_id") for c in claims}
            if data["session_id"] not in existing_sids:
                claims.append(data)
    return claims


def find_my_bridge_claim() -> dict:
    if os.environ.get("BEACON_WARN_LEGACY_MINT") == "1":
        import warnings
        warnings.warn(
            "session.find_my_bridge_claim (pid-tree resolver) is scheduled for"
            " removal at v0.33.0 hard cut (ms-62 e-1511). The server-side"
            " identity tuple lookup supersedes it.",
            DeprecationWarning,
            stacklevel=2,
        )
    my_ancestors = _get_ancestor_pids()
    caller_kind = _caller_agent_kind()
    match = _match_claim_by_pidtree(
        read_all_bridge_claims(), my_ancestors, caller_kind)
    if match:
        return match
    if _in_linked_worktree():
        for bdir in _sibling_worktree_bridges_dirs():
            match = _match_claim_by_pidtree(
                _read_claims_from_dir(bdir), my_ancestors, caller_kind)
            if match:
                return match
    return {}


def read_bridge_session() -> dict:
    claim = find_my_bridge_claim()
    if claim:
        return claim
    path = _bridge_claim_path()
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {}
    pid = data.get("pid")
    if isinstance(pid, int) and not _pid_alive(pid):
        return {}
    return data


def _codex_session_pointer_path() -> Path:
    return _beacon_dir() / "codex" / "receive-loop.session.json"


def read_codex_session_pointer() -> str:
    try:
        path = _codex_session_pointer_path()
        if not path.is_file():
            return ""
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return str(data.get("session_id") or "").strip()
    except Exception:
        return ""
    return ""


def resolve_active_session_id() -> str:
    if _in_cloud_first_mint.get():
        return ""
    claim = read_bridge_session()
    if claim.get("session_id"):
        return claim["session_id"]
    codex_sid = read_codex_session_pointer()
    if codex_sid and _caller_agent_kind() != "claude-code":
        return codex_sid
    return get_session_id()


__all__ = [
    "ENV_FORCE_MINT",
    "ENV_PARENT_PID",
    "ENV_SESSION_ID",
    "ENV_USE_CLOUD_FIRST",
    "find_my_bridge_claim",
    "get_or_mint_session",
    "fork_workspace",
    "list_forks",
    "get_or_mint_session_via_server",
    "get_session_id",
    "mint_fresh_session",
    "read_all_bridge_claims",
    "read_bridge_session",
    "read_codex_session_pointer",
    "read_session",
    "resolve_active_session_id",
    "update_last_active",
    "write_session",
]


def _default_worktree_runner(args: list[str], cwd: str | None = None) -> tuple[int, str, str]:
    import subprocess as _sp
    proc = _sp.run(args, cwd=cwd, capture_output=True, text=True, check=False)
    return proc.returncode, proc.stdout, proc.stderr


def fork_workspace(
    ms_id: str,
    ms_title: str,
    *,
    parent_session_id: str,
    parent_branch: str,
    parent_repo_path: Path | str,
    short_uuid: str | None = None,
    runner=None,
) -> dict:
    if not ms_id or not ms_id.startswith("ms-"):
        raise ValueError(f"ms_id must look like 'ms-<n>', got {ms_id!r}")

    parent_root = Path(parent_repo_path).resolve()
    if short_uuid is None:
        short_uuid = secrets.token_hex(3)
    branch = f"{ms_id}-fork-{short_uuid}"
    wt_path = parent_root / ".worktrees" / f"{ms_id}-fork-{short_uuid}"

    if runner is None:
        runner = _default_worktree_runner

    rc, stdout, stderr = runner(
        ["git", "worktree", "add", str(wt_path), "-b", branch],
        str(parent_root),
    )
    if rc != 0:
        raise RuntimeError(
            f"git worktree add failed (rc={rc}): {stderr.strip() or stdout.strip()}"
        )

    parent_cloud = parent_root / ".beacon" / "cloud.json"
    parent_project = parent_root / ".beacon" / "project.json"
    child_beacon_dir = wt_path / ".beacon"
    child_beacon_dir.mkdir(parents=True, exist_ok=True)
    if parent_cloud.exists():
        child_beacon_dir.joinpath("cloud.json").write_bytes(parent_cloud.read_bytes())
    if parent_project.exists():
        symlink_path = child_beacon_dir / "project.json"
        if not symlink_path.exists() and not symlink_path.is_symlink():
            symlink_path.symlink_to(parent_project)

    rc, stdout, stderr = runner(
        ["beacon", "channel", "install"],
        str(wt_path),
    )
    if rc != 0:
        channel_install_status = {"ok": False, "stderr": stderr.strip()[:500]}
    else:
        channel_install_status = {"ok": True}

    rc, stdout, stderr = runner(
        ["beacon", "status", "--json"],
        str(wt_path),
    )
    status_refresh_status = {"ok": rc == 0}
    if rc != 0:
        status_refresh_status["stderr"] = stderr.strip()[:500]

    fork_record = {
        "parent_session_id": parent_session_id,
        "parent_branch": parent_branch,
        "parent_repo_path": str(parent_root),
        "target_ms_id": ms_id,
        "target_ms_title": ms_title,
        "child_branch": branch,
        "created_at": _now_iso(),
        "channel_install": channel_install_status,
        "status_refresh": status_refresh_status,
    }
    child_beacon_dir.joinpath("fork.json").write_text(
        json.dumps(fork_record, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return {
        "worktree_path": str(wt_path),
        "branch": branch,
        "fork_record": fork_record,
    }


def _fork_idle_seconds(worktree: Path, now=None):
    try:
        rec = json.loads((worktree / ".beacon" / "session.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    stamp = _parse_iso_utc(rec.get("last_active") or "")
    if stamp is None:
        return None
    current = now or datetime.now(timezone.utc)
    return max(0.0, (current - stamp).total_seconds())


def _fork_own_session_id(worktree: Path) -> str:
    try:
        rec = json.loads(
            (worktree / ".beacon" / "session.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(rec.get("session_id") or rec.get("sid") or "")


def list_forks(repo_root: Path | str, runner=None) -> list[dict]:
    repo_root = Path(repo_root).resolve()
    if runner is None:
        runner = _default_worktree_runner

    rc, stdout, stderr = runner(
        ["git", "worktree", "list", "--porcelain"],
        str(repo_root),
    )
    if rc != 0:
        return []

    wt_paths: list[Path] = []
    for block in stdout.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("worktree "):
                wt_paths.append(Path(line[len("worktree "):]))
                break

    forks: list[dict] = []
    for wt in wt_paths:
        fj = wt / ".beacon" / "fork.json"
        if not fj.exists():
            continue
        try:
            record = json.loads(fj.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        notes_path = wt / ".beacon" / "session_notes.jsonl"
        if not notes_path.exists():
            unpromoted = 0
        else:
            try:
                with open(notes_path, "r", encoding="utf-8") as nf:
                    unpromoted = sum(1 for line in nf if line.strip())
            except OSError:
                unpromoted = None
        forks.append({
            "worktree_path": str(wt),
            "target_ms_id": record.get("target_ms_id", ""),
            "target_ms_title": record.get("target_ms_title", ""),
            "child_branch": record.get("child_branch", ""),
            "parent_session_id": record.get("parent_session_id", ""),
            "parent_branch": record.get("parent_branch", ""),
            "created_at": record.get("created_at", ""),
            "unpromoted_notes": unpromoted,
            "notes_path": str(notes_path),
            "own_session_id": _fork_own_session_id(wt),
            "idle_seconds": _fork_idle_seconds(wt),
        })
    return forks
