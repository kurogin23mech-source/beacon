from __future__ import annotations

import json
from typing import Any, Optional

import date_window as _dw
import occupation
import work_model


def search_project(
    project: dict,
    documents: Optional[list[dict]] = None,
    *,
    q: str = "",
    type: Optional[list[str]] = None,
    status: Optional[list[str]] = None,
    priority: Optional[list[str]] = None,
    scope: str = "",
    ms: str = "",
    op: str = "",
    id: str = "",
    assignee: str = "",
    owner: str = "",
    from_date: str = "",
    to_date: str = "",
    limit: int = 50,
    offset: int = 0,
) -> dict:
    documents = documents or []
    type_filter = set(type) if type else None
    status_filter = set(status) if status else None
    priority_filter = set(priority) if priority else None
    q_lower = q.lower().strip() if q else ""

    undated: dict = {}

    matches: list[dict] = []

    for m in project.get("milestones", []):
        if ms and m.get("id") != ms:
            continue
        if _entity_matches(
            "milestone", m,
            q_lower=q_lower,
            type_filter=type_filter,
            status_filter=status_filter,
            priority_filter=priority_filter,
            ms_filter=ms,
            op_filter=op,
            id_filter=id,
            assignee=assignee,
            owner=owner,
            from_date=from_date,
            to_date=to_date,
            undated=undated,
            scope_filter=None,
        ):
            matches.append(_render_milestone(m, q_lower))

        for ent in m.get("entries", []):
            _walk_entry(ent, m, matches, q_lower=q_lower,
                        type_filter=type_filter,
                        status_filter=status_filter,
                        priority_filter=priority_filter,
                        ms_filter=ms,
                        op_filter=op,
                        id_filter=id,
                        assignee=assignee,
                        owner=owner,
                        from_date=from_date,
                        to_date=to_date)

    for opn in project.get("operations", []):
        if op and opn.get("id") != op:
            continue
        if _entity_matches(
            "operation", opn,
            q_lower=q_lower,
            type_filter=type_filter,
            status_filter=status_filter,
            priority_filter=priority_filter,
            ms_filter=ms,
            op_filter=op,
            id_filter=id,
            assignee=assignee,
            owner=owner,
            from_date=from_date,
            to_date=to_date,
            undated=undated,
            scope_filter=None,
        ):
            matches.append(_render_operation(opn, q_lower))

        for ent in opn.get("entries", []):
            _walk_entry(ent, opn, matches, q_lower=q_lower,
                        type_filter=type_filter,
                        status_filter=status_filter,
                        priority_filter=priority_filter,
                        ms_filter=ms,
                        op_filter=op,
                        id_filter=id,
                        assignee=assignee,
                        owner=owner,
                        from_date=from_date,
                        to_date=to_date,
                        undated=undated,
                        parent_is_op=True)

    if not ms and not op:
        for _tc in occupation.profession_manifest(project).get("target_classes", []):
            _kind = _tc.get("kind") or ""
            _coll = _tc.get("collection") or ""
            if not _kind or not _coll or _kind in _DEDICATED_TARGET_RENDERERS:
                continue
            _state_field = ((_tc.get("state_model") or {}).get("state_field")) or "status"
            for tgt in project.get(_coll, []) or []:
                if _entity_matches(
                    _kind, tgt,
                    q_lower=q_lower,
                    type_filter=type_filter,
                    status_filter=status_filter,
                    priority_filter=priority_filter,
                    ms_filter=ms,
                    op_filter=op,
                    id_filter=id,
                    assignee=assignee,
                    owner=owner,
                    from_date=from_date,
                    to_date=to_date,
                    undated=undated,
                    scope_filter=None,
                    state_field=_state_field,
                ):
                    matches.append(_render_target_generic(tgt, _kind, q_lower,
                                                           state_field=_state_field))

    for push in project.get("pushes", []):
        synth = {**push, "type": "push",
                 "id": push.get("id", ""),
                 "description": push.get("summary", "") or push.get("description", ""),
                 "created_at": push.get("pushed_at", "")}
        if _entity_matches(
            "push", synth,
            q_lower=q_lower,
            type_filter=type_filter,
            status_filter=status_filter,
            priority_filter=priority_filter,
            ms_filter=ms,
            op_filter="",
            id_filter=id,
            assignee=assignee,
            owner=owner,
            from_date=from_date,
            to_date=to_date,
            undated=undated,
            scope_filter=None,
        ):
            if not ms or push.get("ms_id") == ms:
                matches.append(_render_push(synth, q_lower))

    for dep in project.get("deployments", []) or project.get("deploys", []):
        synth = {**dep, "type": "deploy",
                 "id": dep.get("id", ""),
                 "description": dep.get("description", "") or dep.get("desc", ""),
                 "created_at": dep.get("deployed_at", "") or dep.get("date", "")}
        if _entity_matches(
            "deploy", synth,
            q_lower=q_lower,
            type_filter=type_filter,
            status_filter=status_filter,
            priority_filter=priority_filter,
            ms_filter=ms,
            op_filter="",
            id_filter=id,
            assignee=assignee,
            owner=owner,
            from_date=from_date,
            to_date=to_date,
            undated=undated,
            scope_filter=None,
        ):
            matches.append(_render_deploy(synth, q_lower))

    for doc in documents:
        if _document_matches(doc, q_lower=q_lower,
                              type_filter=type_filter,
                              scope_filter=scope,
                              ms_filter=ms,
                              op_filter=op,
                              id_filter=id,
                              from_date=from_date,
                              to_date=to_date,
                              undated=undated):
            matches.append(_render_document(doc, q_lower))

    facets = _build_facets(matches)

    matches.sort(key=lambda r: r.get("updated_at") or r.get("created_at") or "", reverse=True)

    total = len(matches)

    paged = matches[offset:offset + limit]

    return {
        "results": paged,
        "total": total,
        "limit": limit,
        "offset": offset,
        "facets": facets,
        "undated": {
            "excluded": sum(undated.values()),
            "by_type": dict(sorted(undated.items())),
        },
    }


