from __future__ import annotations


def mark_key(target_id: str, item: dict) -> tuple:
    return (target_id or "", (item or {}).get("id", ""))


def iter_mark_pairs(doc: dict):
    import occupation
    for cand in occupation.iter_deadline_candidates(doc):
        item = cand.get("item") or {}
        yield mark_key(cand.get("target_id", ""), item), item


def stamp_whole_doc(doc: dict, marks: list, now_iso: str) -> int:
    import deadline
    return deadline.stamp_marks(iter_mark_pairs(doc), marks, now_iso)


def save_marks_whole_doc(doc: dict, marks: list, now_iso: str, save) -> int:
    if doc is None:
        return 0
    stamped = stamp_whole_doc(doc, marks, now_iso)
    if stamped:
        save(doc)
    return stamped
