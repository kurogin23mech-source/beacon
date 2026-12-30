#!/usr/bin/env python3
import json
import os
import sys

import core
import git_read_port
from commands_shared import (
    load_project,
    save_project,
    resolve_worked_target_ids,
)

def _next_push_id(data: dict, date_str: str) -> str:
    prefix = f"push-{date_str.replace('-', '')[:8]}"
    nums = []
    for p in data.get("pushes", []):
        if p["id"].startswith(prefix + "-"):
            try:
                nums.append(int(p["id"][len(prefix) + 1:]))
            except ValueError:
                pass
    n = (max(nums) + 1) if nums else 1
    return f"{prefix}-{n}"


def cmd_push_record():
    mode = os.environ.get("BEACON_MODE", "")
    from_hash = os.environ.get("BEACON_FROM", "")
    to_hash = os.environ.get("BEACON_TO", "")
    branch = os.environ.get("BEACON_BRANCH", "")
    description = os.environ.get("BEACON_DESCRIPTION", "")
    ms_id = os.environ.get("BEACON_MS", "")
    version = os.environ.get("BEACON_VERSION", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    data = load_project()
    now = core._now_iso()
    today = now[:10]

    if not branch:
        try:
            branch = git_read_port.current_branch()
        except Exception:
            branch = "main"

    if not to_hash:
        try:
            to_hash = git_read_port.rev_parse_short("HEAD")
        except Exception:
            to_hash = "HEAD"

    pushes = data.get("pushes", [])
    if not from_hash:
        from_hash = pushes[-1]["to_hash"] if pushes else ""

    try:
        commits = git_read_port.log_commits(from_hash, to_hash, 50)
    except Exception:
        commits = []

    if ms_id:
        target_ids = [ms_id]
    else:
        try:
            target_ids = resolve_worked_target_ids(data, entry_target_ids=[])
        except Exception as exc:
            target_ids = []
            print(f"Warning: worked-target attribution failed ({exc}); "
                  f"push recorded without target_ids", file=sys.stderr)
        ms_id = target_ids[0] if target_ids else ""

    try:
        pushed_by = git_read_port.config_user_name()
    except Exception:
        pushed_by = ""

    if mode == "prepare":
        last_push = pushes[-1] if pushes else None
        payload = {
            "branch": branch,
            "from_hash": from_hash,
            "to_hash": to_hash,
            "commits": commits[:30],
            "ms_id": ms_id,
            "target_ids": target_ids,
            "last_push": {"id": last_push["id"], "date": last_push.get("pushed_at", "")} if last_push else None,
        }
        print(json.dumps(payload, ensure_ascii=False))
        return

    if not description and commits:
        description = commits[0]["message"] if len(commits) == 1 else f"{len(commits)} commits pushed"

    push_id = _next_push_id(data, today)
    push_entry = {
        "id": push_id,
        "branch": branch,
        "from_hash": from_hash,
        "to_hash": to_hash,
        "commit_count": len(commits),
        "commits": commits,
        "summary": description,
        "pushed_by": pushed_by,
        "pushed_at": now,
        "ms_id": ms_id or None,
    }
    if target_ids:
        push_entry["target_ids"] = target_ids
    if version:
        push_entry["version"] = version

    data.setdefault("pushes", []).append(push_entry)
    save_project(data)

    if json_mode:
        print(json.dumps({"push": push_entry}, ensure_ascii=False))
    else:
        ver_str = f"  {version}" if version else ""
        print(f"↑ {push_id}{ver_str}  {branch}  {from_hash or '(initial)'}..{to_hash}  ({len(commits)} commits)")
        if description:
            print(f"  {description}")


def cmd_push_list():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    data = load_project()
    pushes = data.get("pushes", [])

    if json_mode:
        print(json.dumps({"pushes": pushes}, ensure_ascii=False))
        return

    if not pushes:
        print("No push records.")
        return
    for p in reversed(pushes):
        date = p.get("pushed_at", "")[:16].replace("T", " ")
        print(f"↑ {p['id']}  {p['branch']}  {p.get('pushed_by', '')}  {date}  ({p.get('commit_count', 0)} commits)")
        if p.get("summary"):
            print(f"  {p['summary']}")
