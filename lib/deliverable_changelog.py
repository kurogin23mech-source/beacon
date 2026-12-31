from __future__ import annotations

import work_base


CHANGELOG_KEY = "deliverable_changelog"

_ID_PREFIX = "dlv-"

STATUS_ACTIVE = "active"
STATUS_SUPERSEDED = "superseded"
STATUS_RETIRED = "retired"
DELIVERABLE_STATUSES = frozenset({STATUS_ACTIVE, STATUS_SUPERSEDED, STATUS_RETIRED})

WEDGE_SURFACE_TYPES = ("cli", "api", "skill", "file")

AREA_TAG_PREFIX = "area:"

AUTO_COMPLETION_TAG = "auto:completion"


class DeliverableValidationError(ValueError):
    pass


def _clean_str(value, field: str, *, required: bool) -> str:
    if value is None:
        text = ""
    elif isinstance(value, str):
        text = value.strip()
    else:
        raise DeliverableValidationError(
            f"{field} must be a string (got {type(value).__name__})")
    if required and not text:
        raise DeliverableValidationError(f"{field} is required")
    return text


def _clean_source(raw) -> dict:
    if not isinstance(raw, dict):
        raise DeliverableValidationError(
            'source must be a dict with string keys "target_id" and "kind", '
            'e.g. {"target_id": "ms-42", "kind": "milestone"}')
    return {
        "target_id": _clean_str(raw.get("target_id"), "source.target_id",
                                 required=True),
        "kind": _clean_str(raw.get("kind"), "source.kind", required=True),
    }


def _clean_tags(raw) -> list:
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise DeliverableValidationError("tags must be a list of strings")
    out = []
    for t in raw:
        text = _clean_str(t, "tags[]", required=False)
        if text:
            out.append(text)
    return out


def _clean_status(raw) -> str:
    text = _clean_str(raw, "status", required=False) or STATUS_ACTIVE
    if text not in DELIVERABLE_STATUSES:
        raise DeliverableValidationError(
            f"status must be one of {sorted(DELIVERABLE_STATUSES)} (got {text!r})")
    return text


def normalize_deliverable_entry(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise DeliverableValidationError(
            "a deliverable entry must be a dict")
    return {
        "source": _clean_source(raw.get("source")),
        "category": _clean_str(raw.get("category"), "category", required=True),
        "title": _clean_str(raw.get("title"), "title", required=True),
        "summary": _clean_str(raw.get("summary"), "summary", required=True),
        "ref": _clean_str(raw.get("ref"), "ref", required=False),
        "tags": _clean_tags(raw.get("tags")),
        "status": _clean_status(raw.get("status")),
        "supersedes": _clean_str(raw.get("supersedes"), "supersedes",
                                 required=False) or None,
    }


def _log(data: dict) -> list:
    log = data.get(CHANGELOG_KEY)
    return log if isinstance(log, list) else []


def _copy_entry(entry: dict) -> dict:
    copy = dict(entry)
    if isinstance(entry.get("source"), dict):
        copy["source"] = dict(entry["source"])
    if isinstance(entry.get("tags"), list):
        copy["tags"] = list(entry["tags"])
    return copy


def _find_entry(data: dict, entry_id: str) -> dict | None:
    for entry in _log(data):
        if isinstance(entry, dict) and entry.get("id") == entry_id:
            return entry
    return None


def _mint_id(data: dict) -> str:
    existing = [e.get("id") for e in _log(data) if isinstance(e, dict)]
    return work_base.next_suffixed_id(existing, _ID_PREFIX)


def append_deliverable(data: dict, entry: dict, *,
                       at: str | None = None,
                       actor: str | None = None) -> dict:
    normalized = normalize_deliverable_entry(entry)
    stamped = {
        "id": _mint_id(data),
        **normalized,
        "at": at if at is not None else work_base.now_iso(),
        "actor": actor if actor is not None else work_base.current_actor(),
    }
    log = data.get(CHANGELOG_KEY)
    if not isinstance(log, list):
        log = []
        data[CHANGELOG_KEY] = log
    log.append(stamped)
    return _copy_entry(stamped)


def read_deliverables(data: dict, *,
                      status: str | None = None,
                      category: str | None = None,
                      source_target: str | None = None) -> list:
    if status is not None and status not in DELIVERABLE_STATUSES:
        raise DeliverableValidationError(
            f"status filter must be one of {sorted(DELIVERABLE_STATUSES)} "
            f"(got {status!r})")
    out = []
    for entry in _log(data):
        if not isinstance(entry, dict):
            continue
        if status is not None and entry.get("status") != status:
            continue
        if category is not None and entry.get("category") != category:
            continue
        if source_target is not None and \
                (entry.get("source") or {}).get("target_id") != source_target:
            continue
        out.append(_copy_entry(entry))
    return out


def _stamp_transition(entry: dict, status: str, at: str | None,
                      actor: str | None) -> None:
    entry["status"] = status
    entry["status_changed_at"] = at if at is not None else work_base.now_iso()
    entry["status_changed_by"] = (
        actor if actor is not None else work_base.current_actor())


def retire_deliverable(data: dict, entry_id: str, *,
                       reason: str = "",
                       at: str | None = None,
                       actor: str | None = None) -> dict:
    entry = _find_entry(data, entry_id)
    if entry is None:
        raise DeliverableValidationError(
            f"cannot retire unknown deliverable {entry_id!r}")
    _stamp_transition(entry, STATUS_RETIRED, at, actor)
    reason = (reason or "").strip()
    if reason:
        entry["retire_reason"] = reason
    return _copy_entry(entry)


def supersede_deliverable(data: dict, old_id: str, new_entry: dict, *,
                          at: str | None = None,
                          actor: str | None = None) -> dict:
    old = _find_entry(data, old_id)
    if old is None:
        raise DeliverableValidationError(
            f"cannot supersede unknown deliverable {old_id!r}")
    successor = append_deliverable(data, {**new_entry, "supersedes": old_id},
                                   at=at, actor=actor)
    _stamp_transition(old, STATUS_SUPERSEDED, at, actor)
    old["superseded_by"] = successor["id"]
    return successor


def active_deliverables(data: dict) -> list:
    entries = [e for e in _log(data) if isinstance(e, dict)]
    active = [e for e in entries if e.get("status") == STATUS_ACTIVE]
    superseded_by_live = {
        e.get("supersedes") for e in active if e.get("supersedes")}
    return [_copy_entry(e) for e in active
            if e.get("id") not in superseded_by_live]
