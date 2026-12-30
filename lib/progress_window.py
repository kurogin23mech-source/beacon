from __future__ import annotations

import json

from typing import Optional

import date_window as _dw
import occupation as _occ
import work_model as _wm

_STAMP_FIELDS = _dw.MOVEMENT_STAMPS

_NON_EVIDENCE_TYPES = frozenset({
})

EVIDENCE_SOURCES = ("entry", "document", "decision", "shipping")

SHIPPING_SOURCES = (
    {"collection": "pushes", "kind": "push",
     "stamps": ("pushed_at", "created_at")},
    {"collection": "deployments", "kind": "deploy",
     "stamps": ("deployed_at", "date")},
    {"collection": "deploys", "kind": "deploy",
     "stamps": ("deployed_at", "date")},
    {"collection": "releases", "kind": "release",
     "stamps": ("date", "created_at"),
     "via": {"collection": ("deployments", "deploys"), "id_list": "deploy_ids"}},
)


def _stamps(record: dict) -> list:
    return _dw.stamps_of(record, _STAMP_FIELDS)


def _summary(record: dict) -> str:
    for f in ("description", "title", "label", "summary"):
        v = record.get(f)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def _arms_for(project: dict, collection: str, all_arms: tuple) -> tuple:
    declared = tuple((_occ.target_decomposition(project).get(collection)
                      or {}).get("arms") or ())
    return declared or all_arms


def _walk_arms(record: dict, arms: tuple, out, task_index, target_id):
    for arm in arms:
        for item in record.get(arm) or []:
            if not isinstance(item, dict):
                continue
            iid = item.get("id") or ""
            if iid:
                task_index[iid] = target_id
            out.append(item)
            _walk_arms(item, arms, out, task_index, target_id)


def _target_rows(project: dict) -> list:
    all_arms = tuple(_occ.target_child_tables(project))
    rows = []
    for coll in _occ.target_collections(project):
        kind = _occ.collection_kind(project, coll,
                                    include_non_aggregatable=True) or ""
        arms = _arms_for(project, coll, all_arms)
        for rec in project.get(coll, []) or []:
            if isinstance(rec, dict) and rec.get("id"):
                rows.append((rec, kind or _wm.target_kind(rec.get("id", "")),
                             arms))
    return rows


NON_ATTRIBUTION_FIELDS = frozenset({
    "pushed_by", "from_hash", "to_hash", "branch", "git_hash",
    "commit_hashes", "commits", "description", "summary", "semver",
    "environment", "type", "id", "linked_release", "unassigned_commits",
})


def _target_ids_in(record: dict, known_targets) -> list:
    found = []
    for field, value in (record or {}).items():
        if field in NON_ATTRIBUTION_FIELDS:
            continue
        if isinstance(value, str):
            if value in known_targets:
                found.append(value)
        elif isinstance(value, (list, tuple)):
            found.extend(v for v in value
                         if isinstance(v, str) and v in known_targets)
    return found


def _shipping_targets(project: dict, record: dict, spec: dict,
                      known_targets) -> list:
    direct = _target_ids_in(record, known_targets)
    if direct:
        return direct
    via = spec.get("via") or {}
    if not via:
        return []
    wanted = {i for i in (record.get(via.get("id_list")) or [])
              if isinstance(i, str)}
    out = []
    for coll in via.get("collection", ()):
        for dep in project.get(coll, []) or []:
            if isinstance(dep, dict) and dep.get("id") in wanted:
                out.extend(_target_ids_in(dep, known_targets))
    return out


def _walk_shipping(project: dict, from_date: str, to_date: str,
                   known_targets) -> tuple:
    per_target: dict = {}
    unattributed: list = []
    undated: dict = {}
    seen: set = set()

    for spec in SHIPPING_SOURCES:
        for rec in project.get(spec["collection"], []) or []:
            if not isinstance(rec, dict):
                continue
            rid = rec.get("id") or ""
            dedup = (spec["kind"], rid) if rid else (
                spec["kind"], tuple(sorted(
                    (k, json.dumps(v, ensure_ascii=False, sort_keys=True)
                     if isinstance(v, (list, dict)) else v)
                    for k, v in rec.items())))
            if dedup in seen:
                continue
            seen.add(dedup)

            stamps = _dw.stamps_of(rec, spec["stamps"])
            verdict = _dw.classify_any(stamps, from_date, to_date)
            if verdict == _dw.UNDATED:
                undated[spec["kind"]] = undated.get(spec["kind"], 0) + 1
                continue
            if verdict != _dw.IN_WINDOW:
                continue

            row = {
                "kind": spec["kind"],
                "id": rid,
                "at": _dw.latest_in_window(stamps, from_date, to_date),
                "summary": _summary(rec)[:160],
            }
            tids = _shipping_targets(project, rec, spec, known_targets)
            if tids:
                for tid in dict.fromkeys(tids):
                    per_target.setdefault(tid, []).append(dict(row))
            else:
                unattributed.append(row)

    return per_target, unattributed, undated


