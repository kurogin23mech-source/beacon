from __future__ import annotations

import re

SCHEMA_V3_ENTRY = 3


def _entry_sort_key(entry: dict) -> tuple:
    ts = entry.get("created_at", "") or ""
    eid = entry.get("id", "") or ""
    return (ts or "￿", eid)


def _ms_sort_key(ms: dict):
    mid = str(ms.get("id", ""))
    m = re.match(r"ms-(\d+)$", mid)
    return (0, int(m.group(1))) if m else (1, mid)


def decompose(data: dict) -> tuple[dict, dict, dict]:
    meta = {k: v for k, v in (data or {}).items() if k != "milestones"}
    meta["schema_version"] = SCHEMA_V3_ENTRY

    ms_map: dict = {}
    entry_map: dict = {}
    for ms in (data or {}).get("milestones", []) or []:
        ms_id = ms.get("id", "")
        if not ms_id:
            continue
        ms_map[ms_id] = {k: v for k, v in ms.items() if k != "entries"}
        for entry in ms.get("entries", []) or []:
            entry_id = entry.get("id", "")
            if not entry_id:
                continue
            entry_map[f"{ms_id}#{entry_id}"] = dict(entry)
    return meta, ms_map, entry_map


def assemble(meta: dict, ms_rows: list[tuple[str, dict]],
             entry_rows: list[tuple[str, dict]]) -> dict:
    result = {k: v for k, v in (meta or {}).items() if k != "milestones"}

    entries_by_ms: dict[str, list[dict]] = {}
    for sk, entry_data in entry_rows:
        ms_id, _, _entry_id = sk.partition("#")
        if not ms_id:
            continue
        entries_by_ms.setdefault(ms_id, []).append(entry_data)

    milestones = []
    for ms_id, ms_data in ms_rows:
        ms_dict = dict(ms_data or {})
        ms_dict.pop("entries", None)
        children = entries_by_ms.get(ms_id, [])
        children.sort(key=_entry_sort_key)
        ms_dict["entries"] = children
        milestones.append(ms_dict)

    milestones.sort(key=_ms_sort_key)
    result["milestones"] = milestones
    return result
