from __future__ import annotations

import json
from typing import Any

from store_sqlite import SqliteStore


def migrate_json_to_sqlite(project_file: str, db_path: str, *,
                           verify: bool = True) -> dict:
    with open(project_file, "r", encoding="utf-8") as f:
        original = json.load(f)

    store = SqliteStore(db_path)
    migrated, restored = store.populate_if_empty(original)

    report: dict[str, Any] = {"migrated": migrated, "db_path": db_path,
                              "project_file": project_file,
                              "verified": None, "verification": None}
    if migrated and verify:
        verification = verify_migration(original, restored)
        report["verification"] = verification
        report["verified"] = verification["match"]
    return report


def _entry_index(entries: list) -> tuple[dict, list]:
    out: dict[str, dict] = {}
    duplicates: list[str] = []

    def walk(items: list) -> None:
        for e in items or []:
            eid = e.get("id")
            if eid:
                if eid in out:
                    duplicates.append(eid)
                out[eid] = e
            walk(e.get("entries", []) or [])

    walk(entries)
    return out, duplicates


def verify_migration(original: dict, restored: dict) -> dict:
    issues: list[str] = []

    def meta_of(d: dict) -> dict:
        return {k: v for k, v in d.items()
                if k not in ("milestones", "schema_version")}

    o_meta, r_meta = meta_of(original), meta_of(restored)
    for key in set(o_meta) | set(r_meta):
        if o_meta.get(key) != r_meta.get(key):
            issues.append(f"meta field '{key}' differs")

    o_ms_ids = [m.get("id") for m in original.get("milestones", []) or []]
    o_dup_ms = sorted({mid for mid in o_ms_ids
                       if mid and o_ms_ids.count(mid) > 1})
    if o_dup_ms:
        issues.append(f"duplicate milestone ids {o_dup_ms} "
                      "(cannot migrate faithfully to SQLite)")

    o_ms = {m.get("id"): m for m in original.get("milestones", []) or []}
    r_ms = {m.get("id"): m for m in restored.get("milestones", []) or []}
    missing = set(o_ms) - set(r_ms)
    extra = set(r_ms) - set(o_ms)
    if missing:
        issues.append(f"milestones missing after migration: {sorted(missing)}")
    if extra:
        issues.append(f"unexpected milestones after migration: {sorted(extra)}")

    entry_count = 0
    for m in original.get("milestones", []) or []:
        o_idx, _ = _entry_index(m.get("entries", []) or [])
        entry_count += len(o_idx)

    for ms_id in sorted(set(o_ms) & set(r_ms)):
        o_entries, o_dups = _entry_index(o_ms[ms_id].get("entries", []) or [])
        r_entries, r_dups = _entry_index(r_ms[ms_id].get("entries", []) or [])
        for dup in sorted(set(o_dups) | set(r_dups)):
            issues.append(f"{ms_id}: duplicate entry id '{dup}' "
                          "(cannot verify faithfully)")
        e_missing = set(o_entries) - set(r_entries)
        e_extra = set(r_entries) - set(o_entries)
        if e_missing:
            issues.append(f"{ms_id}: entries missing: {sorted(e_missing)}")
        if e_extra:
            issues.append(f"{ms_id}: unexpected entries: {sorted(e_extra)}")
        for eid in sorted(set(o_entries) & set(r_entries)):
            o_e = {k: v for k, v in o_entries[eid].items() if k != "entries"}
            r_e = {k: v for k, v in r_entries[eid].items() if k != "entries"}
            if o_e != r_e:
                issues.append(f"{ms_id}: entry '{eid}' content differs")

        o_ms_meta = {k: v for k, v in o_ms[ms_id].items() if k != "entries"}
        r_ms_meta = {k: v for k, v in r_ms[ms_id].items() if k != "entries"}
        if o_ms_meta != r_ms_meta:
            issues.append(f"{ms_id}: milestone metadata differs")

    return {
        "match": not issues,
        "issues": issues,
        "milestone_count": len(o_ms),
        "entry_count": entry_count,
    }