def _walk_entry(entry: dict, parent: dict, matches: list[dict], *,
                q_lower: str, type_filter, status_filter, priority_filter,
                ms_filter, op_filter, id_filter, assignee, owner,
                from_date, to_date, parent_is_op: bool = False,
                undated=None):
    entry_type = entry.get("type", "")

    if parent_is_op and entry_type == "task":
        effective_type = "operation_task"
    else:
        effective_type = entry_type

    if _entity_matches(
        effective_type, entry,
        q_lower=q_lower,
        type_filter=type_filter,
        status_filter=status_filter,
        priority_filter=priority_filter,
        ms_filter=ms_filter,
        op_filter=op_filter,
        id_filter=id_filter,
        assignee=assignee,
        owner=owner,
        from_date=from_date,
        to_date=to_date,
        undated=undated,
        scope_filter=None,
    ):
        parent_id = parent.get("id", "")
        parent_title = parent.get("title", "")
        if parent_is_op:
            matches.append(_render_entry(entry, effective_type, q_lower,
                                          op_id=parent_id, op_title=parent_title))
        else:
            matches.append(_render_entry(entry, effective_type, q_lower,
                                          ms_id=parent_id, ms_title=parent_title))

    for child in entry.get("entries", []) or []:
        _walk_entry(child, parent, matches, q_lower=q_lower,
                    type_filter=type_filter,
                    status_filter=status_filter,
                    priority_filter=priority_filter,
                    ms_filter=ms_filter,
                    op_filter=op_filter,
                    id_filter=id_filter,
                    assignee=assignee,
                    owner=owner,
                    from_date=from_date,
                    to_date=to_date,
                    undated=undated,
                    parent_is_op=parent_is_op)


_Q_FIELDS_BY_TYPE = {
    "milestone":      ["title", "objective", "acceptance_criteria", "description"],
    "task":           ["description", "detail", "motivation", "acceptance_criteria", "behavior"],
    "commit":         ["description", ("meta", "message"), ("meta", "hash")],
    "save":           ["description", ("meta_str",)],
    "pr":             ["description", "title", ("meta", "intent"), ("meta", "review_rationale")],
    "push":           ["description", "summary"],
    "deploy":         ["description", "summary"],
    "operation":      ["title", "activation_hint", "description"],
    "operation_task": ["description", "detail"],
    "run":            ["description", "batch"],
    "incident":       ["title", "description", "resolution"],
}

_Q_FIELDS_FALLBACK = ["label", "name", "title", "description"]


def _in_window(value: str, from_date: str, to_date: str,
                entity_type: str, undated) -> bool:
    verdict = _dw.classify(value, from_date, to_date)
    if verdict == _dw.IN_WINDOW:
        return True
    if verdict == _dw.UNDATED and undated is not None:
        undated[entity_type] = undated.get(entity_type, 0) + 1
    return False


