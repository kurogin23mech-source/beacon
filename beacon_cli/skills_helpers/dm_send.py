from __future__ import annotations

import json
import shlex
from typing import Any, Iterable, Optional

def _format_age_seconds(age: Optional[float]) -> str:
    if age is None:
        return "age=?"
    if age < 0:
        return "age=0s"
    if age < 60:
        return f"age {int(age)}s"
    if age < 3600:
        return f"age {int(age // 60)}m"
    return f"age {int(age // 3600)}h"


def build_member_index(members: Iterable[dict]) -> dict[str, dict]:
    by_email: dict[str, dict] = {}
    by_id: dict[str, dict] = {}
    for m in members or []:
        mid = (m.get("id") or "").strip()
        email = (m.get("email") or "").strip().lower()
        if mid:
            by_id[mid] = m
        if email:
            by_email[email] = m
    return {"by_email": by_email, "by_id": by_id}


def resolve_member_for_session(session: dict, index: dict[str, dict]) -> Optional[dict]:
    actor = session.get("actor") or {}
    email = (actor.get("email") or "").strip().lower()
    if email:
        m = index["by_email"].get(email)
        if m:
            return m
    machine = (actor.get("machine") or "").strip()
    if machine:
        m = index["by_id"].get(machine)
        if m:
            return m
    return None


def build_candidates(
    sessions: list[dict],
    members: Optional[list[dict]] = None,
) -> list[dict]:
    index = build_member_index(members or [])
    rows: list[dict] = []
    for i, s in enumerate(sessions or [], start=1):
        actor = s.get("actor") or {}
        poll = s.get("poll_health") or {}
        age = poll.get("age_seconds")
        healthy = poll.get("healthy")
        if healthy is None:
            healthy = bool(s.get("last_active"))
        member = resolve_member_for_session(s, index)
        email = (actor.get("email") or "").strip()
        member_email = (member or {}).get("email", "") if member else ""
        agent_meta = s.get("agent") or {}
        git_meta = s.get("git") or {}
        focus_meta = (s.get("focus") or {}).get("milestone") or {}
        intent_meta = s.get("intent") or {}
        rows.append({
            "index": i,
            "session_id": s.get("session_id", ""),
            "machine": actor.get("machine", ""),
            "agent": actor.get("agent", ""),
            "email": email or member_email,
            "member_id": (member or {}).get("id", "") if member else "",
            "member_role": (member or {}).get("role", "") if member else "",
            "healthy": bool(healthy),
            "age_seconds": age,
            "age_str": _format_age_seconds(age),
            "project_id": s.get("project_id") or actor.get("project_id", ""),
            "project_name": s.get("project_name", ""),
            "project_role": s.get("project_role", ""),
            "agent_kind": agent_meta.get("kind", ""),
            "agent_version": agent_meta.get("version", ""),
            "cwd": s.get("cwd", ""),
            "git_branch": git_meta.get("branch", ""),
            "git_head_short": git_meta.get("head_short", ""),
            "focus_milestone": focus_meta.get("id", "")
                if focus_meta else "",
            "focus_milestone_title": focus_meta.get("title", "")
                if focus_meta else "",
            "intent_text": intent_meta.get("text", "") or "",
            "attention_required": bool(intent_meta.get("attention_required")),
        })
    return rows


