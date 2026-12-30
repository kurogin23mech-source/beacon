from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from typing import Any


LIVENESS_THRESHOLD_S = 30.0


def _parse_iso(ts: str):
    ts = (ts or "").strip()
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def poll_age_seconds(row: dict[str, Any], *, now_iso: str) -> float | None:
    now = _parse_iso(now_iso)
    last = _parse_iso(_poll_ts(row))
    if now is None or last is None:
        return None
    return max(0.0, (now - last).total_seconds())


def is_fresh(
    row: dict[str, Any],
    *,
    now_iso: str,
    threshold_s: float = LIVENESS_THRESHOLD_S,
) -> bool:
    age = poll_age_seconds(row, now_iso=now_iso)
    return age is not None and age <= threshold_s


def agent_kind_of(row: dict[str, Any]) -> str:
    agent = row.get("agent")
    if isinstance(agent, dict):
        kind = (agent.get("kind") or "").strip()
        if kind:
            return kind
    sid = str(row.get("session_id") or "")
    if sid.startswith("codex-"):
        return "codex"
    if sid.startswith("sv-"):
        return "claude-code"
    return ""


def machine_of(row: dict[str, Any]) -> str:
    mid = str(row.get("machine_id") or "").strip()
    if mid:
        return mid
    actor = row.get("actor")
    if isinstance(actor, dict):
        return str(actor.get("machine") or "").strip()
    return ""


def stable_identity_key(row: dict[str, Any]) -> tuple[str, str, str, str]:
    return (
        str(row.get("project_id") or ""),
        machine_of(row),
        str(row.get("cwd") or ""),
        agent_kind_of(row),
    )


def _poll_ts(row: dict[str, Any]) -> str:
    return str(row.get("last_poll_at") or row.get("last_active") or "")


def resolve_stable_identity(
    rows: list[dict[str, Any]],
    *,
    machine: str = "",
    cwd: str = "",
    agent_kind: str = "",
    project_id: str = "",
) -> list[dict[str, Any]]:
    def _match(row: dict[str, Any]) -> bool:
        if project_id and str(row.get("project_id") or "") != project_id:
            return False
        if machine and machine_of(row) != machine:
            return False
        if cwd and str(row.get("cwd") or "") != cwd:
            return False
        if agent_kind and agent_kind_of(row) != agent_kind:
            return False
        return True

    matched = [r for r in rows if _match(r)]
    matched.sort(key=_poll_ts, reverse=True)
    return matched


def current_sid(
    rows: list[dict[str, Any]],
    *,
    machine: str = "",
    cwd: str = "",
    agent_kind: str = "",
    project_id: str = "",
) -> str:
    ranked = resolve_stable_identity(
        rows, machine=machine, cwd=cwd, agent_kind=agent_kind,
        project_id=project_id,
    )
    return str(ranked[0].get("session_id") or "") if ranked else ""


def current_live_sid(
    rows: list[dict[str, Any]],
    *,
    now_iso: str,
    stale_threshold_s: float = LIVENESS_THRESHOLD_S,
    machine: str = "",
    cwd: str = "",
    agent_kind: str = "",
    project_id: str = "",
) -> tuple[str, bool]:
    ranked = resolve_stable_identity(
        rows, machine=machine, cwd=cwd, agent_kind=agent_kind,
        project_id=project_id,
    )
    if not ranked:
        return "", True
    best = ranked[0]
    sid = str(best.get("session_id") or "")
    stale = not is_fresh(best, now_iso=now_iso, threshold_s=stale_threshold_s)
    return sid, stale


def describe_candidate(row: dict[str, Any]) -> str:
    kind = agent_kind_of(row) or "session"
    machine = machine_of(row) or "?"
    cwd = str(row.get("cwd") or "?")
    started = str(row.get("created_at") or "")[:16]
    pid = row.get("parent_pid")
    tail = []
    if started:
        tail.append(f"started {started}")
    if pid:
        tail.append(f"pid {pid}")
    suffix = f" ({', '.join(tail)})" if tail else ""
    return f"{kind} on {machine} in {cwd}{suffix}"


def label_rows(
    rows: list[dict[str, Any]],
    *,
    now_iso: str = "",
    stale_threshold_s: float = LIVENESS_THRESHOLD_S,
) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        project_id, machine, cwd, agent_kind = stable_identity_key(row)
        entry = {
            "session_id": str(row.get("session_id") or ""),
            "label": describe_candidate(row),
            "project_id": project_id,
            "machine": machine,
            "cwd": cwd,
            "agent_kind": agent_kind,
            "last_poll_at": _poll_ts(row),
        }
        if now_iso:
            age = poll_age_seconds(row, now_iso=now_iso)
            entry["poll_age_s"] = age
            entry["stale"] = not is_fresh(
                row, now_iso=now_iso, threshold_s=stale_threshold_s
            )
        out.append(entry)
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(prog="identity_resolve")
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("label")
    rp = sub.add_parser("resolve")
    rp.add_argument("--machine", default="")
    rp.add_argument("--cwd", default="")
    rp.add_argument("--agent-kind", default="")
    rp.add_argument("--project", default="")
    rp.add_argument(
        "--now",
        default="",
        help="ISO8601 'now' for staleness (default: current UTC).",
    )
    rp.add_argument(
        "--stale-threshold",
        type=float,
        default=LIVENESS_THRESHOLD_S,
        help=f"Seconds since last poll to call a sid stale (default {LIVENESS_THRESHOLD_S:g}).",
    )
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    raw = sys.stdin.read().strip()
    rows = json.loads(raw) if raw else []
    if not isinstance(rows, list):
        rows = []

    if args.mode == "label":
        print(json.dumps(label_rows(rows), ensure_ascii=False, indent=2))
        return 0

    now_iso = args.now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ranked = resolve_stable_identity(
        rows, machine=args.machine, cwd=args.cwd,
        agent_kind=args.agent_kind, project_id=args.project,
    )
    sid, stale = current_live_sid(
        rows, now_iso=now_iso, stale_threshold_s=args.stale_threshold,
        machine=args.machine, cwd=args.cwd, agent_kind=args.agent_kind,
        project_id=args.project,
    )
    result = {
        "current_sid": sid,
        "current_sid_stale": stale,
        "stale_threshold_s": args.stale_threshold,
        "now": now_iso,
        "candidates": label_rows(
            ranked, now_iso=now_iso, stale_threshold_s=args.stale_threshold
        ),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
