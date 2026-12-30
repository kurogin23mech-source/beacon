from __future__ import annotations

import datetime
import json
import os
import sys

import attention
import working_target
from commands_shared import (
    _get_api_client, _resolve_bus_project_id, _read_credentials_for_identity)


def _fetch_sessions(client, config, all_projects: bool):
    if all_projects:
        rows = client.list_user_sessions() or []
    else:
        project_id = _resolve_bus_project_id(config)
        rows = client.list_sessions(project_id) or []
    return working_target.enrich_rows(rows)


def _sid_short(sid: str) -> str:
    sid = sid or "?"
    return sid[-8:] if len(sid) > 8 else sid


def _render_attention_flat(rows, now):
    if not rows:
        print("今あなたを待っているセッションはありません。")
        return
    print(f"{len(rows)} 件のセッションがあなたを待っています (待機の長い順):")
    for r in rows:
        state = r.get("state") or "?"
        waited = attention.format_wait(r.get("state_since"), now)
        activity = r.get("activity") or ""
        tgt = attention.target_label(r)
        act = f"  「{activity}」" if activity else ""
        print(f"  {state:<14} {tgt:<16} {_sid_short(r.get('session_id'))}  "
              f"待機 {waited}{act}".rstrip())


def _render_roster(groups, now):
    total = sum(len(items) for _, items in groups)
    if total == 0:
        print("表示するセッションがありません。")
        return
    print(f"セッション名簿 ({total} 件、root target ごと / 状態順):")
    for label, items in groups:
        print(f"\n▸ {label}  ({len(items)})")
        for r in items:
            state = r.get("state") or "?"
            tgt = attention.target_label(r)
            waited = attention.format_wait(r.get("state_since"), now)
            activity = r.get("activity") or ""
            act = f"  「{activity}」" if activity else ""
            print(f"    {state:<14} {tgt:<16} {_sid_short(r.get('session_id'))}"
                  f"  待機 {waited}{act}".rstrip())


def cmd_attention():
    all_projects = os.environ.get("BEACON_ATTENTION_ALL_PROJECTS", "") == "1"
    json_out = os.environ.get("BEACON_JSON", "") == "1"
    attention_only = os.environ.get("BEACON_ATTENTION_ATTENTION_ONLY", "") == "1"
    scope = os.environ.get("BEACON_ATTENTION_SCOPE", "").strip().lower() or "self"
    if scope not in attention.ATTENTION_SCOPES:
        allowed = " or ".join(f"'{s}'" for s in sorted(attention.ATTENTION_SCOPES))
        print(f"Error: --scope must be {allowed} (got '{scope}')",
              file=sys.stderr)
        sys.exit(2)
    root_filter = os.environ.get("BEACON_ATTENTION_ROOT", "").strip()

    client, config = _get_api_client()
    _uid, my_email = _read_credentials_for_identity()
    sessions = _fetch_sessions(client, config, all_projects)
    rows = attention.filter_roster(
        sessions, my_identity=my_email, scope=scope,
        attention_only=attention_only, root_id=root_filter or None)
    now = datetime.datetime.now(datetime.timezone.utc)

    if json_out:
        print(json.dumps(rows, ensure_ascii=False))
        return

    if attention_only:
        _render_attention_flat(sorted(rows, key=attention.attention_sort_key), now)
    else:
        _render_roster(attention.group_by_root(rows), now)