def _entity_matches(entity_type: str, e: dict, *, q_lower: str,
                    type_filter, status_filter, priority_filter,
                    ms_filter: str, op_filter: str, id_filter: str,
                    assignee: str, owner: str,
                    from_date: str, to_date: str,
                    scope_filter, state_field: str = "status",
                    undated=None) -> bool:
    if type_filter is not None and entity_type not in type_filter:
        return False

    if id_filter and e.get("id") != id_filter:
        return False

    if status_filter is not None:
        if e.get(state_field, "") not in status_filter:
            return False

    if priority_filter is not None:
        meta = e.get("meta") or {}
        priority = e.get("priority") or meta.get("priority", "")
        if priority not in priority_filter:
            return False

    if ms_filter:
        if entity_type == "milestone":
            if e.get("id") != ms_filter:
                return False
        else:
            ms_id_value = e.get("ms_id") or (e.get("meta") or {}).get("ms_id", "")
            if ms_id_value and ms_id_value != ms_filter:
                return False

    if op_filter:
        if entity_type == "operation":
            if e.get("id") != op_filter:
                return False

    if assignee:
        if e.get("assignee", "") != assignee and (e.get("meta") or {}).get("assignee", "") != assignee:
            return False
    if owner:
        if e.get("owner", "") != owner and (e.get("meta") or {}).get("owner", "") != owner:
            return False

    stamps = _dw.stamps_of(e, _dw.CREATION_STAMPS)
    created_at = stamps[0] if stamps else ""
    if not _in_window(created_at, from_date, to_date, entity_type, undated):
        return False

    if q_lower:
        eid = (e.get("id") or "").lower()
        if q_lower not in eid and not _matches_fulltext(entity_type, e, q_lower):
            return False

    return True


def _matches_fulltext(entity_type: str, e: dict, q_lower: str) -> bool:
    fields = _Q_FIELDS_BY_TYPE.get(entity_type, _Q_FIELDS_FALLBACK)
    for f in fields:
        if isinstance(f, tuple):
            if f[0] == "meta_str":
                val = json.dumps(e.get("meta") or {}, ensure_ascii=False)
            else:
                container = e
                for k in f:
                    container = (container or {}).get(k) if isinstance(container, dict) else None
                val = container or ""
        else:
            val = e.get(f, "") or ""
        if isinstance(val, str) and q_lower in val.lower():
            return True
    return False


def _document_matches(doc: dict, *, q_lower: str, type_filter,
                       scope_filter: str, ms_filter: str, op_filter: str,
                       id_filter: str, from_date: str, to_date: str,
                       undated=None) -> bool:
    if type_filter is not None and "document" not in type_filter:
        return False
    if scope_filter and doc.get("scope", "") != scope_filter:
        return False
    if ms_filter and doc.get("milestone", "") != ms_filter:
        return False
    if op_filter and doc.get("operation", "") != op_filter:
        return False
    if id_filter and doc.get("doc_id", "") != id_filter:
        return False
    updated = doc.get("updated_at", "") or doc.get("created_at", "")
    if not _in_window(updated, from_date, to_date, "document", undated):
        return False
    if q_lower:
        did = (doc.get("doc_id") or doc.get("id") or "").lower()
        title = (doc.get("title") or "").lower()
        content = (doc.get("content") or "").lower()
        if q_lower not in did and q_lower not in title and q_lower not in content:
            return False
    return True


def _render_milestone(m: dict, q_lower: str) -> dict:
    return {
        "entity_type": "milestone",
        "id": m.get("id", ""),
        "title": m.get("title", ""),
        "snippet": _snippet(m.get("description") or m.get("objective") or "", q_lower),
        "ms_id": m.get("id", ""),
        "ms_title": m.get("title", ""),
        "op_id": None,
        "status": m.get("status", ""),
        "priority": m.get("priority", ""),
        "assignee": m.get("assignee", ""),
        "owner": m.get("owner", ""),
        "scope": None,
        "created_at": m.get("created_at", ""),
        "updated_at": m.get("updated_at", "") or m.get("created_at", ""),
        "url_hash": f"#ms-{m.get('id', '').replace('ms-', '')}" if m.get("id") else "",
    }


def _render_operation(opn: dict, q_lower: str) -> dict:
    return {
        "entity_type": "operation",
        "id": opn.get("id", ""),
        "title": opn.get("title", ""),
        "snippet": _snippet(opn.get("activation_hint") or opn.get("description") or "", q_lower),
        "ms_id": None,
        "op_id": opn.get("id", ""),
        "op_title": opn.get("title", ""),
        "status": opn.get("status", ""),
        "priority": opn.get("priority", ""),
        "created_at": opn.get("created_at", ""),
        "updated_at": opn.get("updated_at", "") or opn.get("created_at", ""),
        "url_hash": f"#operations/{opn.get('id', '')}" if opn.get("id") else "",
    }


def _render_entry(entry: dict, effective_type: str, q_lower: str, *,
                   ms_id: str = "", ms_title: str = "",
                   op_id: str = "", op_title: str = "") -> dict:
    meta = entry.get("meta") or {}
    src = entry.get("description", "") or entry.get("title", "")
    return {
        "entity_type": effective_type,
        "id": entry.get("id", ""),
        "title": entry.get("title", "") or _first_line(src),
        "snippet": _snippet(src, q_lower),
        "ms_id": ms_id or meta.get("ms_id") or "",
        "ms_title": ms_title,
        "op_id": op_id or meta.get("op_id") or "",
        "op_title": op_title,
        "status": entry.get("status", ""),
        "priority": entry.get("priority", "") or meta.get("priority", ""),
        "assignee": entry.get("assignee", "") or meta.get("assignee", ""),
        "owner": entry.get("owner", "") or meta.get("owner", ""),
        "scope": None,
        "created_at": entry.get("created_at", "") or entry.get("date", ""),
        "updated_at": entry.get("updated_at", "") or entry.get("done_at", "") or entry.get("created_at", ""),
        "url_hash": f"#{ms_id or op_id}#{entry.get('id', '')}" if (ms_id or op_id) else f"#{entry.get('id', '')}",
    }


