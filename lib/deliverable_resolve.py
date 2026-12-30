from __future__ import annotations

import occupation as _occ
import target_descriptor as _td
import deliverable_map as _dmap
from store import get_store

_DELIVERED_STATES = frozenset({
    "done", "observing", "closed", "released", "won", "成約", "completed",
})

_ROLLUP_LABEL_CAP = 100


def _resolve_doc(spec: dict) -> dict:
    ref = (spec.get("ref") or "").strip()
    if not ref:
        return {"strategy": _td.PROJECTOR_DOC, "found": False, "ref": ref,
                "error": "empty ref (nothing to resolve)"}
    doc = get_store().get_document(ref)
    if not doc:
        return {"strategy": _td.PROJECTOR_DOC, "found": False, "ref": ref,
                "error": f"document '{ref}' not found"}
    return {
        "strategy": _td.PROJECTOR_DOC,
        "found": True,
        "ref": ref,
        "title": doc.get("title") or ref,
        "content": doc.get("content") or "",
        "updated_at": doc.get("updated_at") or "",
    }


def _resolve_rollup(spec: dict, data: dict) -> dict:
    target_kind = (spec.get("target_class") or "").strip()
    rows = [r for r in _occ.project_targets(data)
            if (r.get("kind") or "") == target_kind]
    delivered = [r for r in rows
                 if (r.get("status") or "") in _DELIVERED_STATES]
    labels = [r.get("label") or r.get("id") or "" for r in delivered]
    return {
        "strategy": _td.PROJECTOR_ROLLUP,
        "found": True,
        "count_total": len(rows),
        "count_delivered": len(delivered),
        "labels": labels[:_ROLLUP_LABEL_CAP],
        "labels_truncated": len(labels) > _ROLLUP_LABEL_CAP,
    }


def _resolve_changelog(data: dict) -> dict:
    summary = _dmap.summarize_map(data)
    return {
        "strategy": _td.PROJECTOR_CHANGELOG,
        "found": True,
        "count_active": summary["total"],
        "categories": [
            {"category": g["category"], "count": g["count"]}
            for g in summary["categories"]
        ],
        "rendered": _dmap.render_map(data),
        "entries": [
            {
                "source_target": (e.get("source") or {}).get("target_id", ""),
                "source_kind": (e.get("source") or {}).get("kind", ""),
                "category": e.get("category", ""),
                "title": e.get("title", ""),
                "summary": e.get("summary", ""),
                "status": e.get("status", ""),
                "ref": e.get("ref", ""),
            }
            for g in summary["categories"]
            for e in g["entries"]
        ],
    }


def resolve_deliverable_content(data: dict, spec: dict) -> dict:
    projector = (spec.get("projector") or "").strip()
    if projector == _td.PROJECTOR_DOC:
        resolved = _resolve_doc(spec)
    elif projector == _td.PROJECTOR_ROLLUP:
        resolved = _resolve_rollup(spec, data)
    elif projector == _td.PROJECTOR_CHANGELOG:
        resolved = _resolve_changelog(data)
    else:
        resolved = {"strategy": projector, "found": False,
                    "error": f"no resolver for projector '{projector}'"}
    return {**spec, "resolved": resolved}


def resolve_project_deliverables(data: dict | None) -> list:
    if data is None:
        return []
    return [resolve_deliverable_content(data, s)
            for s in _occ.project_deliverables(data)]
