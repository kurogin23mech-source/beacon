from __future__ import annotations

import deliverable_changelog as _dc
import occupation as _occ
import work_model as _wm


def _clean(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def capture_target_completion(data: dict, target: dict, *,
                              reason: str = "",
                              at: str | None = None,
                              actor: str | None = None) -> dict | None:
    tid = _clean((target or {}).get("id"))
    if not tid:
        return None
    kind = _wm.target_kind(tid)
    decl = _occ.resolve_deliverable(data, kind)
    if not decl:
        return None
    category = _clean(decl.get("kind"))
    if _dc.read_deliverables(data, status=_dc.STATUS_ACTIVE,
                             category=category, source_target=tid):
        return None
    label = _wm.target_label(target)
    summary = _clean(reason) or _clean(target.get("description")) \
        or _clean(target.get("motivation")) or label
    entry = {
        "source": {"target_id": tid, "kind": kind},
        "category": category,
        "title": label,
        "summary": summary,
        "ref": _clean(decl.get("ref")),
        "tags": [_dc.AUTO_COMPLETION_TAG],
    }
    return _dc.append_deliverable(data, entry, at=at, actor=actor)