def _render_push(p: dict, q_lower: str) -> dict:
    return {
        "entity_type": "push",
        "id": p.get("id", ""),
        "title": p.get("summary", "") or p.get("description", ""),
        "snippet": _snippet(p.get("summary") or p.get("description") or "", q_lower),
        "ms_id": p.get("ms_id"),
        "op_id": None,
        "status": "",
        "priority": "",
        "created_at": p.get("pushed_at", "") or p.get("created_at", ""),
        "updated_at": p.get("pushed_at", "") or p.get("created_at", ""),
        "url_hash": f"#push-{p.get('id', '')}",
    }


def _render_deploy(d: dict, q_lower: str) -> dict:
    return {
        "entity_type": "deploy",
        "id": d.get("id", ""),
        "title": d.get("description", "") or d.get("desc", ""),
        "snippet": _snippet(d.get("description") or d.get("desc") or "", q_lower),
        "ms_id": d.get("ms_id"),
        "op_id": None,
        "status": d.get("status", ""),
        "priority": "",
        "created_at": d.get("deployed_at", "") or d.get("date", ""),
        "updated_at": d.get("deployed_at", "") or d.get("date", ""),
        "url_hash": f"#deploy-{d.get('id', '')}",
    }


def _render_target_generic(tgt: dict, kind: str, q_lower: str, *,
                           state_field: str = "status") -> dict:
    label = work_model.target_label(tgt)
    src = tgt.get("description") or tgt.get("objective") or label
    tid = tgt.get("id", "")
    return {
        "entity_type": kind,
        "id": tid,
        "title": label,
        "snippet": _snippet(src, q_lower),
        "ms_id": None,
        "op_id": None,
        "status": tgt.get(state_field, ""),
        "priority": tgt.get("priority", ""),
        "assignee": tgt.get("assignee", ""),
        "owner": tgt.get("owner", ""),
        "scope": None,
        "created_at": tgt.get("created_at", ""),
        "updated_at": tgt.get("updated_at", "") or tgt.get("created_at", ""),
        "url_hash": f"#{kind}/{tid}" if tid else "",
    }


_DEDICATED_TARGET_RENDERERS = {
    "milestone": _render_milestone,
    "operation": _render_operation,
}


def _render_document(doc: dict, q_lower: str) -> dict:
    content = doc.get("content", "") or ""
    return {
        "entity_type": "document",
        "id": doc.get("doc_id", "") or doc.get("id", ""),
        "title": doc.get("title", ""),
        "snippet": _snippet(content, q_lower),
        "ms_id": doc.get("milestone"),
        "op_id": doc.get("operation"),
        "status": None,
        "priority": None,
        "scope": doc.get("scope", ""),
        "created_at": doc.get("created_at", ""),
        "updated_at": doc.get("updated_at", "") or doc.get("created_at", ""),
        "url_hash": f"#doc/{doc.get('doc_id', '') or doc.get('id', '')}",
    }


def _snippet(text: str, q_lower: str, *, radius: int = 80) -> str:
    if not text:
        return ""
    text = text.strip()
    if not q_lower:
        return text[:200].replace("\n", " ")
    text_lower = text.lower()
    idx = text_lower.find(q_lower)
    if idx < 0:
        return text[:200].replace("\n", " ")
    start = max(0, idx - radius)
    end = min(len(text), idx + len(q_lower) + radius)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return (prefix + text[start:end] + suffix).replace("\n", " ")


def _first_line(text: str, limit: int = 120) -> str:
    if not text:
        return ""
    line = text.split("\n", 1)[0]
    return line[:limit]


def _build_facets(matches: list[dict]) -> dict:
    facets = {"type": {}, "status": {}, "priority": {}, "scope": {}}
    for m in matches:
        t = m.get("entity_type") or "?"
        facets["type"][t] = facets["type"].get(t, 0) + 1
        s = m.get("status")
        if s:
            facets["status"][s] = facets["status"].get(s, 0) + 1
        p = m.get("priority")
        if p:
            facets["priority"][p] = facets["priority"].get(p, 0) + 1
        sc = m.get("scope")
        if sc:
            facets["scope"][sc] = facets["scope"].get(sc, 0) + 1
    return facets
