#!/usr/bin/env python3
from __future__ import annotations

import datetime
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))

DEFAULT_BASE = "https://beacon-api-prod-2dlj7zlbiq-uc.a.run.app"


def _read_json(path: str) -> dict:
    try:
        with open(path) as f:
            return json.load(f) or {}
    except Exception:
        return {}


def _resolve_context() -> tuple[str, str, str, str]:
    cloud = _read_json(".beacon/cloud.json")
    auth = _read_json(os.path.expanduser("~/.beacon/auth.json"))
    project_id = str(cloud.get("project_id", "") or "")
    user_id = str(auth.get("user_id", "") or "")
    token = str(cloud.get("id_token", "") or "") or str(auth.get("id_token", "") or "")
    base = os.environ.get("BEACON_API_BASE") or DEFAULT_BASE
    return project_id, user_id, token, base


def _get_json(url: str, token: str):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


def _pending_action_section(project_id, user_id, token, base) -> str:
    from dm_pending import format_pending_dm_summary
    q = urllib.parse.urlencode({"receiver_user_id": user_id})
    url = f"{base}/api/projects/{project_id}/dm/pending?{q}"
    try:
        rows = _get_json(url, token)
    except Exception:
        return ""
    try:
        return format_pending_dm_summary(rows)
    except Exception:
        return ""


def _since_iso() -> str:
    try:
        r = subprocess.run(
            ["beacon", "session", "log", "list", "--json"],
            capture_output=True, text=True, timeout=5,
        )
        logs = json.loads(r.stdout or "[]")
        if logs:
            v = str(logs[0].get("created_at", "") or "")
            if v:
                return v
    except Exception:
        pass
    return (
        datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=7)
    ).isoformat().replace("+00:00", "Z")


def _catchup_section(project_id, user_id, token, base) -> str:
    from dm_pending import filter_user_scoped_catchup, format_user_scoped_catchup
    q = urllib.parse.urlencode({"channel": "dm", "since": _since_iso(), "limit": 100})
    url = f"{base}/api/projects/{project_id}/bus?{q}"
    try:
        events = _get_json(url, token)
    except Exception:
        return ""
    rows = filter_user_scoped_catchup(events, user_id)
    return format_user_scoped_catchup(rows)


def main() -> int:
    project_id, user_id, token, base = _resolve_context()
    if not project_id or not user_id:
        return 0

    sections = [
        _pending_action_section(project_id, user_id, token, base),
        _catchup_section(project_id, user_id, token, base),
    ]
    out = "\n\n".join(s for s in sections if s)
    if out:
        print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
