from __future__ import annotations

from typing import Any, Optional

import occupation
import search as _search


def retro_query(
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
    source: Optional[list[str]] = None,
    actor: str = "",
    claimant: str = "",
    include_bus_dm: bool = False,
    include_session_logs: bool = False,
    include_trek: bool = False,
    session_logs: Optional[list[dict]] = None,
    bus_archive: Optional[list[dict]] = None,
    trek_summaries: Optional[list[dict]] = None,
) -> dict:
    base = _search.search_project(
        project,
        documents,
        q=q,
        type=type,
        status=status,
        priority=priority,
        scope=scope,
        ms=ms,
        op=op,
        id=id,
        assignee=assignee,
        owner=owner,
        from_date=from_date,
        to_date=to_date,
        limit=10_000,
        offset=0,
    )
    results: list[dict] = base["results"]

    meta_index = _build_meta_index(project)

    if include_session_logs and session_logs:
        for sl in session_logs:
            results.append(_render_session_log(sl, q))

    if include_bus_dm and bus_archive:
        for ev in bus_archive:
            rendered = _render_bus_event(ev, q)
            if rendered:
                results.append(rendered)

    if include_trek and trek_summaries:
        for ts in trek_summaries:
            results.append(_render_trek_summary(ts, q))

    if source:
        source_set = set(source)
        results = [r for r in results
                   if _is_source_taggable(r)
                   and _entry_source(r, meta_index) in source_set]

    if actor:
        results = [r for r in results
                   if _entry_actor(r, meta_index) == actor
                   or _entry_actor_machine(r, meta_index) == actor]

    if claimant:
        results = [r for r in results
                   if _entry_claimant(r, meta_index, project) == claimant]

    target_scope = ms or op
    if target_scope:
        results = [r for r in results
                   if r.get("entity_type") != "session_log"
                   or target_scope in (r.get("target_ids") or [])]

    results.sort(key=lambda r: r.get("updated_at") or r.get("created_at") or "",
                 reverse=True)
    total = len(results)
    paged = results[offset:offset + limit]

    facets = _build_facets(results)
    facets["source"] = _build_source_facet(results, meta_index)

    return {
        "results": paged,
        "total": total,
        "limit": limit,
        "offset": offset,
        "facets": facets,
    }


def _build_meta_index(project: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for tgt in occupation.iter_target_records(project):
        _index_entries(tgt.get("entries", []) or [], out)
    return out


def _index_entries(entries: list, out: dict) -> None:
    for e in entries:
        eid = e.get("id") or ""
        if eid:
            out[eid] = e.get("meta") or {}
        nested = e.get("entries") or []
        if nested:
            _index_entries(nested, out)


_SOURCE_TAGGABLE_TYPES = {
    "commit", "task", "save", "pr", "push", "deploy",
    "operation_task", "run", "incident",
    "session_log", "bus_event", "trek_summary",
}


def _is_source_taggable(result: dict) -> bool:
    return (result.get("entity_type") or "") in _SOURCE_TAGGABLE_TYPES


def _entry_source(result: dict, meta_index: dict) -> str:
    et = result.get("entity_type") or ""
    if et == "session_log":
        return "session_log"
    if et == "bus_event":
        return "dm"
    if et == "trek_summary":
        return "trek"

    meta = meta_index.get(result.get("id") or "") or {}
    src = meta.get("source")
    if isinstance(src, str) and src:
        return src
    return "human"


def _entry_actor(result: dict, meta_index: dict) -> str:
    meta = meta_index.get(result.get("id") or "") or {}
    actor = meta.get("actor") or {}
    if isinstance(actor, dict):
        return actor.get("agent", "") or ""
    return ""


def _entry_actor_machine(result: dict, meta_index: dict) -> str:
    meta = meta_index.get(result.get("id") or "") or {}
    actor = meta.get("actor") or {}
    if isinstance(actor, dict):
        return actor.get("machine", "") or ""
    return ""


def _entry_claimant(result: dict, meta_index: dict, project: dict) -> str:
    meta = meta_index.get(result.get("id") or "") or {}
    holder = meta.get("claim_holder")
    if isinstance(holder, str) and holder:
        return holder
    ms_id = result.get("ms_id") or ""
    if ms_id:
        for ms in project.get("milestones", []) or []:
            if ms.get("id") == ms_id:
                ch = ms.get("claim_holder")
                if isinstance(ch, str):
                    return ch
                break
    return ""


def _render_session_log(sl: dict, q: str) -> dict:
    summary = sl.get("summary") or ""
    snippet = _snippet(summary, q.lower() if q else "")
    sid = sl.get("session_id") or sl.get("id") or ""
    target_ids = [t for t in (sl.get("target_ids") or []) if t]
    primary = sl.get("target_id") or (target_ids[0] if target_ids else "") \
        or (sl.get("ms_id") or "")
    if not target_ids and primary:
        target_ids = [primary]
    return {
        "entity_type": "session_log",
        "id": sid,
        "title": f"session {sid[:12]}",
        "snippet": snippet,
        "ms_id": primary,
        "target_ids": target_ids,
        "op_id": None,
        "status": None,
        "priority": None,
        "scope": None,
        "created_at": sl.get("created_at", ""),
        "updated_at": sl.get("last_aggregated_at") or sl.get("created_at", ""),
        "url_hash": f"#session-log/{sid}",
        "from_fork": sl.get("target_source") == "fork"
        or bool(sl.get("fork_parent_session_id")),
    }


def _render_bus_event(ev: dict, q: str) -> Optional[dict]:
    payload = ev.get("payload") or ev.get("text") or ev.get("body") or ""
    if not payload and not ev.get("envelope_id"):
        return None
    snippet = _snippet(payload, q.lower() if q else "")
    eid = ev.get("event_id") or ev.get("envelope_id") or ev.get("id") or ""
    return {
        "entity_type": "bus_event",
        "id": eid,
        "title": f"DM {ev.get('channel', '')} {eid[:12]}".strip(),
        "snippet": snippet,
        "ms_id": None,
        "op_id": None,
        "status": None,
        "priority": None,
        "scope": None,
        "created_at": ev.get("created_at", ""),
        "updated_at": ev.get("created_at", ""),
        "url_hash": f"#bus/{eid}",
        "from_dm": True,
    }


def _render_trek_summary(ts: dict, q: str) -> dict:
    text = ts.get("text") or ts.get("summary") or ""
    snippet = _snippet(text, q.lower() if q else "")
    tid = ts.get("id") or ""
    trek_id = ts.get("trek_id") or ""
    return {
        "entity_type": "trek_summary",
        "id": tid,
        "title": f"Trek {trek_id} summary",
        "snippet": snippet,
        "ms_id": None,
        "op_id": None,
        "status": None,
        "priority": None,
        "scope": None,
        "created_at": ts.get("created_at", ""),
        "updated_at": ts.get("created_at", ""),
        "url_hash": f"#trek/{trek_id}/{tid}",
        "from_trek": True,
    }


def _build_facets(matches: list[dict]) -> dict:
    facets: dict[str, dict[str, int]] = {
        "type": {}, "status": {}, "priority": {}, "scope": {},
    }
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


def _build_source_facet(matches: list[dict], meta_index: dict) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in matches:
        if not _is_source_taggable(r):
            continue
        s = _entry_source(r, meta_index)
        out[s] = out.get(s, 0) + 1
    return out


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


__all__ = ["retro_query"]