def derive(
    project: dict,
    *,
    from_date: str = "",
    to_date: str = "",
    documents: Optional[list] = None,
    decisions: Optional[list] = None,
    evidence_limit: int = 5,
) -> dict:
    window = {"from": (from_date or "").strip(), "to": (to_date or "").strip()}

    consulted = ["entry", "shipping"]
    unavailable = []
    for name, value in (("document", documents), ("decision", decisions)):
        (consulted if value is not None else unavailable).append(name)

    task_index: dict = {}
    per_target: dict = {}
    order: list = []
    for rec, kind, arms in _target_rows(project):
        tid = rec.get("id")
        if tid in per_target:
            continue
        flat: list = []
        _walk_arms(rec, arms, flat, task_index, tid)
        per_target[tid] = {
            "target_id": tid,
            "target_kind": kind,
            "label": _wm.target_label(rec) or tid,
            "status": rec.get("status", "") or rec.get("phase", ""),
            "_entries": flat,
            "evidence": [],
        }
        order.append(tid)

    undated_by_kind: dict = {}

    def _note_undated(kind: str) -> None:
        undated_by_kind[kind] = undated_by_kind.get(kind, 0) + 1

    def _add(tid: str, kind: str, rec_id: str, at: str, summary: str) -> None:
        row = per_target.get(tid)
        if row is None:
            return
        row["evidence"].append({
            "kind": kind, "id": rec_id, "at": at,
            "summary": summary[:160],
        })

    for tid, row in per_target.items():
        for e in row["_entries"]:
            etype = (e.get("type") or "").strip() or "entry"
            if etype in _NON_EVIDENCE_TYPES:
                continue
            stamps = _stamps(e)
            verdict = _dw.classify_any(stamps, window["from"], window["to"])
            if verdict == _dw.UNDATED:
                _note_undated(etype)
                continue
            if verdict != _dw.IN_WINDOW:
                continue
            _add(tid, etype, e.get("id", ""),
                 _dw.latest_in_window(stamps, window["from"], window["to"]),
                 _summary(e))

    for doc in documents or []:
        if not isinstance(doc, dict):
            continue
        tid = _wm.doc_target(doc)
        if not tid or tid not in per_target:
            continue
        stamps = _stamps(doc)
        verdict = _dw.classify_any(stamps, window["from"], window["to"])
        if verdict == _dw.UNDATED:
            _note_undated("document")
            continue
        if verdict != _dw.IN_WINDOW:
            continue
        _add(tid, "document", doc.get("doc_id") or doc.get("id", ""),
             _dw.latest_in_window(stamps, window["from"], window["to"]),
             doc.get("title", ""))

    for dec in decisions or []:
        if not isinstance(dec, dict):
            continue
        related = dec.get("related") or {}
        tid = (related.get("target_id") or "").strip()
        if not tid:
            tid = task_index.get((related.get("task_id") or "").strip(), "")
        if not tid or tid not in per_target:
            continue
        stamps = _stamps(dec)
        verdict = _dw.classify_any(stamps, window["from"], window["to"])
        if verdict == _dw.UNDATED:
            _note_undated("decision")
            continue
        if verdict != _dw.IN_WINDOW:
            continue
        _add(tid, "decision", dec.get("decision_id", ""),
             _dw.latest_in_window(stamps, window["from"], window["to"]),
             dec.get("what") or dec.get("decision") or dec.get("rationale", ""))

    ship_per_target, unattributed, ship_undated = _walk_shipping(
        project, window["from"], window["to"], set(per_target))
    for kind, count in ship_undated.items():
        _note_undated(kind)
        for _ in range(count - 1):
            _note_undated(kind)
    for tid, rows in ship_per_target.items():
        for row in rows:
            _add(tid, row["kind"], row["id"], row["at"], row["summary"])

    targets = []
    evidence_total = 0
    for tid in order:
        row = per_target[tid]
        row.pop("_entries", None)
        evidence = sorted(row["evidence"], key=lambda r: r["at"], reverse=True)
        if not evidence:
            continue
        evidence_total += len(evidence)
        by_kind: dict = {}
        for item in evidence:
            by_kind[item["kind"]] = by_kind.get(item["kind"], 0) + 1
        targets.append({
            "target_id": row["target_id"],
            "target_kind": row["target_kind"],
            "label": row["label"],
            "status": row["status"],
            "evidence_count": len(evidence),
            "evidence_by_kind": by_kind,
            "last_evidence_at": evidence[0]["at"],
            "evidence": evidence if evidence_limit <= 0 else evidence[:evidence_limit],
        })

    targets.sort(key=lambda r: r["last_evidence_at"], reverse=True)

    unattributed.sort(key=lambda r: r["at"], reverse=True)
    unattributed_by_kind: dict = {}
    for row in unattributed:
        unattributed_by_kind[row["kind"]] = \
            unattributed_by_kind.get(row["kind"], 0) + 1

    last_at = max(
        [t["last_evidence_at"] for t in targets]
        + [r["at"] for r in unattributed]
    ) if (targets or unattributed) else ""

    return {
        "window": window,
        "moved": bool(targets) or bool(unattributed),
        "targets": targets,
        "target_count": len(targets),
        "evidence_count": evidence_total + len(unattributed),
        "attributed_evidence_count": evidence_total,
        "last_evidence_at": last_at,
        "unattributed": {
            "count": len(unattributed),
            "by_kind": dict(sorted(unattributed_by_kind.items())),
            "evidence": unattributed if evidence_limit <= 0
            else unattributed[:evidence_limit],
        },
        "undated": {
            "count": sum(undated_by_kind.values()),
            "by_kind": undated_by_kind,
        },
        "sources_consulted": [s for s in EVIDENCE_SOURCES if s in consulted],
        "sources_unavailable": [s for s in EVIDENCE_SOURCES if s in unavailable],
    }


