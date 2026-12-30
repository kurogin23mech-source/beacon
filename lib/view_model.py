from __future__ import annotations

import occupation
import root_target
import work_model

SCHEMA_VERSION = 1

RECENT_LIMIT = 10

SOURCE_LOCAL = "local"
SOURCE_CLOUD = "cloud"

_HEADER_KEYS = ("name", "objective", "summary", "profession")


def _target_row(row: dict) -> dict:
    total = int(row.get("work_items_total") or 0)
    done = int(row.get("work_items_done") or 0)
    return {
        "id": row.get("id", ""),
        "label": row.get("label", ""),
        "status": row.get("status", ""),
        "kind": row.get("kind", ""),
        "work_items": {
            "total": total,
            "done": done,
            "open": max(total - done, 0),
        },
        "is_done": work_model.is_done(row),
        "is_open": work_model.is_open(row),
        "detail": dict(row.get("detail") or {}),
    }


def _operation_row(op: dict) -> dict:
    schedule = op.get("schedule") or {}
    return {
        "id": op.get("id", ""),
        "title": op.get("title", ""),
        "status": op.get("status", ""),
        "frequency": schedule.get("frequency", "") if isinstance(schedule, dict) else "",
        "opened_at": op.get("opened_at", ""),
    }


def _release_row(rel: dict) -> dict:
    return {
        "id": rel.get("id", ""),
        "version": rel.get("semver", ""),
        "date": rel.get("date", ""),
        "description": rel.get("description", ""),
    }


def _deployment_row(dep: dict) -> dict:
    return {
        "id": dep.get("id", ""),
        "date": dep.get("date", ""),
        "environment": dep.get("environment", ""),
        "description": dep.get("description", ""),
    }


def _document_row(doc: dict) -> dict:
    return {
        "id": doc.get("doc_id") or doc.get("id") or "",
        "title": doc.get("title", ""),
        "scope": doc.get("scope", ""),
        "updated_at": doc.get("updated_at", ""),
        "target": doc.get("target") or doc.get("milestone") or "",
    }


def _session_row(sess: dict) -> dict:
    actor = sess.get("actor") or {}
    focus = (sess.get("focus") or {}).get("milestone") or {}
    health = sess.get("poll_health") or {}
    return {
        "id": sess.get("session_id", ""),
        "who": actor.get("email", ""),
        "machine": actor.get("machine", ""),
        "agent": (sess.get("agent") or {}).get("kind", ""),
        "cwd": sess.get("cwd", ""),
        "target": focus.get("id", ""),
        "target_label": focus.get("title", ""),
        "live": bool(sess.get("live")),
        "healthy": bool(health.get("healthy")),
        "last_active": sess.get("last_active", ""),
    }


def build_board_view(
    data: dict,
    *,
    source: str,
    project_id: str = "",
    documents=None,
    sessions=None,
    runs=None,
) -> dict:
    projection = root_target.synthesized_projection(data)
    counts = projection.get("counts") or {}

    header = {k: data.get(k, "") for k in _HEADER_KEYS}
    header["profession"] = header.get("profession") or "dev"

    return {
        "schema_version": SCHEMA_VERSION,
        "project": header,
        "progress": {
            "total": int(counts.get("total") or 0),
            "done": int(counts.get("done") or 0),
            "open": int(counts.get("open") or 0),
        },
        "targets": [_target_row(r) for r in projection.get("targets") or []],
        "operations": [_operation_row(o) for o in data.get("operations") or []],
        "releases": [_release_row(r)
                     for r in (data.get("releases") or [])[-RECENT_LIMIT:]],
        "deployments": [_deployment_row(d)
                        for d in (data.get("deployments") or [])[-RECENT_LIMIT:]],
        "deliverables": list(projection.get("deliverables") or []),
        "documents": [_document_row(d) for d in documents or []],
        "sessions": [_session_row(s) for s in sessions or []],
        "runs": list(runs or []),
        "source": {"kind": source, "project_id": project_id},
    }


def board_view_from_store(store, *, documents=None, sessions=None, runs=None) -> dict:
    is_cloud = bool(store.is_cloud())
    project_id = ""
    if is_cloud:
        project_id = (getattr(store, "project_id", "")
                      or getattr(store, "_project_id", "") or "")
    return build_board_view(
        store.load_project(),
        source=SOURCE_CLOUD if is_cloud else SOURCE_LOCAL,
        project_id=project_id,
        documents=documents,
        sessions=sessions,
        runs=runs,
    )
