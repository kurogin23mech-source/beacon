from __future__ import annotations

import re
from typing import Optional

import bus_liveness

_WAIT_DETAIL_STATES = bus_liveness.WAIT_DETAIL_STATES

ACTIVITY_KIND_WORK = "work"
ACTIVITY_KIND_WAIT = "wait"

_MS_ID_RE = re.compile(r"(ms-\d+)", re.IGNORECASE)

SOURCE_DECLARED = "declared"
SOURCE_FORK_JSON = "fork_json"
SOURCE_BRANCH = "branch"
SOURCE_CWD = "cwd"
SOURCE_FOCUS = "focus"
SOURCE_NONE = "none"


def _clean(s) -> str:
    if not s:
        return ""
    try:
        return str(s).strip()
    except Exception:
        return ""


def _ms_id_in(text) -> str:
    t = _clean(text)
    if not t:
        return ""
    m = _MS_ID_RE.search(t)
    return m.group(1).lower() if m else ""


def _basename(pathish) -> str:
    p = _clean(pathish).replace("\\", "/").rstrip("/")
    if not p:
        return ""
    return p.rsplit("/", 1)[-1]


def _valid_target(t) -> bool:
    return isinstance(t, dict) and bool(_clean(t.get("id")))


def _target(kind, id_, title, source) -> dict:
    return {
        "kind": kind,
        "id": _clean(id_),
        "title": _clean(title),
        "source": source,
    }


def _root_from(fork_json, cwd, project) -> Optional[dict]:
    if isinstance(project, dict) and _clean(project.get("id") or project.get("label")):
        return {
            "kind": project.get("kind") or "project",
            "id": _clean(project.get("id")),
            "label": _clean(project.get("label") or project.get("id")),
        }
    if isinstance(fork_json, dict):
        parent_repo = _basename(fork_json.get("parent_repo_path"))
        if parent_repo:
            return {"kind": "project", "id": "", "label": parent_repo}
    base = _basename(cwd)
    if base:
        return {"kind": "project", "id": "", "label": base}
    return None


def derive_working_target(
    declared,
    *,
    branch="",
    cwd="",
    fork_json=None,
    focus_milestone=None,
    project=None,
) -> dict:
    root = _root_from(fork_json, cwd, project)

    if isinstance(declared, dict):
        dt = declared.get("target")
        if _valid_target(dt):
            return {
                "root": declared.get("root") or root,
                "target": {
                    "kind": _clean(dt.get("kind")) or "milestone",
                    "id": _clean(dt.get("id")),
                    "title": _clean(dt.get("title")),
                    "source": SOURCE_DECLARED,
                },
                "source": SOURCE_DECLARED,
            }

    if isinstance(fork_json, dict):
        fid = _clean(fork_json.get("target_ms_id"))
        if fid:
            return {
                "root": root,
                "target": _target(
                    "milestone", fid, fork_json.get("target_ms_title"),
                    SOURCE_FORK_JSON),
                "source": SOURCE_FORK_JSON,
            }

    bid = _ms_id_in(branch)
    if bid:
        return {"root": root,
                "target": _target("milestone", bid, "", SOURCE_BRANCH),
                "source": SOURCE_BRANCH}
    cid = _ms_id_in(cwd)
    if cid:
        return {"root": root,
                "target": _target("milestone", cid, "", SOURCE_CWD),
                "source": SOURCE_CWD}

    if isinstance(focus_milestone, dict) and _clean(focus_milestone.get("id")):
        return {
            "root": root,
            "target": _target(
                "milestone", focus_milestone.get("id"),
                focus_milestone.get("title"), SOURCE_FOCUS),
            "source": SOURCE_FOCUS,
        }

    return {"root": root, "target": None, "source": SOURCE_NONE}


def derive_activity(declared_activity, *, head_subject="", state="",
                    state_detail="") -> str:
    declared = _clean(declared_activity)
    if declared:
        return declared
    if _clean(state) in _WAIT_DETAIL_STATES:
        return _clean(state_detail)
    return _clean(head_subject)


def derive_activity_kind(declared_activity, *, state="") -> str:
    if _clean(declared_activity):
        return ACTIVITY_KIND_WORK
    if _clean(state) in _WAIT_DETAIL_STATES:
        return ACTIVITY_KIND_WAIT
    return ACTIVITY_KIND_WORK


def working_target_for_row(row) -> dict:
    row = row if isinstance(row, dict) else {}
    existing = row.get("working_target")
    if isinstance(existing, dict) and (existing.get("root") or existing.get("target")):
        return existing
    git = row.get("git") if isinstance(row.get("git"), dict) else {}
    focus = row.get("focus") if isinstance(row.get("focus"), dict) else {}
    project = {
        "kind": "project",
        "id": _clean(row.get("project_id")),
        "label": _clean(row.get("project_name")) or _clean(row.get("project_id")),
    }
    return derive_working_target(
        None,
        branch=git.get("branch") or "",
        cwd=row.get("cwd") or "",
        fork_json=None,
        focus_milestone=focus.get("milestone"),
        project=project,
    )


def activity_for_row(row) -> str:
    row = row if isinstance(row, dict) else {}
    git = row.get("git") if isinstance(row.get("git"), dict) else {}
    if _clean(row.get("activity_kind")) in (ACTIVITY_KIND_WORK, ACTIVITY_KIND_WAIT):
        return _clean(row.get("activity"))
    state = _clean(row.get("state") or "")
    if state in _WAIT_DETAIL_STATES:
        return _clean(row.get("state_detail") or "")
    return derive_activity(
        row.get("activity"),
        head_subject=git.get("head_subject") or "",
        state=state,
        state_detail=row.get("state_detail") or "",
    )


def activity_kind_for_row(row) -> str:
    row = row if isinstance(row, dict) else {}
    stamped = _clean(row.get("activity_kind"))
    if stamped in (ACTIVITY_KIND_WORK, ACTIVITY_KIND_WAIT):
        return stamped
    if _clean(row.get("state") or "") in _WAIT_DETAIL_STATES:
        return ACTIVITY_KIND_WAIT
    return ACTIVITY_KIND_WORK


def enrich_row(row):
    if not isinstance(row, dict):
        return row
    out = dict(row)
    out["working_target"] = working_target_for_row(row)
    out["activity"] = activity_for_row(row)
    out["activity_kind"] = activity_kind_for_row(row)
    return out


def enrich_rows(rows) -> list:
    return [enrich_row(r) for r in (rows or [])]