def aggregate(rows, *, from_date: str = "", to_date: str = "") -> dict:
    moved = []
    unavailable = []
    undated_total = 0
    unattributed_total = 0
    missing_sources: list = []
    for row in rows or []:
        pid = (row.get("project_id") or "").strip()
        name = row.get("name") or pid
        if row.get("error"):
            unavailable.append({
                "project_id": pid, "name": name, "error": str(row["error"]),
            })
            continue
        result = row.get("result") or {}
        undated_total += int((result.get("undated") or {}).get("count") or 0)
        unattributed_total += int(
            (result.get("unattributed") or {}).get("count") or 0)
        for src in result.get("sources_unavailable") or []:
            if src not in missing_sources:
                missing_sources.append(src)
        if not result.get("moved"):
            continue
        moved.append({
            "project_id": pid,
            "name": name,
            "target_count": result.get("target_count", 0),
            "evidence_count": result.get("evidence_count", 0),
            "last_evidence_at": result.get("last_evidence_at", ""),
            "unattributed_count": int(
                (result.get("unattributed") or {}).get("count") or 0),
            "targets": [
                {
                    "target_id": t["target_id"],
                    "target_kind": t["target_kind"],
                    "label": t["label"],
                    "status": t["status"],
                    "evidence_count": t["evidence_count"],
                    "last_evidence_at": t["last_evidence_at"],
                }
                for t in result.get("targets", [])
            ],
        })
    moved.sort(key=lambda r: r["last_evidence_at"], reverse=True)
    return {
        "window": {"from": (from_date or "").strip(), "to": (to_date or "").strip()},
        "projects": moved,
        "project_count": len(moved),
        "unavailable": unavailable,
        "undated": {"count": undated_total},
        "unattributed": {"count": unattributed_total},
        "sources_unavailable": [s for s in EVIDENCE_SOURCES if s in missing_sources],
    }


__all__ = ["EVIDENCE_SOURCES", "SHIPPING_SOURCES", "derive", "aggregate"]