def render_candidate_line(row: dict) -> str:
    parts = []
    parts.append(f"{row['index']}.")
    bits = []
    if row.get("machine"):
        bits.append(f"machine={row['machine']}")
    if row.get("agent") and row.get("agent") != row.get("machine"):
        bits.append(f"agent={row['agent']}")
    if bits:
        parts.append("[" + ", ".join(bits) + "]")
    parts.append(f"session={row['session_id'][:8]}…")
    parts.append("healthy" if row.get("healthy") else "stale")
    if row.get("age_seconds") is not None:
        parts.append(f"({row['age_str']})")
    cwd = row.get("cwd", "")
    git_branch = row.get("git_branch", "")
    if cwd or git_branch:
        loc_bits = []
        if cwd:
            loc_bits.append(_short_cwd(cwd))
        if git_branch:
            loc_bits.append(f"@{git_branch}")
        parts.append("[" + " ".join(loc_bits) + "]")
    focus_ms = row.get("focus_milestone", "")
    if focus_ms:
        parts.append(f"focus={focus_ms}")
    av = row.get("agent_version", "")
    if av:
        parts.append(f"v={av}")
    intent_text = row.get("intent_text", "")
    if intent_text:
        truncated = intent_text if len(intent_text) <= 60 \
            else intent_text[:57] + "…"
        parts.append(f"intent=\"{truncated}\"")
    if row.get("attention_required"):
        parts.append("⚠ attention")
    proj_name = row.get("project_name", "")
    proj_id = row.get("project_id", "")
    if proj_name:
        proj_label = proj_name
        if row.get("project_role"):
            proj_label += f"/{row['project_role']}"
        parts.append(f"project={proj_label}")
    elif proj_id:
        parts.append(f"project={proj_id}")
    if row.get("email"):
        tail = row["email"]
        if row.get("member_role"):
            tail += f" ({row['member_role']})"
        parts.append("→ " + tail)
    elif row.get("member_id"):
        parts.append(f"→ member={row['member_id']}")
    return " ".join(parts)


def _short_cwd(cwd: str) -> str:
    import os
    home = os.path.expanduser("~")
    if cwd.startswith(home):
        cwd = "~" + cwd[len(home):]
    parts = cwd.rstrip("/").split("/")
    if len(parts) <= 3:
        return cwd
    return ".../" + "/".join(parts[-2:])


def build_directory_cmd(
    *,
    since_min: int = 5,
    healthy: bool = True,
    project_id: str = "",
) -> list[str]:
    argv = ["beacon", "bus", "directory", "--live", "--json", "--since-min", str(since_min)]
    if healthy:
        argv.append("--healthy")
    if project_id:
        argv += ["--project", project_id]
    return argv


def build_send_cmd(
    *,
    recipient_session_id: str,
    text: str,
    channel: str = "dm",
    project_id: str = "",
    actions: Optional[list[str]] = None,
    in_reply_to: str = "",
    no_envelope: bool = False,
    json_output: bool = True,
) -> list[str]:
    if not recipient_session_id:
        raise ValueError("recipient_session_id is required for dm send")
    if not isinstance(text, str):
        raise TypeError("text must be a string (will be JSON-encoded into payload.text)")

    payload = {"text": text}
    payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    argv = [
        "beacon", "bus", "send",
        "--channel", channel,
        "--to", recipient_session_id,
        "--payload", payload_json,
    ]
    if project_id:
        argv += ["--project", project_id]
    for action in (actions or []):
        action = action.strip()
        if not action:
            continue
        argv += ["--action", action]
    if in_reply_to:
        argv += ["--in-reply-to", in_reply_to]
    if no_envelope:
        argv.append("--no-envelope")
    if json_output:
        argv.append("--json")
    return argv


def quote_argv(argv: list[str]) -> str:
    return " ".join(shlex.quote(a) for a in argv)


def needs_cross_project_prompt(
    *,
    selected_session_project_id: str,
    cwd_project_id: str,
) -> bool:
    a = (selected_session_project_id or "").strip()
    b = (cwd_project_id or "").strip()
    if not a or not b:
        return False
    return a != b


def fallback_directory_cmd_if_no_healthy(
    *,
    sessions_with_healthy_filter: list[dict],
    since_min: int = 5,
    project_id: str = "",
) -> Optional[list[str]]:
    if sessions_with_healthy_filter:
        return None
    return build_directory_cmd(
        since_min=since_min,
        healthy=False,
        project_id=project_id,
    )


def check_local_mode_error(cwd_has_cloud_json: bool) -> Optional[str]:
    if cwd_has_cloud_json:
        return None
    return (
        "このプロジェクトは local mode (cloud sync 無し) なので、bus DM は使えません。\n"
        "  理由: bus は cloud project_id を必要とします (DM は cloud 経由で配信されるため)\n"
        "  cloud mode に切り替えるには:\n"
        "    1. beacon auth login            # beacon-ai.dev で認証\n"
        "    2. beacon cloud setup           # cloud project を作成 / リンク\n"
        "  local CLI / hook 等の操作は cloud mode 切替後も従来通り使えます。"
    )
