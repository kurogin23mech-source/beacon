from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any


_BUS_MJS_NEEDLES: tuple[str, ...] = ("beacon-bus:", "channel/bus.mjs")

_me_projects_memo: list[dict] | None = None


def _discovery_source() -> str:
    raw = (os.environ.get("BEACON_DISCOVERY_SOURCE") or "").strip().lower()
    if raw in ("server", "local", "auto"):
        return raw
    return "auto"


def _reset_memo_for_tests() -> None:
    global _me_projects_memo
    _me_projects_memo = None


def query_me_projects() -> list[dict]:
    global _me_projects_memo
    if _me_projects_memo is not None:
        return _me_projects_memo
    import sys as _sys
    import os as _os
    _here = _os.path.dirname(_os.path.abspath(__file__))
    _lib = _os.path.join(_here, "..", "..", "lib")
    if _lib not in _sys.path:
        _sys.path.insert(0, _lib)
    from commands import _get_api_client
    client, _config = _get_api_client()
    result = client.me_list_projects()
    if not isinstance(result, list):
        result = []
    _me_projects_memo = result
    return result


def discover_project_ids_via_server() -> list[str]:
    projects = query_me_projects()
    seen: set[str] = set()
    out: list[str] = []
    for p in projects:
        pid = (p.get("id") or "").strip()
        if pid and pid not in seen:
            seen.add(pid)
            out.append(pid)
    return out


def list_bus_bridge_processes() -> list[tuple[str, str]]:
    pids: list[str] = []
    seen: set[str] = set()
    for needle in _BUS_MJS_NEEDLES:
        try:
            proc = subprocess.run(
                ["pgrep", "-f", needle],
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
        for pid in proc.stdout.strip().split("\n"):
            if pid and pid not in seen:
                seen.add(pid)
                pids.append(pid)
    out: list[tuple[str, str]] = []
    for pid in pids:
        try:
            lsof = subprocess.run(
                ["lsof", "-p", pid],
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
        for line in lsof.stdout.split("\n"):
            parts = line.split()
            if len(parts) > 4 and parts[3] == "cwd":
                out.append((pid, parts[-1]))
                break
    return out


def discover_local_project_ids() -> list[str]:
    project_ids: set[str] = set()
    for _pid, cwd in list_bus_bridge_processes():
        cloud_path = os.path.join(cwd, ".beacon", "cloud.json")
        if not os.path.exists(cloud_path):
            continue
        try:
            with open(cloud_path) as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError):
            continue
        pid = (data.get("project_id") or "").strip()
        if pid:
            project_ids.add(pid)
    return sorted(project_ids)


def query_project_directory(
    project_id: str,
    *,
    healthy: bool = True,
    since_min: int = 5,
    timeout_seconds: int = 10,
) -> list[dict[str, Any]]:
    argv = [
        "beacon",
        "bus",
        "directory",
        "--live",
        "--json",
        "--since-min",
        str(since_min),
        "--project",
        project_id,
    ]
    if healthy:
        argv.append("--healthy")
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0:
        if healthy and "unrecognized" in proc.stderr.lower():
            return query_project_directory(
                project_id, healthy=False, since_min=since_min,
                timeout_seconds=timeout_seconds,
            )
        return []
    out = proc.stdout.strip()
    if not out:
        return []
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _annotate_with_project_meta(
    rows: list[dict[str, Any]],
    projects_meta: list[dict] | None,
) -> None:
    if not projects_meta:
        return
    name_by_id = {
        (p.get("id") or ""): (p.get("name") or "")
        for p in projects_meta
    }
    for row in rows:
        pid = row.get("project_id") or ""
        if pid and pid in name_by_id:
            row["project_name"] = name_by_id[pid]
            for p in projects_meta:
                if p.get("id") == pid:
                    row["project_role"] = p.get("role") or ""
                    break


def discover_and_aggregate(
    *,
    healthy: bool = True,
    since_min: int = 5,
) -> list[dict[str, Any]]:
    source = _discovery_source()
    rows: list[dict[str, Any]] = []
    projects_meta: list[dict] | None = None

    if source in ("server", "auto"):
        try:
            projects_meta = query_me_projects()
            project_ids = []
            seen: set[str] = set()
            for p in projects_meta:
                pid = (p.get("id") or "").strip()
                if pid and pid not in seen:
                    seen.add(pid)
                    project_ids.append(pid)
            for project_id in project_ids:
                for session in query_project_directory(
                    project_id, healthy=healthy, since_min=since_min
                ):
                    session["project_id"] = project_id
                    rows.append(session)
            _annotate_with_project_meta(rows, projects_meta)
            return rows
        except (RuntimeError, ConnectionError, ImportError) as exc:
            if source == "server":
                raise
            sys.stderr.write(
                f"discovery: server failed ({type(exc).__name__}: {exc}), "
                f"falling back to local\n"
            )

    for project_id in discover_local_project_ids():
        for session in query_project_directory(
            project_id, healthy=healthy, since_min=since_min
        ):
            session["project_id"] = project_id
            rows.append(session)
    _annotate_with_project_meta(rows, projects_meta)
    return rows


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    healthy = "--no-healthy" not in argv
    since_min = 5
    for i, a in enumerate(argv):
        if a == "--since-min" and i + 1 < len(argv):
            try:
                since_min = int(argv[i + 1])
            except ValueError:
                pass
    rows = discover_and_aggregate(healthy=healthy, since_min=since_min)
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
