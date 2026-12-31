from __future__ import annotations

import functools as _functools

import datetime as _dt
import re

import date_window
import work_base
import work_model
import transition_approval as _ta
import report_primitive


def _now_iso() -> str:
    return work_base.now_iso()


def _get_actor() -> str:
    return work_base.current_actor()


def _clean_author(author: dict | None) -> dict:
    if not isinstance(author, dict):
        return {}
    out: dict = {}
    for k in ("user_id", "email", "display_name"):
        v = author.get(k)
        if isinstance(v, str) and v.strip():
            out[k] = v.strip()
    return out


VALID_STATUSES = {"todo", "in_progress", "in_review", "approved", "waiting", "done", "observing", "cancelled"}
VALID_ENTRY_TYPES = {"commit", "task", "note", "save", "pr", "run_record", "incident", "operation_task", "target-transition-approval"}

VALID_PR_STATUSES = {"open", "in_review", "approved", "merged", "closed"}
VALID_REVIEW_STATUSES = {"pending", "approved", "changes_requested", "rejected"}
VALID_RUN_STATUSES = {"ok", "warning", "error"}
VALID_INCIDENT_STATUSES = {"open", "resolved"}
VALID_TRANSITION_APPROVAL_STATUSES = {"pending", "approved", "cancelled"}
VALID_PRIORITIES = {"highest", "high", "medium", "low", "lowest"}
_PRIORITY_ALIASES = {"middle": "medium"}
_ACCEPTED_PRIORITIES = VALID_PRIORITIES | set(_PRIORITY_ALIASES)

UNTRIAGED_PRIORITY = "untriaged"
_STORABLE_PRIORITIES = _ACCEPTED_PRIORITIES | {UNTRIAGED_PRIORITY}

_PRIORITY_SCALE_ORDER = ["highest", "high", "medium", "low", "lowest"]

_PRIORITY_REQUIRED_MSG = (
    "Priority is required. Choose one of: "
    + ", ".join(_PRIORITY_SCALE_ORDER)
    + " (highest = 大目的への寄与が最大 / lowest = 最小)."
)

_UNTRIAGED_NOT_SEVERITY_MSG = (
    "'untriaged' is a sentinel, not a severity. Choose one of: "
    + ", ".join(_PRIORITY_SCALE_ORDER)
    + " (machine callers use --untriaged / allow_untriaged instead)."
)

_PRIORITY_MUTUALLY_EXCLUSIVE_MSG = (
    "--untriaged and an explicit priority are mutually exclusive; pass one or the other."
)


def normalize_priority(priority: str) -> str:
    return _PRIORITY_ALIASES.get(priority, priority)


def _resolve_priority_for_write(priority: str, *, allow_untriaged: bool,
                                required: bool = True) -> str:
    if allow_untriaged and priority and priority != UNTRIAGED_PRIORITY:
        raise ValueError(_PRIORITY_MUTUALLY_EXCLUSIVE_MSG)
    if priority:
        if priority == UNTRIAGED_PRIORITY:
            if not allow_untriaged:
                raise ValueError(_UNTRIAGED_NOT_SEVERITY_MSG)
            return UNTRIAGED_PRIORITY
        if priority not in _ACCEPTED_PRIORITIES:
            raise ValueError(
                f"Invalid priority: {priority}. Valid: {', '.join(_PRIORITY_SCALE_ORDER)}"
            )
        return normalize_priority(priority)
    if allow_untriaged:
        return UNTRIAGED_PRIORITY
    if required:
        raise ValueError(_PRIORITY_REQUIRED_MSG)
    return ""
VALID_MEMBER_ROLES = {"owner", "maintainer", "contributor", "viewer"}
VALID_OPERATION_STATUSES = {"todo", "in_progress", "open", "closed"}
VALID_OP_STATUSES = VALID_OPERATION_STATUSES
MS_ID_RE = re.compile(r"^ms-\d+$")
ENTRY_ID_RE = re.compile(r"^e-\d+$")
OP_ID_RE = re.compile(r"^op-\d+$")

SCHEDULE_DAYS = {
    "daily":    ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    "weekdays": ["mon", "tue", "wed", "thu", "fri"],
    "weekly":   ["fri"],
}


def validate_project(data: dict) -> None:
    if not isinstance(data, dict):
        raise ValueError("project.json must be a JSON object")
    for key in ("name", "milestones"):
        if key not in data:
            raise ValueError(f"Missing required field: {key}")
    if not isinstance(data["milestones"], list):
        raise ValueError("milestones must be an array")

    seen_ms_ids: dict[str, int] = {}
    seen_entry_ids: dict[str, int] = {}
    for ms in data["milestones"]:
        ms_id = ms.get("id", "")
        if ms_id and not MS_ID_RE.match(ms_id):
            raise ValueError(
                f"Milestone ID '{ms_id}' does not match required format 'ms-{{N}}'. "
                "IDs must be ms-1, ms-2, etc."
            )
        if ms_id:
            seen_ms_ids[ms_id] = seen_ms_ids.get(ms_id, 0) + 1
        if "tasks" in ms:
            raise ValueError(
                f"Milestone '{ms_id or '?'}' uses 'tasks' field. "
                "Use 'entries' instead. Do NOT edit project.json directly — use beacon CLI."
            )
        if ms.get("status") and ms["status"] not in VALID_STATUSES:
            raise ValueError(
                f"Milestone '{ms.get('id', '?')}' has invalid status '{ms['status']}'. "
                f"Valid: {', '.join(sorted(VALID_STATUSES))}"
            )
        for entry in ms.get("entries", []):
            _validate_entry(entry, ms.get("id", "?"), seen_entry_ids)

    seen_op_ids: dict[str, int] = {}
    for op in data.get("operations", []):
        op_id = op.get("id", "")
        if op_id and not OP_ID_RE.match(op_id):
            raise ValueError(
                f"Operation ID '{op_id}' does not match required format 'op-{{N}}'. "
                "IDs must be op-1, op-2, etc."
            )
        if op_id:
            seen_op_ids[op_id] = seen_op_ids.get(op_id, 0) + 1
        if op.get("status") and op["status"] not in VALID_OPERATION_STATUSES:
            raise ValueError(
                f"Operation '{op_id or '?'}' has invalid status '{op['status']}'. "
                f"Valid: {', '.join(sorted(VALID_OPERATION_STATUSES))}"
            )
        for entry in op.get("entries", []):
            _validate_entry(entry, op_id or "?", seen_entry_ids)

    duplicates: list[str] = []
    for ms_id, n in seen_ms_ids.items():
        if n > 1:
            duplicates.append(f"milestone '{ms_id}' appears {n} times")
    for eid, n in seen_entry_ids.items():
        if n > 1:
            duplicates.append(f"entry '{eid}' appears {n} times")
    for oid, n in seen_op_ids.items():
        if n > 1:
            duplicates.append(f"operation '{oid}' appears {n} times")
    if duplicates:
        raise ValueError(
            "Duplicate IDs in project data — data corruption. "
            + "; ".join(duplicates)
            + ". Use `beacon doctor` to inspect and "
              "`beacon milestone purge <ms-id> --index <n> --reason \"...\"` "
              "to remove the duplicate record."
        )


def find_duplicate_ids(data: dict) -> dict[str, dict[str, int]]:
    ms_counts: dict[str, int] = {}
    entry_counts: dict[str, int] = {}
    op_counts: dict[str, int] = {}

    def _walk_entry(entry: dict) -> None:
        eid = entry.get("id", "")
        if eid:
            entry_counts[eid] = entry_counts.get(eid, 0) + 1
        for child in entry.get("entries", []):
            _walk_entry(child)

    for ms in data.get("milestones", []):
        mid = ms.get("id", "")
        if mid:
            ms_counts[mid] = ms_counts.get(mid, 0) + 1
        for entry in ms.get("entries", []):
            _walk_entry(entry)
    for op in data.get("operations", []):
        oid = op.get("id", "")
        if oid:
            op_counts[oid] = op_counts.get(oid, 0) + 1
        for entry in op.get("entries", []):
            _walk_entry(entry)

    return {
        "milestones": {k: n for k, n in ms_counts.items() if n > 1},
        "entries":    {k: n for k, n in entry_counts.items() if n > 1},
        "operations": {k: n for k, n in op_counts.items() if n > 1},
    }


def _validate_entry(entry: dict, ms_id: str, seen_entry_ids: dict[str, int] | None = None) -> None:
    eid = entry.get("id", "")
    if eid and not ENTRY_ID_RE.match(eid):
        raise ValueError(
            f"Entry ID '{eid}' in {ms_id} does not match required format 'e-{{N}}'. "
            "IDs must be e-1, e-2, etc."
        )
    if eid and seen_entry_ids is not None:
        seen_entry_ids[eid] = seen_entry_ids.get(eid, 0) + 1
    if entry.get("type") and entry["type"] not in VALID_ENTRY_TYPES:
        raise ValueError(
            f"Entry '{entry.get('id', '?')}' in {ms_id} has invalid type '{entry['type']}'. "
            f"Valid: {', '.join(sorted(VALID_ENTRY_TYPES))}"
        )
    status = entry.get("status")
    if status:
        entry_type = entry.get("type")
        if entry_type == "run_record":
            valid_statuses = VALID_RUN_STATUSES
        elif entry_type == "incident":
            valid_statuses = VALID_INCIDENT_STATUSES
        elif entry_type == "target-transition-approval":
            valid_statuses = VALID_TRANSITION_APPROVAL_STATUSES
        else:
            valid_statuses = VALID_STATUSES
        if status not in valid_statuses:
            raise ValueError(
                f"Entry '{entry.get('id', '?')}' in {ms_id} has invalid status "
                f"'{status}' for type '{entry_type or 'unknown'}'. "
                f"Valid: {', '.join(sorted(valid_statuses))}"
            )
    for child in entry.get("entries", []):
        _validate_entry(child, ms_id, seen_entry_ids)


def find_milestones(data: dict, ms_id: str) -> list[dict]:
    import occupation
    return [ms for ms in occupation.target_records(data, "milestone")
            if ms.get("id") == ms_id]


def find_target_milestone(data: dict, ms_id: str = "", *, index: int | None = None) -> dict:
    if ms_id:
        matches = find_milestones(data, ms_id)
        if not matches:
            raise ValueError(f"Milestone not found: {ms_id}")
        if len(matches) == 1:
            if index is not None and index != 1:
                raise ValueError(
                    f"Milestone '{ms_id}' has only 1 record but --index {index} was given."
                )
            return matches[0]
        if index is None:
            raise ValueError(
                f"Ambiguous milestone '{ms_id}': {len(matches)} records exist "
                "(data corruption — Issue #14). Specify which one with "
                f"`--index <n>` where n is 1..{len(matches)}. Use "
                "`beacon milestone purge <ms-id> --index <n> --reason \"...\"` "
                "to remove the duplicate."
            )
        if index < 1 or index > len(matches):
            raise ValueError(
                f"--index {index} is out of range for '{ms_id}' "
                f"(valid: 1..{len(matches)})."
            )
        return matches[index - 1]

    import occupation
    active_list = [ms for ms in occupation.target_records(data, "milestone")
                   if ms["status"] == "in_progress"]
    if len(active_list) == 0:
        raise ValueError("No active milestone. Run: beacon milestone start <ms-id>")
    if len(active_list) > 1:
        ids = ", ".join(ms["id"] for ms in active_list)
        raise ValueError(f"Multiple active milestones. Specify with -m <ms-id>: {ids}")
    return active_list[0]


def resolve_recordable_milestone(data: dict, ms_id: str = "") -> dict | None:
    if not ms_id:
        active = [ms for ms in data.get("milestones", [])
                  if ms.get("status") == "in_progress"]
        if not active:
            return None
    return find_target_milestone(data, ms_id)


def next_entry_id(data: dict) -> str:
    ids: list[str] = []
    for ms in data["milestones"]:
        for entry in ms.get("entries", []):
            _collect_entry_ids(entry, ids)
    for op in data.get("operations", []):
        for entry in op.get("entries", []):
            _collect_entry_ids(entry, ids)
    return work_base.next_suffixed_id(ids, "e-")


def next_op_id(data: dict) -> str:
    ids = [op.get("id", "") for op in data.get("operations", [])]
    return work_base.next_suffixed_id(ids, "op-")


def _collect_entry_ids(entry: dict, out: list[str]) -> list[str]:
    eid = entry.get("id", "")
    if eid:
        out.append(eid)
    for child in entry.get("entries", []):
        _collect_entry_ids(child, out)
    return out


def find_entry(data: dict, entry_id: str):
    for ms in data["milestones"]:
        result = _find_entry_in(ms.get("entries", []), entry_id, ms)
        if result:
            return result
    for op in data.get("operations", []):
        result = _find_entry_in(op.get("entries", []), entry_id, op)
        if result:
            return result
    return None


def _find_entry_in(entries: list, entry_id: str, ms: dict):
    for i, entry in enumerate(entries):
        if entry.get("id") == entry_id:
            return (ms, entries, entry, i)
        children = entry.get("entries", [])
        result = _find_entry_in(children, entry_id, ms)
        if result:
            return result
    return None


def milestone_add(data: dict, title: str, target_date: str = "",
                   description: str = "", priority: str = "",
                   objective: str = "", acceptance_criteria: str = "",
                   owner: str = "", assignee: str = "",
                   author: dict | None = None,
                   allow_untriaged: bool = False) -> str:
    resolved_priority = _resolve_priority_for_write(
        priority, allow_untriaged=allow_untriaged
    )
    import occupation
    ms = occupation.create_target(
        data, "milestone", label=title,
        created_at=_now_iso(), created_by=_get_actor(), assignee=assignee,
        title=title, target_date=target_date, commits=[],
    )
    ms_id = ms["id"]
    if not assignee:
        ms.pop("assignee", None)
    if description:
        ms["description"] = description
    ms["priority"] = resolved_priority
    if objective:
        ms["objective"] = objective
    if acceptance_criteria:
        ms["acceptance_criteria"] = acceptance_criteria
    if owner:
        ms["owner"] = owner
    author_clean = _clean_author(author)
    if author_clean:
        ms.setdefault("meta", {})["author"] = author_clean
    return ms_id


def milestone_start(data: dict, ms_id: str) -> dict:
    import target_state
    try:
        rec, _old, _new = target_state.set_target_state(data, ms_id, "in_progress")
    except target_state.TargetStateError as exc:
        raise ValueError(str(exc)) from exc
    return rec


def claim_occupation(
    data: dict,
    target_id: str,
    *,
    session_id: str,
    machine: str = "",
    agent: str = "",
) -> tuple[dict, dict | None]:
    import occupation as _occ
    rec = _occ.find_target(data, target_id)
    if rec is None:
        raise ValueError(f"Target not found: {target_id}")
    previous = rec.get("occupation")
    rec["occupation"] = {
        "session_id": session_id,
        "machine": machine,
        "agent": agent,
        "claimed_at": _now_iso(),
    }
    return rec, previous


def release_occupation(
    data: dict, target_id: str, *, reason: str = "manual"
) -> tuple[dict, dict | None]:
    import occupation as _occ
    rec = _occ.find_target(data, target_id)
    if rec is None:
        raise ValueError(f"Target not found: {target_id}")
    released = rec.pop("occupation", None)
    return rec, released


def milestone_claim_occupation(
    data: dict,
    ms_id: str,
    *,
    session_id: str,
    machine: str = "",
    agent: str = "",
) -> tuple[dict, dict | None]:
    return claim_occupation(
        data, ms_id, session_id=session_id, machine=machine, agent=agent)


def milestone_release_occupation(
    data: dict, ms_id: str, *, reason: str = "manual"
) -> tuple[dict, dict | None]:
    return release_occupation(data, ms_id, reason=reason)


def milestone_record_occupation_event(
    data: dict,
    *,
    ms_id: str,
    event_type: str,
    session_id: str,
    machine: str = "",
    agent: str = "",
    reason: str = "",
) -> dict:
    if event_type not in {"claim", "release", "takeover"}:
        raise ValueError(
            f"Invalid occupation event_type: {event_type}. "
            f"Expected one of claim / release / takeover."
        )
    log = data.setdefault("worktree_sessions", [])
    event = {
        "event_id": f"wts-{len(log) + 1}",
        "ms_id": ms_id,
        "event_type": event_type,
        "session_id": session_id,
        "machine": machine,
        "agent": agent,
        "at": _now_iso(),
    }
    if reason:
        event["reason"] = reason
    log.append(event)
    return event


def _split_assignees(value) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        items = value
    else:
        items = str(value).split(",")
    return [s.strip() for s in items if s and s.strip()]


def milestone_assignee_add(data: dict, ms_id: str, actor: str) -> tuple[dict, bool]:
    actor = (actor or "").strip()
    if not actor:
        raise ValueError("actor must be a non-empty string")
    for ms in data["milestones"]:
        if ms["id"] != ms_id:
            continue
        status = ms.get("status", "todo")
        if status in ("done", "cancelled"):
            raise ValueError(
                f"Milestone {ms_id} is {status}; cannot add assignee."
            )
        current = _split_assignees(ms.get("assignee", ""))
        if actor in current:
            return ms, False
        current.append(actor)
        ms["assignee"] = current[0] if len(current) == 1 else ",".join(current)
        return ms, True
    raise ValueError(f"Milestone not found: {ms_id}")


def milestone_done(data: dict, ms_id: str, *, reason: str = "") -> dict:
    for ms in data["milestones"]:
        if ms["id"] == ms_id:
            ms["status"] = "done"
            meta = ms.setdefault("meta", {})
            meta["done_at"] = _now_iso()
            meta["done_by"] = _get_actor()
            if reason:
                meta["done_reason"] = reason
            return ms
    raise ValueError(f"Milestone not found: {ms_id}")


_WAITING_SOURCES = {"in_progress", "active", "observing"}


def milestone_wait(data: dict, ms_id: str, *, reason: str = "") -> dict:
    import target_state
    ms = None
    for m in data["milestones"]:
        if m["id"] == ms_id:
            ms = m
            break
    if ms is None:
        raise ValueError(f"Milestone not found: {ms_id}")
    current = ms.get("status", "todo")
    if current not in _WAITING_SOURCES:
        raise ValueError(
            f"Cannot wait milestone in status '{current}'. "
            f"Only active (in_progress) or observing milestones can "
            f"transition to waiting. "
            f"(todo → use start; done → use start to re-open)"
        )
    try:
        rec, _old, _new = target_state.set_target_state(
            data, ms_id, "waiting", reason=reason)
    except target_state.TargetStateError as exc:
        raise ValueError(str(exc)) from exc
    return rec


def milestone_update(data: dict, ms_id: str, *,
                     title: str = "", progress: str = "",
                     target_date: str = "", status: str = "",
                     description: str = "", reason: str = "",
                     priority: str = "", objective: str = "",
                     acceptance_criteria: str = "",
                     owner: str = "", assignee: str = "") -> dict:
    import occupation
    ms = occupation.find_target(data, ms_id, kind="milestone")
    if ms is None:
        raise ValueError(f"Milestone not found: {ms_id}")
    if title:
        work_model.set_target_label(ms, title, dual_write=True)
    if description is not None and description != "":
        ms["description"] = description
    if progress:
        try:
            ms["progress"] = max(0, min(100, int(progress)))
        except ValueError:
            pass
    if target_date:
        ms["target_date"] = target_date
    if priority:
        ms["priority"] = _resolve_priority_for_write(
            priority, allow_untriaged=False)
    if objective:
        ms["objective"] = objective
    if acceptance_criteria:
        ms["acceptance_criteria"] = acceptance_criteria
    if owner:
        ms["owner"] = "" if owner == "-" else owner
    if assignee:
        ms["assignee"] = "" if assignee == "-" else assignee
    if status:
        if status not in VALID_STATUSES:
            raise ValueError(
                f"Invalid status: {status}. Valid: {', '.join(sorted(VALID_STATUSES))}"
            )
        ms["status"] = status
        meta = ms.setdefault("meta", {})
        meta[f"{status}_at"] = _now_iso()
        meta[f"{status}_by"] = _get_actor()
        if reason:
            meta[f"{status}_reason"] = reason
    return ms


def milestone_purge(data: dict, ms_id: str, *, reason: str,
                     index: int | None = None) -> dict:
    if not reason:
        raise ValueError("milestone_purge requires a reason")
    matches: list[tuple[int, dict]] = [
        (i, ms) for i, ms in enumerate(data.get("milestones", []))
        if ms.get("id") == ms_id
    ]
    if not matches:
        raise ValueError(f"Milestone not found: {ms_id}")
    if len(matches) == 1:
        if index is not None and index != 1:
            raise ValueError(
                f"Milestone '{ms_id}' has only 1 record but --index {index} was given."
            )
        target_pos, target_ms = matches[0]
    else:
        if index is None:
            raise ValueError(
                f"Milestone '{ms_id}' has {len(matches)} records. "
                f"Specify which to purge with --index <n> (1..{len(matches)})."
            )
        if index < 1 or index > len(matches):
            raise ValueError(
                f"--index {index} is out of range for '{ms_id}' (valid: 1..{len(matches)})."
            )
        target_pos, target_ms = matches[index - 1]
    meta = target_ms.setdefault("meta", {})
    meta["purged_at"] = _now_iso()
    meta["purged_by"] = _get_actor()
    meta["purge_reason"] = reason
    data["milestones"].pop(target_pos)
    return target_ms


def find_operations(data: dict, op_id: str) -> list[dict]:
    return [op for op in data.get("operations", []) if op.get("id") == op_id]


def _collect_entry_matches(entries: list, entry_id: str, out: list) -> None:
    for i, entry in enumerate(entries):
        if entry.get("id") == entry_id:
            out.append((entries, i, entry))
        _collect_entry_matches(entry.get("entries", []), entry_id, out)


def find_entries(data: dict, entry_id: str) -> list[dict]:
    matches: list = []
    for ms in data.get("milestones", []):
        _collect_entry_matches(ms.get("entries", []), entry_id, matches)
    for op in data.get("operations", []):
        _collect_entry_matches(op.get("entries", []), entry_id, matches)
    return [entry for (_lst, _i, entry) in matches]


def entry_purge(data: dict, entry_id: str, *, reason: str,
                index: int | None = None) -> dict:
    if not reason:
        raise ValueError("entry_purge requires a reason")
    matches: list[tuple[list, int, dict]] = []
    for ms in data.get("milestones", []):
        _collect_entry_matches(ms.get("entries", []), entry_id, matches)
    for op in data.get("operations", []):
        _collect_entry_matches(op.get("entries", []), entry_id, matches)
    if not matches:
        raise ValueError(f"Entry not found: {entry_id}")
    if len(matches) == 1:
        if index is not None and index != 1:
            raise ValueError(
                f"Entry '{entry_id}' has only 1 record but --index {index} was given."
            )
        parent_list, pos, target = matches[0]
    else:
        if index is None:
            raise ValueError(
                f"Entry '{entry_id}' has {len(matches)} records. "
                f"Specify which to purge with --index <n> (1..{len(matches)})."
            )
        if index < 1 or index > len(matches):
            raise ValueError(
                f"--index {index} is out of range for '{entry_id}' (valid: 1..{len(matches)})."
            )
        parent_list, pos, target = matches[index - 1]
    meta = target.setdefault("meta", {})
    meta["purged_at"] = _now_iso()
    meta["purged_by"] = _get_actor()
    meta["purge_reason"] = reason
    parent_list.pop(pos)
    return target


def operation_purge(data: dict, op_id: str, *, reason: str,
                    index: int | None = None) -> dict:
    if not reason:
        raise ValueError("operation_purge requires a reason")
    matches: list[tuple[int, dict]] = [
        (i, op) for i, op in enumerate(data.get("operations", []))
        if op.get("id") == op_id
    ]
    if not matches:
        raise ValueError(f"Operation not found: {op_id}")
    if len(matches) == 1:
        if index is not None and index != 1:
            raise ValueError(
                f"Operation '{op_id}' has only 1 record but --index {index} was given."
            )
        target_pos, target_op = matches[0]
    else:
        if index is None:
            raise ValueError(
                f"Operation '{op_id}' has {len(matches)} records. "
                f"Specify which to purge with --index <n> (1..{len(matches)})."
            )
        if index < 1 or index > len(matches):
            raise ValueError(
                f"--index {index} is out of range for '{op_id}' (valid: 1..{len(matches)})."
            )
        target_pos, target_op = matches[index - 1]
    meta = target_op.setdefault("meta", {})
    meta["purged_at"] = _now_iso()
    meta["purged_by"] = _get_actor()
    meta["purge_reason"] = reason
    data["operations"].pop(target_pos)
    return target_op


def milestone_delete(data: dict, ms_id: str, *, reason: str = "") -> dict:
    for ms in data["milestones"]:
        if ms["id"] == ms_id:
            ms["status"] = "cancelled"
            meta = ms.setdefault("meta", {})
            meta["cancelled_at"] = _now_iso()
            meta["cancelled_by"] = _get_actor()
            if reason:
                meta["cancel_reason"] = reason
            return ms
    raise ValueError(f"Milestone not found: {ms_id}")


def members_list(data: dict) -> list:
    members = data.get("members")
    if not isinstance(members, list):
        return []
    return members


def member_add(data: dict, member_id: str, *, name: str = "", email: str = "",
               role: str = "contributor") -> dict:
    if not member_id or not member_id.strip():
        raise ValueError("Member id is required")
    member_id = member_id.strip()
    if role not in VALID_MEMBER_ROLES:
        raise ValueError(
            f"Invalid role: {role}. Valid: {', '.join(sorted(VALID_MEMBER_ROLES))}"
        )
    members = data.setdefault("members", [])
    if not isinstance(members, list):
        members = []
        data["members"] = members
    for m in members:
        if isinstance(m, dict) and m.get("id") == member_id:
            raise ValueError(f"Member already exists: {member_id}")
    new_member = {
        "id": member_id,
        "name": name or member_id,
        "email": email,
        "role": role,
        "added_at": _now_iso(),
        "added_by": _get_actor(),
    }
    members.append(new_member)
    return new_member


def member_remove(data: dict, member_id: str, *, reason: str = "") -> dict:
    members = data.get("members", [])
    if not isinstance(members, list):
        raise ValueError(f"Member not found: {member_id}")
    for i, m in enumerate(members):
        if isinstance(m, dict) and m.get("id") == member_id:
            if m.get("role") == "owner":
                raise ValueError(
                    f"Cannot remove owner {member_id}. "
                    "Promote another member with `beacon member role <id> owner` first."
                )
            removed = members.pop(i)
            return removed
    raise ValueError(f"Member not found: {member_id}")


def member_set_role(data: dict, member_id: str, role: str) -> dict:
    if role not in VALID_MEMBER_ROLES:
        raise ValueError(
            f"Invalid role: {role}. Valid: {', '.join(sorted(VALID_MEMBER_ROLES))}"
        )
    members = data.get("members", [])
    if not isinstance(members, list):
        raise ValueError(f"Member not found: {member_id}")
    for m in members:
        if isinstance(m, dict) and m.get("id") == member_id:
            m["role"] = role
            return m
    raise ValueError(f"Member not found: {member_id}")


def task_add(data: dict, ms_id: str, description: str, *,
             entry_type: str = "task", date: str = "",
             detail: str = "", requested_by: str = "",
             priority: str = "", motivation: str = "",
             acceptance_criteria: str = "", deadline: str = "",
             author: dict | None = None,
             allow_untriaged: bool = False) -> str:
    import occupation
    target = occupation.resolve_target(data, ms_id)
    meta = {}
    if requested_by:
        meta["requested_by"] = requested_by
    resolved_priority = _resolve_priority_for_write(
        priority, allow_untriaged=allow_untriaged,
        required=(entry_type == "task"),
    )
    if resolved_priority:
        meta["priority"] = resolved_priority
    now = _now_iso()
    meta["created_by"] = _get_actor()
    author_clean = _clean_author(author)
    if author_clean:
        meta["author"] = author_clean
    import occupation
    optional: dict = {}
    if detail:
        optional["detail"] = detail
    if motivation:
        optional["motivation"] = motivation
    if acceptance_criteria:
        optional["acceptance_criteria"] = acceptance_criteria
    if deadline:
        optional["deadline"] = deadline
    entry = occupation.add_work_item(
        data, target["id"], description=description, item_type=entry_type,
        date=date or now, created_at=now, done_at=None, meta=meta, **optional)
    return entry["id"]


def task_done(data: dict, entry_id: str, *, date: str = "", reason: str = "",
              outcome: str = "", acknowledge: bool = False,
              ac_verdicts: list = None, ac_waive: str = "",
              ac_flag_names: tuple = (),
              decided_by: str = "", evidence: list = None,
              capture_decision: bool = True,
              author: dict | None = None) -> tuple[dict, dict]:
    import occupation
    ms, entry = occupation.set_entry_state(
        data, entry_id, "done", at=date or _now_iso(),
        actor=_get_actor(), reason=reason, outcome=outcome,
        acknowledge=acknowledge, ac_verdicts=ac_verdicts, ac_waive=ac_waive,
        ac_flag_names=ac_flag_names, verb="task done")
    if not entry.get("date"):
        entry["date"] = entry["done_at"]
    author_clean = _clean_author(author)
    if author_clean:
        entry.setdefault("meta", {})["done_by_user"] = author_clean
    if capture_decision:
        _stage_task_done_decision(entry_id, entry, reason=reason,
                                  ac_verdicts=ac_verdicts, ac_waive=ac_waive,
                                  decided_by=decided_by, evidence=evidence)
    return ms, entry


def _stage_task_done_decision(entry_id: str, entry: dict, *, reason: str = "",
                              ac_verdicts: list = None, ac_waive: str = "",
                              decided_by: str = "",
                              evidence: list = None) -> dict:
    import decision_outbox
    verdict_notes = []
    for v in (ac_verdicts or []):
        text = v if isinstance(v, str) else ""
        if not text.strip():
            continue
        parts = text.split(":", 2)
        idx = parts[0].strip() or "?"
        verdict = (parts[1].strip() if len(parts) > 1 else "") or "?"
        verdict_notes.append(f"{idx}:{verdict}")
    payload = {
        "kind": "task-done",
        "decision": "done",
        "context": (f"task={entry_id or '?'} "
                    + (f"acceptance={'/'.join(verdict_notes)}" if verdict_notes
                       else ("acceptance=waived" if ac_waive
                             else "acceptance=no-criteria"))),
        "rationale": (reason or None),
        "decided_by": (decided_by or "").strip()
                      or decision_outbox.decided_by_for_actor(_get_actor()),
        "evidence": [e for e in (evidence or []) if e],
        "related": {"task_id": entry_id or None},
    }
    if ac_waive:
        payload["acceptance_waiver"] = ac_waive
    return decision_outbox.stage(
        payload, verify=lambda d, _id=entry_id: _task_is_done(d, _id))


def _task_is_done(data: dict, entry_id: str) -> bool:
    if not entry_id:
        return False
    found = find_entry(data, entry_id)
    if not found:
        return False
    return (found[2] or {}).get("status") == "done"


def task_update(data: dict, entry_id: str, *,
                description: str = "", status: str = "",
                detail: str = "",
                motivation: str = "", acceptance_criteria: str = "",
                behavior: str = "", priority: str = "", deadline: str = "",
                author: dict | None = None) -> tuple[dict, dict]:
    result = find_entry(data, entry_id)
    if not result:
        raise ValueError(f"Entry not found: {entry_id}")
    ms, _, entry, _ = result
    changed = False
    if description:
        entry["description"] = description
        changed = True
    if status:
        if status not in VALID_STATUSES:
            raise ValueError(
                f"Invalid status: {status}. Valid: {', '.join(sorted(VALID_STATUSES))}"
            )
        import terminal_gate
        if status in terminal_gate.terminal_statuses():
            raise ValueError(
                f"status={status!r} はこの経路からは書けません。終端状態への遷移は"
                f"監査エントリ (理由) を運ぶ専用の動詞を通してください: "
                f"done は `beacon task done {entry_id} --reason \"...\"`、"
                f"cancelled は `beacon task cancel {entry_id} --reason \"...\"` "
                f"(理由を意図して省くなら --acknowledge)。属性の書き換えと"
                f"ライフサイクルの遷移は別の責務です (ms-166 e-6893)。"
            )
        entry["status"] = status
        changed = True
    if detail:
        entry["detail"] = detail
        changed = True
    if motivation:
        entry["motivation"] = motivation
        changed = True
    if acceptance_criteria:
        entry["acceptance_criteria"] = acceptance_criteria
        changed = True
    if behavior:
        entry["behavior"] = behavior
        changed = True
    if deadline:
        entry["deadline"] = deadline
        changed = True
    if priority:
        entry.setdefault("meta", {})["priority"] = _resolve_priority_for_write(
            priority, allow_untriaged=False)
        changed = True
    if changed:
        author_clean = _clean_author(author)
        if author_clean:
            meta = entry.setdefault("meta", {})
            meta["updated_by_user"] = author_clean
    return ms, entry


def task_delete(data: dict, entry_id: str, *, reason: str = "",
                acknowledge: bool = False) -> dict:
    result = find_entry(data, entry_id)
    if not result:
        raise ValueError(f"Entry not found: {entry_id}")
    _, _, entry, _ = result
    return work_base.stamp_cancel(entry, reason=reason,
                                  acknowledge=acknowledge,
                                  verb="task cancel")


def sweep_trashed_in_project(data: dict, *, days: int = 30,
                             apply: bool = True) -> dict:
    cutoff = _days_ago_iso(days)
    ms_purged: list[str] = []
    task_purged: list[str] = []

    keep_ms: list[dict] = []
    for ms in data.get("milestones", []) or []:
        meta = ms.get("meta", {}) or {}
        cancelled_at = meta.get("cancelled_at", "")
        if (
            ms.get("status") == "cancelled"
            and cancelled_at
            and cancelled_at < cutoff
        ):
            ms_purged.append(ms.get("id", ""))
            continue
        keep_ms.append(ms)
    if apply:
        data["milestones"] = keep_ms

    def _filter_entries(entries: list[dict]) -> list[dict]:
        out: list[dict] = []
        for e in entries or []:
            meta = e.get("meta", {}) or {}
            cancelled_at = meta.get("cancelled_at", "")
            if (
                e.get("type") == "task"
                and work_model.is_cancelled(e)
                and cancelled_at
                and cancelled_at < cutoff
            ):
                task_purged.append(e.get("id", ""))
                continue
            children = e.get("entries")
            if children:
                e_children = _filter_entries(children)
                if apply:
                    e["entries"] = e_children
            out.append(e)
        return out

    for ms in keep_ms:
        filtered = _filter_entries(ms.get("entries", []) or [])
        if apply:
            ms["entries"] = filtered

    return {
        "ms_purged_ids": [i for i in ms_purged if i],
        "task_purged_ids": [i for i in task_purged if i],
    }


def _days_ago_iso(days: int) -> str:
    import datetime
    cutoff = datetime.datetime.now() - datetime.timedelta(days=int(days))
    return cutoff.isoformat()


def _days_ago_from(iso_ts: str) -> int | None:
    if not iso_ts:
        return None
    import datetime
    try:
        clean = iso_ts.split("+")[0].split("Z")[0]
        when = datetime.datetime.fromisoformat(clean)
    except (ValueError, TypeError):
        return None
    delta = datetime.datetime.now() - when
    return max(0, delta.days)


def entry_move(data: dict, entry_id: str, *,
               task_id: str = "", ms_id: str = "") -> None:
    if not task_id and not ms_id:
        raise ValueError("Must specify task_id or ms_id")

    src = find_entry(data, entry_id)
    if not src:
        raise ValueError(f"Entry not found: {entry_id}")
    _, src_list, entry, src_idx = src

    if ms_id:
        target_ms = None
        for ms in data["milestones"]:
            if ms["id"] == ms_id:
                target_ms = ms
                break
        if not target_ms:
            raise ValueError(f"Milestone not found: {ms_id}")
        src_list.pop(src_idx)
        target_ms.setdefault("entries", []).append(entry)
    else:
        dst = find_entry(data, task_id)
        if not dst:
            raise ValueError(f"Task not found: {task_id}")
        _, _, task_entry, _ = dst
        if task_entry.get("id") == entry_id:
            raise ValueError("Cannot move entry under itself")
        src_list.pop(src_idx)
        task_entry.setdefault("entries", []).append(entry)


def update_progress(milestone: dict, progress_str: str) -> None:
    if progress_str:
        try:
            p = int(progress_str)
            milestone["progress"] = max(0, min(100, p))
        except ValueError:
            return

    p = milestone.get("progress", 0)
    if p > 0 and milestone.get("status") == "todo":
        milestone["status"] = "in_progress"


def auto_update_summary(data: dict, max_entries: int = 5) -> None:
    all_entries = []
    for ms in data.get("milestones", []):
        all_entries.extend(_collect_entries_flat(ms.get("entries", [])))

    all_entries.sort(key=lambda x: (x[0], x[1]), reverse=True)
    recent = all_entries[:max_entries]

    if not recent:
        return

    recent.reverse()
    trail = " → ".join(desc for _, _, desc in recent)
    data["summary"] = f"直近の流れ: {trail}"


def _collect_entries_flat(entries: list) -> list:
    result = []
    for entry in entries:
        created = entry.get("created_at") or entry.get("date") or ""
        eid = entry.get("id", "e-0")
        try:
            id_num = int(eid.split("-", 1)[1]) if "-" in eid else 0
        except (ValueError, IndexError):
            id_num = 0
        if created:
            result.append((created, id_num, entry.get("description", "")))
        result.extend(_collect_entries_flat(entry.get("entries", [])))
    return result


def check_duplicate_commit(entries: list, commit_hash: str) -> bool:
    for entry in entries:
        if entry.get("type") == "commit" and entry.get("meta", {}).get("hash", "").startswith(commit_hash):
            return True
        if check_duplicate_commit(entry.get("entries", []), commit_hash):
            return True
    return False


def log_commit(data: dict, *, ms_id: str = "", commit_hash: str,
               message: str, date: str, summary: str = "",
               progress: str = "", behavior: str = "",
               resolves: str = "", resolves_explicit: bool = False,
               actor: dict | None = None,
               session_id: str = "", source: str = "",
               author: dict | None = None) -> dict:
    report = report_primitive.make_report(
        kind="commit",
        actor=_commit_report_actor(actor, session_id),
        payload={
            "hash": commit_hash,
            "message": message,
            "date": date,
            "summary": summary,
            "progress": progress,
            "behavior": behavior,
            "resolves": resolves,
            "resolves_explicit": resolves_explicit,
            "ms_id": ms_id,
            "actor": actor or {},
            "author": author or {},
        },
        subject=ms_id,
        session_id=session_id,
        source=source,
        occurred_at=date or "",
        origin_verb="log",
        evidence=[commit_hash] if commit_hash else [],
    )
    rules = report_primitive.new_authoring_registry()
    report_primitive.register_authoring_rule(rules, "commit", commit_authoring_rule)
    outcome = report_primitive.apply_report(data, report, rules=rules, seen={})
    if outcome.get("status") == "authored":
        return outcome["result"]
    raise RuntimeError(f"commit report was not authored: {outcome}")


def _commit_report_actor(actor: dict | None, session_id: str) -> str:
    label = ""
    if isinstance(actor, dict):
        label = actor.get("machine") or actor.get("agent") or ""
    return label or session_id or "cli"


def commit_authoring_rule(project_data: dict, report: dict) -> dict:
    payload = report.get("payload") or {}
    ms_id = report.get("subject", "") or payload.get("ms_id", "")
    commit_hash = payload.get("hash", "")
    message = payload.get("message", "")
    date = payload.get("date", "")
    summary = payload.get("summary", "")
    progress = payload.get("progress", "")
    behavior = payload.get("behavior", "")
    resolves = payload.get("resolves", "")
    resolves_explicit = bool(payload.get("resolves_explicit", False))
    actor = payload.get("actor") or None
    author = payload.get("author") or None
    session_id = report.get("session_id", "")
    source = report.get("source", "")

    target = find_target_milestone(project_data, ms_id)
    entries = target.setdefault("entries", [])

    if check_duplicate_commit(entries, commit_hash):
        if progress:
            update_progress(target, progress)
        return {"status": "duplicate", "hash": commit_hash,
                "milestone": target["id"], "progress": target.get("progress", 0)}

    now = _now_iso()
    meta = {"hash": commit_hash, "message": message}
    if resolves:
        meta["resolves"] = resolves
    if actor:
        clean = {}
        if actor.get("machine"):
            clean["machine"] = actor["machine"]
        if actor.get("agent"):
            clean["agent"] = actor["agent"]
        if clean:
            meta["actor"] = clean
    if session_id:
        meta["session_id"] = session_id
    if source:
        meta["source"] = source
    author_clean = _clean_author(author)
    if author_clean:
        meta["author"] = author_clean
    commit_entry = {
        "id": next_entry_id(project_data),
        "type": "commit",
        "description": summary or message,
        "date": date or now,
        "created_at": now,
        "done_at": now,
        "status": "done",
        "meta": meta,
    }
    if behavior:
        commit_entry["behavior"] = behavior

    resolve_ids = re.findall(r'e-\d+', resolves or "")
    if resolve_ids:
        matched_task = _find_task_by_ids(entries, resolve_ids)
    elif resolves_explicit:
        matched_task = None
    else:
        commit_text = (summary or "") + " " + (message or "")
        matched_task = _find_matching_task(entries, commit_text)

    if matched_task:
        work_model.link_evidence(commit_entry, matched_task["id"])
        matched_task.setdefault("entries", []).append(commit_entry)
    else:
        entries.append(commit_entry)

    update_progress(target, progress)
    auto_update_summary(project_data)

    result = {
        "status": "logged",
        "hash": commit_hash,
        "entry_id": commit_entry["id"],
        "milestone": target["id"],
        "milestone_title": work_model.target_label(target),
        "progress": target.get("progress", 0),
    }
    if matched_task:
        result["matched_task"] = matched_task["id"]
    return result


def _tokenize(text: str) -> set:
    en_words = re.findall(r'[a-zA-Z_]{2,}', text.lower())
    ja_text = re.sub(r'[a-zA-Z0-9_\s]+', ' ', text)
    ja_chunks = re.split(r'[のをにはがでとからまでもへや、。・\s]+', ja_text)
    ja_tokens = [c for c in ja_chunks if len(c) >= 2]
    return set(en_words + ja_tokens)


def _find_task_by_ids(entries: list, ids: list):
    id_set = set(ids)
    for entry in entries:
        if entry.get("type") == "task" and entry.get("id") in id_set:
            return entry
        nested = _find_task_by_ids(entry.get("entries", []), ids)
        if nested is not None:
            return nested
    return None


def _find_matching_task(entries: list, commit_text: str):
    id_matches = re.findall(r'e-\d+', commit_text)
    if id_matches:
        for entry in entries:
            if entry.get("id") in id_matches and entry.get("type") == "task":
                return entry

    commit_tokens = _tokenize(commit_text)
    if not commit_tokens:
        return None

    candidates = []
    for entry in entries:
        if entry.get("type") != "task" or not work_model.is_open(entry):
            continue
        task_text = entry.get("description", "") + " " + entry.get("detail", "")
        task_tokens = _tokenize(task_text)
        if not task_tokens:
            continue
        overlap = len(commit_tokens & task_tokens)
        if overlap > 0:
            score = overlap / min(len(commit_tokens), len(task_tokens))
            candidates.append((score, overlap, entry))

    if not candidates:
        return None

    candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
    best_score, best_overlap, best_entry = candidates[0]
    if best_overlap >= 2 or (best_overlap >= 1 and best_score >= 0.3):
        return best_entry
    return None


def _find_imported_issue_numbers(data: dict) -> set:
    imported = set()
    for ms in data.get("milestones", []):
        for entry in _iter_all_entries(ms.get("entries", [])):
            n = entry.get("meta", {}).get("issue_number")
            if n is not None:
                imported.add(int(n))
    return imported


def _iter_all_entries(entries: list):
    for entry in entries:
        yield entry
        yield from _iter_all_entries(entry.get("entries", []))


def issue_import(data: dict, *, ms_id: str = "", number: int, url: str,
                 title: str = "", body: str = "", date: str = "") -> str:
    report = report_primitive.make_report(
        kind="issue_import",
        actor=_get_actor() or "cli",
        payload={
            "number": number,
            "url": url,
            "title": title,
            "body": body,
            "date": date,
            "ms_id": ms_id,
            "created_by": _get_actor(),
        },
        subject=ms_id,
        occurred_at=date or "",
        origin_verb="issue_import",
        evidence=[url] if url else [],
    )
    rules = report_primitive.new_authoring_registry()
    report_primitive.register_authoring_rule(
        rules, "issue_import", issue_import_authoring_rule)
    outcome = report_primitive.apply_report(data, report, rules=rules, seen={})
    if outcome.get("status") == "authored":
        return outcome["result"]["entry_id"]
    raise RuntimeError(f"issue_import report was not authored: {outcome}")


def issue_import_authoring_rule(project_data: dict, report: dict) -> dict:
    payload = report.get("payload") or {}
    ms_id = report.get("subject", "") or payload.get("ms_id", "")
    number = payload.get("number")
    url = payload.get("url", "")
    title = payload.get("title", "")
    body = payload.get("body", "")
    date = payload.get("date", "")
    created_by = payload.get("created_by") or _get_actor()

    target = find_target_milestone(project_data, ms_id)
    entries = target.setdefault("entries", [])
    eid = next_entry_id(project_data)
    now = _now_iso()
    description = f"#{number}: {title}" if title else f"Issue #{number}"
    imported_priority = _resolve_priority_for_write("", allow_untriaged=True)
    entry = {
        "id": eid,
        "type": "task",
        "description": description,
        "date": date or now,
        "created_at": now,
        "done_at": None,
        "status": "todo",
        "meta": {
            "issue_number": number,
            "issue_url": url,
            "created_by": created_by,
            "priority": imported_priority,
        },
    }
    if body and body.strip():
        entry["detail"] = body.strip()[:500]
    entries.append(entry)
    return {"status": "imported", "entry_id": eid,
            "issue_number": number, "milestone": target["id"]}


def pr_add(data: dict, *, ms_id: str = "", url: str, author: str = "",
           intent: str = "", date: str = "", title: str = "",
           commits: list = None, session_id: str = "") -> str:
    import re as _re
    target = find_target_milestone(data, ms_id)
    entries = target.setdefault("entries", [])
    eid = next_entry_id(data)
    eid_num = int(eid.split("-")[1])

    pr_number, canonical_url = identify_pr(url)
    if canonical_url:
        url = canonical_url

    description = title or (f"PR#{pr_number}" if pr_number else url)

    child_entries = []
    for i, commit in enumerate(commits or [], start=1):
        sha = commit.get("oid", "")
        msg = commit.get("messageHeadline", "") or (sha[:7] if sha else "commit")
        child_entries.append({
            "id": f"e-{eid_num + i}",
            "type": "commit",
            "description": msg,
            "date": date,
            "created_at": date,
            "status": "done",
            "meta": {"hash": sha[:7] if sha else ""},
        })

    meta = {
        "url": url,
        "author": author,
        "pr_number": pr_number,
        "pr_repo": extract_pr_repo_from_url(url),
        "pr_status": "in_review",
        "review_status": "pending",
        "intent": intent,
        "review_rationale": None,
    }
    if session_id:
        meta["session_id"] = session_id
    entry = {
        "id": eid,
        "type": "pr",
        "description": description,
        "date": date,
        "created_at": date,
        "done_at": None,
        "status": "in_review",
        "meta": meta,
    }
    if child_entries:
        entry["entries"] = child_entries

    entries.append(entry)
    return eid


def _append_review_history(meta: dict, *, status: str,
                            rationale: str = "", actor: str = "") -> None:
    history = meta.setdefault("review_history", [])
    if not isinstance(history, list):
        history = []
        meta["review_history"] = history
    history.append({
        "at": _now_iso(),
        "status": status,
        "rationale": rationale or "",
        "actor": actor or _get_actor(),
    })


def pr_request_review(data: dict, entry_id: str) -> tuple[dict, dict]:
    result = find_entry(data, entry_id)
    if not result:
        raise ValueError(f"Entry not found: {entry_id}")
    ms, _, entry, _ = result
    if entry.get("type") != "pr":
        raise ValueError(f"Entry {entry_id} is not a pr entry")
    meta = entry.setdefault("meta", {})
    meta["pr_status"] = "in_review"
    meta["review_status"] = "pending"
    meta["review_requested_at"] = _now_iso()
    entry["status"] = "in_review"
    _append_review_history(meta, status="pending")
    return ms, entry


def pr_request_changes(data: dict, entry_id: str, *, rationale: str = "") -> tuple[dict, dict]:
    result = find_entry(data, entry_id)
    if not result:
        raise ValueError(f"Entry not found: {entry_id}")
    ms, _, entry, _ = result
    if entry.get("type") != "pr":
        raise ValueError(f"Entry {entry_id} is not a pr entry")
    meta = entry.setdefault("meta", {})
    meta["pr_status"] = "in_review"
    meta["review_status"] = "changes_requested"
    meta["reviewed_at"] = _now_iso()
    entry["status"] = "in_review"
    if rationale:
        meta["review_rationale"] = rationale
    _append_review_history(meta, status="changes_requested", rationale=rationale)
    return ms, entry


def pr_record_review(data: dict, entry_id: str, *, review_text: str,
                     verdict: str, date: str = "") -> tuple[dict, dict, dict]:
    import datetime as _dt
    result = find_entry(data, entry_id)
    if not result:
        raise ValueError(f"Entry not found: {entry_id}")
    ms, _, entry, _ = result
    if entry.get("type") != "pr":
        raise ValueError(f"Entry {entry_id} is not a pr entry")

    now = _now_iso()
    note_eid = next_entry_id(data)
    note_entry = {
        "id": note_eid,
        "type": "note",
        "description": f"[AI Review] {verdict}",
        "detail": review_text,
        "date": date or now,
        "created_at": now,
        "done_at": now,
        "status": "done",
    }
    entry.setdefault("entries", []).append(note_entry)

    meta = entry.setdefault("meta", {})
    meta["review_status"] = verdict
    if verdict == "approved":
        meta["pr_status"] = "approved"
        entry["status"] = "approved"
    else:
        meta["pr_status"] = "in_review"
        entry["status"] = "in_review"
    _append_review_history(meta, status=verdict, rationale=review_text[:200])

    return ms, entry, note_entry


def pr_merge(data: dict, entry_id: str, *, date: str = "") -> tuple[dict, dict]:
    import datetime as _dt
    result = find_entry(data, entry_id)
    if not result:
        raise ValueError(f"Entry not found: {entry_id}")
    ms, _, entry, _ = result
    if entry.get("type") != "pr":
        raise ValueError(f"Entry {entry_id} is not a pr entry")
    meta = entry.setdefault("meta", {})
    now = _now_iso()
    meta["pr_status"] = "merged"
    meta["merged_at"] = now
    entry["status"] = "done"
    entry["done_at"] = date or now

    pr_commit_hashes = set()
    for child in entry.get("entries", []) or []:
        if isinstance(child, dict) and child.get("type") == "commit":
            h = (child.get("meta") or {}).get("hash", "")
            if h:
                pr_commit_hashes.add(h[:7])

    if pr_commit_hashes:
        linked = 0
        for ms_iter in data.get("milestones", []):
            if not isinstance(ms_iter, dict):
                continue
            for ent in ms_iter.get("entries", []) or []:
                if not isinstance(ent, dict) or ent.get("type") != "commit":
                    continue
                if any(ent is c for c in entry.get("entries", []) or []):
                    continue
                ent_meta = ent.get("meta") or {}
                ent_hash = (ent_meta.get("hash") or "")[:7]
                if ent_hash and ent_hash in pr_commit_hashes:
                    ent_meta = ent.setdefault("meta", {})
                    ent_meta["pr_id"] = entry_id
                    linked += 1
        meta["linked_commits"] = linked

    return ms, entry


def pr_close(data: dict, entry_id: str) -> tuple[dict, dict]:
    result = find_entry(data, entry_id)
    if not result:
        raise ValueError(f"Entry not found: {entry_id}")
    ms, _, entry, _ = result
    if entry.get("type") != "pr":
        raise ValueError(f"Entry {entry_id} is not a pr entry")
    meta = entry.setdefault("meta", {})
    meta["pr_status"] = "closed"
    meta["closed_at"] = _now_iso()
    entry["status"] = "cancelled"
    return ms, entry


def pr_approve(data: dict, entry_id: str, *, rationale: str = "") -> tuple[dict, dict]:
    result = find_entry(data, entry_id)
    if not result:
        raise ValueError(f"Entry not found: {entry_id}")
    ms, _, entry, _ = result
    if entry.get("type") != "pr":
        raise ValueError(f"Entry {entry_id} is not a pr entry")
    meta = entry.setdefault("meta", {})
    meta["pr_status"] = "approved"
    meta["review_status"] = "approved"
    meta["reviewed_at"] = _now_iso()
    entry["status"] = "approved"
    if rationale:
        meta["review_rationale"] = rationale
    _append_review_history(meta, status="approved", rationale=rationale)
    return ms, entry


def pr_reject(data: dict, entry_id: str, *, rationale: str = "") -> tuple[dict, dict]:
    result = find_entry(data, entry_id)
    if not result:
        raise ValueError(f"Entry not found: {entry_id}")
    ms, _, entry, _ = result
    if entry.get("type") != "pr":
        raise ValueError(f"Entry {entry_id} is not a pr entry")
    meta = entry.setdefault("meta", {})
    meta["pr_status"] = "closed"
    meta["review_status"] = "rejected"
    meta["reviewed_at"] = _now_iso()
    meta["closed_at"] = _now_iso()
    entry["status"] = "cancelled"
    if rationale:
        meta["review_rationale"] = rationale
    _append_review_history(meta, status="rejected", rationale=rationale)
    return ms, entry


_APPROVAL_TARGET_KINDS = {
    "ms": "milestone", "op": "operation", "opp": "opportunity", "acc": "account",
}


def _approval_target_kind(target_id: str) -> str:
    return _APPROVAL_TARGET_KINDS.get(target_id.split("-", 1)[0], "")


def _find_approval_target(data: dict, target_id: str) -> dict:
    kind = _approval_target_kind(target_id)
    if kind == "milestone":
        return find_target_milestone(data, target_id)
    if kind == "operation":
        ops = find_operations(data, target_id)
        if not ops:
            raise ValueError(f"Operation not found: {target_id}")
        return ops[0]
    raise ValueError(
        f"transition approval not supported for target {target_id!r} "
        f"(kind={kind or 'unknown'}); sales opportunity は既存 judge 経路で確定する"
    )


def _all_target_task_ids(target: dict) -> list:
    out = []

    def _walk(entries):
        for e in entries or []:
            if (e.get("type") or "task") == "task":
                out.append(e)
            _walk(e.get("entries", []))

    _walk(target.get("entries", []))
    return out


def tasks_blocking_attainment(target: dict, entry: dict) -> list:
    still_open = [t for t in _all_target_task_ids(target)
                  if _ta.normalize_task_status(t.get("status")) not in ("done", "cancelled")]
    return _ta.blocks_attainment_backlog(entry, still_open)


def unstarted_priority_tasks(target: dict) -> list:
    out = []

    def _walk(entries):
        for e in entries or []:
            if _ta.is_backlog_gated(e):
                out.append(e)
            _walk(e.get("entries", []))

    _walk(target.get("entries", []))
    return out


def target_transition_approval_add(data: dict, target_id: str, *, old_state: str,
                                   new_state: str, intent: str = "",
                                   evidence: list = None, actor: str = "",
                                   session_id: str = "") -> str:
    target = _find_approval_target(data, target_id)
    entry = _ta.build_transition_approval(
        entry_id=next_entry_id(data), target_id=target_id,
        target_kind=_approval_target_kind(target_id),
        old_state=old_state, new_state=new_state, intent=intent,
        evidence=evidence, actor=actor, created_at=_now_iso(),
    )
    if session_id:
        entry["meta"]["session_id"] = session_id
    target.setdefault("entries", []).append(entry)
    return entry["id"]


class EvidenceRequiredError(ValueError):
    pass


class BacklogUndisposedError(ValueError):
    def __init__(self, entry_id, undisposed):
        self.entry_id = entry_id
        self.undisposed = undisposed
        super().__init__(entry_id)


class BacklogBlockedError(ValueError):
    def __init__(self, entry_id, blocking):
        self.entry_id = entry_id
        self.blocking = blocking
        super().__init__(entry_id)


def target_transition_approval_approve(data: dict, entry_id: str, *,
                                       rationale: str = "", actor: str = "",
                                       gate: dict = None,
                                       allow_no_evidence: bool = False,
                                       allow_undisposed_backlog: bool = False):
    result = find_entry(data, entry_id)
    if not result:
        raise ValueError(f"Entry not found: {entry_id}")
    container, _, entry, _ = result
    if entry.get("type") != "target-transition-approval":
        raise ValueError(f"Entry {entry_id} is not a transition-approval entry")
    if not _ta.has_review_evidence(entry):
        if not allow_no_evidence:
            raise EvidenceRequiredError(entry_id)
        gate = dict(gate or {})
        gate["no_evidence_ack"] = True
    backlog = unstarted_priority_tasks(container) if container else []
    blocking = tasks_blocking_attainment(container, entry) if container else []
    undisposed = _ta.undisposed_backlog(entry, backlog)
    if blocking or undisposed:
        if not allow_undisposed_backlog:
            if blocking:
                raise BacklogBlockedError(entry_id, blocking)
            raise BacklogUndisposedError(entry_id, undisposed)
        gate = dict(gate or {})
        gate["backlog_check_skipped"] = True
    new_state = _ta.append_verdict(entry, status="approved", rationale=rationale,
                                   actor=actor, at=_now_iso(), gate=gate)
    return entry, new_state


def target_transition_approval_attach_evidence(data: dict, entry_id: str, *,
                                               verdict: str, summary: str,
                                               source: str = "",
                                               actor: str = "") -> dict:
    result = find_entry(data, entry_id)
    if not result:
        raise ValueError(f"Entry not found: {entry_id}")
    _, _, entry, _ = result
    if entry.get("type") != "target-transition-approval":
        raise ValueError(f"Entry {entry_id} is not a transition-approval entry")
    if entry.get("status") != "pending":
        raise ValueError(
            f"Entry {entry_id} is not pending (status={entry.get('status')}); "
            f"独立レビュー証拠は verdict の前に添付します")
    _ta.append_review_evidence(entry, verdict=verdict, summary=summary,
                               source=source, actor=actor, at=_now_iso())
    return entry


def target_transition_approval_attach_disposition(data: dict, entry_id: str, *,
                                                  task_id: str, verdict: str,
                                                  reason: str = "", source: str = "",
                                                  actor: str = "") -> dict:
    result = find_entry(data, entry_id)
    if not result:
        raise ValueError(f"Entry not found: {entry_id}")
    target, _, entry, _ = result
    if entry.get("type") != "target-transition-approval":
        raise ValueError(f"Entry {entry_id} is not a transition-approval entry")
    if entry.get("status") != "pending":
        raise ValueError(
            f"Entry {entry_id} is not pending (status={entry.get('status')}); "
            f"disposition は verdict の前に記録します")
    task_ids = {t.get("id") for t in _all_target_task_ids(target)}
    if task_id not in task_ids:
        raise ValueError(
            f"{task_id} is not a task of {entry['meta'].get('target_id')} — "
            f"a disposition must name a task that exists on this target "
            f"(check the id; dispositions for other targets belong on their own "
            f"approval entry)")
    _ta.append_disposition(entry, task_id=task_id, verdict=verdict, reason=reason,
                           source=source, actor=actor, at=_now_iso())
    return entry


def target_transition_approval_reject(data: dict, entry_id: str, *,
                                      rationale: str = "", actor: str = "",
                                      gate: dict = None) -> dict:
    result = find_entry(data, entry_id)
    if not result:
        raise ValueError(f"Entry not found: {entry_id}")
    _, _, entry, _ = result
    if entry.get("type") != "target-transition-approval":
        raise ValueError(f"Entry {entry_id} is not a transition-approval entry")
    _ta.append_verdict(entry, status="rejected", rationale=rationale, actor=actor,
                       at=_now_iso(), gate=gate)
    return entry


def _extract_pr_number_from_url(url: str) -> int | None:
    if not url:
        return None
    import re as _re
    m = _re.search(r"/pull/(\d+)(?:[/?#].*)?$", url.strip())
    if m:
        try:
            return int(m.group(1))
        except (TypeError, ValueError):
            return None
    return None


def extract_pr_repo_from_url(url: str) -> str:
    if not url:
        return ""
    m = re.search(
        r"^[a-zA-Z][a-zA-Z0-9+.\-]*://[^/\s]+/([^/\s]+)/([^/\s]+)/pull/\d+"
        r"(?:[/?#].*)?$",
        str(url).strip())
    if not m:
        return ""
    candidate = f"{m.group(1)}/{m.group(2)}"
    if not is_repo_slug(candidate):
        return ""
    return candidate


def same_repo(a: str, b: str) -> bool:
    return bool(a and b) and a.lower() == b.lower()


def pr_fetched_floor(gh_prs: list) -> int | None:
    return min((row["number"] for row in gh_prs or []
                if isinstance(row, dict) and isinstance(row.get("number"), int)), default=None)


def recorded_pr_repo(entry: dict) -> str:
    meta = entry.get("meta") or {} if isinstance(entry, dict) else {}
    repo = str(meta.get("pr_repo") or "").strip()
    if repo and is_repo_slug(repo):
        return repo
    return extract_pr_repo_from_url(
        str((entry or {}).get("url") or meta.get("url") or ""))


_REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9._\-]+/[A-Za-z0-9._\-]+$")


def url_has_unparseable_repo(ref: str) -> bool:
    ref = str(ref or "").strip()
    if "://" not in ref:
        return False
    if _extract_pr_number_from_url(ref) is None:
        return False
    return not extract_pr_repo_from_url(ref)


def is_repo_slug(value: str) -> bool:
    return bool(_REPO_SLUG_RE.match(str(value or "").strip()))


def identify_pr(ref: str) -> tuple:
    if not ref:
        return (None, None)
    ref = str(ref).strip()
    n = _extract_pr_number_from_url(ref)
    if n is not None:
        import re as _re_c
        m = _re_c.match(r"(.*?/pull/\d+)", ref)
        return (n, m.group(1) if m else ref)
    if ref.isdigit():
        try:
            n = int(ref)
        except (TypeError, ValueError):
            return (None, None)
        return ((n, None) if n > 0 else (None, None))
    return (None, None)


PR_SYNC_TRANSITION_KINDS = frozenset({"merge", "close"})

PR_SYNC_ACTION_KINDS = frozenset({
    "merge",
    "close",
    "skip",
    "unreadable",
    "unmatched",
    "out_of_window",
    "other_repo",
    "duplicate",
    "blocked_by_duplicate",
    "duplicate_human_decided",
})


def _pr_sync_action(action: str, *, entry_id: str, pr_number, from_status: str,
                    to_status: str, reason: str, needs_repair=None,
                    canonical_url=None, **extra) -> dict:
    if action not in PR_SYNC_ACTION_KINDS:
        raise ValueError(
            f"未知の突合 action 種別: {action!r}。"
            f"PR_SYNC_ACTION_KINDS に足してください (consumer も更新が要ります)")
    out = {
        "entry_id": entry_id,
        "actionable": action in PR_SYNC_TRANSITION_KINDS,
        "pr_number": pr_number,
        "action": action,
        "from_status": from_status,
        "to_status": to_status,
        "reason": reason,
        "needs_repair": needs_repair,
        "canonical_url": canonical_url,
    }
    out.update(extra)
    return out


def plan_pr_sync(data: dict, gh_prs: list, *, fetched_floor: int | None = None) -> list:
    gh_by_number: dict = {}
    for row in gh_prs or []:
        if not isinstance(row, dict):
            continue
        num = row.get("number")
        if not isinstance(num, int):
            continue
        gh_by_number[num] = ((row.get("state") or "").upper(), row.get("url") or "")

    gh_repos = {extract_pr_repo_from_url(url) for _state, url in gh_by_number.values()} - {""}

    actions: list = []
    seen_numbers: dict = {}

    def _walk(entries: list):
        for e in entries or []:
            if isinstance(e, dict) and e.get("type") == "pr":
                meta = e.get("meta") or {}
                raw_url = meta.get("url", "")
                pr_num = meta.get("pr_number")
                canonical = None
                if not isinstance(pr_num, int) or pr_num <= 0:
                    pr_num, canonical = identify_pr(raw_url)
                if not pr_num:
                    actions.append(_pr_sync_action(
                        "unreadable", entry_id=e.get("id", ""), pr_number=0, from_status=e.get("status", ""), to_status=e.get("status", ""), reason=f"どの PR か判別できない (url={raw_url!r}, pr_number={meta.get('pr_number')!r})"))
                    _walk(e.get("entries", []))
                    continue
                needs_repair = (not isinstance(meta.get("pr_number"), int)
                                or _extract_pr_number_from_url(raw_url) is None)
                seen_numbers.setdefault(pr_num, {}).setdefault(
                    recorded_pr_repo(e).lower(), []).append(e.get("id", ""))
                gh_row = gh_by_number.get(pr_num)
                gh_state, gh_url = gh_row if gh_row else ("", "")
                _rec_repo = recorded_pr_repo(e)
                _other_repo = bool(_rec_repo and gh_repos
                                   and not any(same_repo(_rec_repo, r) for r in gh_repos))
                if _other_repo:
                    gh_state = gh_url = ""
                if not canonical and gh_url:
                    canonical = gh_url
                _act = _functools.partial(
                    _pr_sync_action, entry_id=e.get("id", ""), pr_number=pr_num,
                    needs_repair=needs_repair, canonical_url=canonical)
                if _other_repo:
                    actions.append(_act(
                        "other_repo", from_status=e.get("status", ""), to_status=e.get("status", ""), reason=(
                            f"別リポジトリ ({_rec_repo}) の PR なので照合していない")))
                    _walk(e.get("entries", []))
                    continue
                if not gh_state:
                    _out_of_window = (fetched_floor is not None
                                      and pr_num < fetched_floor)
                    actions.append(_act(
                        ("out_of_window" if _out_of_window else "unmatched"), from_status=e.get("status", ""), to_status=e.get("status", ""), reason=(
                            f"照合した範囲の外 (取得できた最小 PR#{fetched_floor} より古い)"
                            if _out_of_window else
                            "GitHub 側にこの PR が見つからない (消された / 別リポジトリ / 権限)")))
                    _walk(e.get("entries", []))
                    continue
                cur_status = e.get("status", "")
                if gh_state == "MERGED":
                    if cur_status in ("done",) or meta.get("pr_status") == "merged":
                        actions.append(_act(
                            "skip", from_status=cur_status, to_status=cur_status, reason="already merged in beacon"))
                    else:
                        actions.append(_act(
                            "merge", from_status=cur_status, to_status="done", reason="GitHub MERGED but beacon not yet"))
                elif gh_state == "CLOSED":
                    if cur_status in ("cancelled",) or meta.get("pr_status") == "closed":
                        actions.append(_act(
                            "skip", from_status=cur_status, to_status=cur_status, reason="already closed in beacon"))
                    else:
                        actions.append(_act(
                            "close", from_status=cur_status, to_status="cancelled", reason="GitHub CLOSED but beacon not yet"))
                else:
                    actions.append(_act(
                        "skip", from_status=cur_status, to_status=cur_status, reason="GitHub 上はまだ open"))
            if isinstance(e, dict):
                _walk(e.get("entries", []))

    for ms in data.get("milestones", []):
        if isinstance(ms, dict):
            _walk(ms.get("entries", []))

    duplicated_ids: set = set()
    for num, by_repo in sorted(seen_numbers.items()):
        unknown = list(by_repo.get("", []))
        known = {r: ids for r, ids in by_repo.items() if r}
        for repo, ids in sorted(known.items()):
            if len(ids) > 1:
                duplicated_ids |= set(ids)
                actions.append(_pr_sync_action(
                    "duplicate", entry_id=ids[0], pr_number=num, from_status="", to_status="", reason=f"同じ {repo} の PR#{num} を指す記録が {len(ids)} 件: {', '.join(ids)}", duplicate_entry_ids=ids))
        if unknown and (len(unknown) + sum(len(i) for i in known.values())) > 1:
            ids = unknown + [i for _r, lst in sorted(known.items()) for i in lst]
            duplicated_ids |= set(ids)
            actions.append(_pr_sync_action(
                "duplicate", entry_id=ids[0], pr_number=num, from_status="", to_status="", reason=f"PR#{num} を指す記録が {len(ids)} 件あるが、うち {len(unknown)} 件はどのリポジトリの PR か判定できない (url が壊れている / 構造化フィールドが無い) ため、別リポジトリの同番号かどうかを機械で決められない: {', '.join(ids)}", duplicate_entry_ids=ids))

    for act in actions:
        if (act.get("action") in ("merge", "close")
                and act.get("entry_id") in duplicated_ids):
            act["intended_action"] = act["action"]
            act["intended_to_status"] = act.get("to_status")
            act["to_status"] = act.get("from_status")
            if work_model.is_cancelled({"status": act.get("from_status")}):
                act["blocked_reason"] = (
                    f"同じ PR#{act.get('pr_number')} を指す記録が複数あり、この記録は"
                    "人が理由をつけて取り消し済み。終端なので動かさない "
                    "(決める必要はもう無い)")
                act["action"] = "duplicate_human_decided"
            else:
                act["blocked_reason"] = (
                    f"同じ PR#{act.get('pr_number')} を指す記録が複数あるため自動では"
                    f"動かさない (元の状態: {act.get('from_status')})。"
                    "どれを残すかを決めてから揃える")
                act["action"] = "blocked_by_duplicate"

    return actions


def apply_pr_sync(data: dict, actions: list) -> dict:
    summary = {"merged": 0, "closed": 0, "skipped": 0, "repaired": 0,
               "unreadable": 0, "unmatched": 0, "duplicate": 0,
               "out_of_window": 0, "other_repo": 0, "blocked_by_duplicate": 0,
               "duplicate_human_decided": 0, "errors": []}
    for act in actions or []:
        eid = act.get("entry_id", "")
        a = act.get("action", "")
        if a in ("unreadable", "unmatched", "duplicate", "out_of_window", "other_repo",
                 "blocked_by_duplicate", "duplicate_human_decided"):
            summary[a] += 1
            if (a in ("unmatched", "out_of_window", "other_repo", "blocked_by_duplicate",
                      "duplicate_human_decided")
                    and eid and act.get("needs_repair")):
                if _repair_pr_identity(data, eid, act):
                    summary["repaired"] += 1
            continue
        if not eid:
            summary["skipped"] += 1
            continue
        if act.get("needs_repair") and _repair_pr_identity(data, eid, act):
            summary["repaired"] += 1
        if a == "skip":
            summary["skipped"] += 1
            continue
        try:
            if a == "merge":
                pr_merge(data, eid)
                summary["merged"] += 1
            elif a == "close":
                pr_close(data, eid)
                summary["closed"] += 1
            else:
                raise ValueError(
                    f"apply_pr_sync が知らない action 種別: {a!r} "
                    f"(entry {eid})。PR_SYNC_ACTION_KINDS に足したら、"
                    f"apply_pr_sync と cmd_pr._print_pr_sync_plan と "
                    f"scripts/session-start-github.py の pr_sections を更新してください")
        except ValueError as e:
            summary["errors"].append({"entry_id": eid, "error": str(e)})
    return summary


def _repair_pr_identity(data: dict, entry_id: str, act: dict) -> bool:
    pr_num = act.get("pr_number")
    if not isinstance(pr_num, int) or pr_num <= 0:
        return False
    hit = find_entry(data, entry_id)
    if not hit:
        return False
    entry = hit[2]
    meta = entry.setdefault("meta", {})
    changed = False
    if not isinstance(meta.get("pr_number"), int) or meta.get("pr_number") != pr_num:
        meta["pr_number"] = pr_num
        changed = True
    canonical = act.get("canonical_url")
    if canonical and _extract_pr_number_from_url(meta.get("url", "")) is None:
        meta["url"] = canonical
        changed = True
    return changed


def check_duplicate_save(entries: list, source: str, url: str, revision_id: str) -> bool:
    if source == "manual":
        return False
    for entry in entries:
        if entry.get("type") == "save":
            meta = entry.get("meta", {})
            if meta.get("source") == source:
                if url and meta.get("url") == url:
                    return True
                if revision_id and meta.get("revision_id") == revision_id:
                    return True
        if check_duplicate_save(entry.get("entries", []), source, url, revision_id):
            return True
    return False


def save_entry(data: dict, *, ms_id: str = "", description: str,
               source: str, date: str, url: str = "",
               revision_id: str = "", hash: str = "",
               progress: str = "", tool: str = "") -> dict:
    target = find_target_milestone(data, ms_id)
    entries = target.setdefault("entries", [])

    if check_duplicate_save(entries, source, url, revision_id):
        if progress:
            update_progress(target, progress)
        return {"status": "duplicate", "milestone": target["id"],
                "progress": target.get("progress", 0)}

    now = _now_iso()
    entry = {
        "id": next_entry_id(data),
        "type": "save",
        "description": description,
        "date": date or now,
        "created_at": now,
        "done_at": now,
        "status": "done",
        "meta": {"source": source},
    }
    if url:
        entry["meta"]["url"] = url
    if revision_id:
        entry["meta"]["revision_id"] = revision_id
    if hash:
        entry["meta"]["hash"] = hash
    if tool:
        entry["meta"]["tool"] = tool
    entries.append(entry)
    update_progress(target, progress)

    return {"status": "saved", "entry_id": entry["id"],
            "milestone": target["id"], "progress": target.get("progress", 0)}


def milestone_depends(data: dict, ms_id: str, depends_on: list) -> dict:
    all_ids = {ms["id"] for ms in data["milestones"]}
    for dep_id in depends_on:
        if dep_id == ms_id:
            raise ValueError("Milestone cannot depend on itself")
        if dep_id not in all_ids:
            raise ValueError(f"Dependency not found: {dep_id}")
    for ms in data["milestones"]:
        if ms["id"] == ms_id:
            if depends_on:
                ms["depends_on"] = depends_on
            elif "depends_on" in ms:
                del ms["depends_on"]
            return ms
    raise ValueError(f"Milestone not found: {ms_id}")


def milestone_workspace(data: dict, ms_id: str, workspace: str) -> dict:
    for ms in data["milestones"]:
        if ms["id"] == ms_id:
            if workspace:
                ms["workspace"] = workspace
            elif "workspace" in ms:
                del ms["workspace"]
            return ms
    raise ValueError(f"Milestone not found: {ms_id}")


def milestone_worktree_set(
    data: dict,
    ms_id: str,
    workspace_branch: str,
    workspace_path: str,
    executor: str,
    executor_assigned_at: str,
) -> dict:
    for ms in data["milestones"]:
        if ms["id"] == ms_id:
            if workspace_branch:
                ms["workspace_branch"] = workspace_branch
            if workspace_path:
                ms["workspace_path"] = workspace_path
            if executor:
                ms["executor"] = executor
            if executor_assigned_at:
                ms["executor_assigned_at"] = executor_assigned_at
            return ms
    raise ValueError(f"Milestone not found: {ms_id}")


def milestone_worktree_clear(data: dict, ms_id: str) -> dict:
    for ms in data["milestones"]:
        if ms["id"] == ms_id:
            for field in ("workspace_path", "workspace_branch", "executor", "executor_assigned_at"):
                ms.pop(field, None)
            return ms
    raise ValueError(f"Milestone not found: {ms_id}")


def milestone_graph(data: dict) -> dict:
    nodes = []
    edges = []
    id_set = set()

    for ms in data["milestones"]:
        if ms.get("status") == "cancelled":
            continue
        ms_id = ms["id"]
        id_set.add(ms_id)
        nodes.append({
            "id": ms_id,
            "title": work_model.target_label(ms),
            "status": ms.get("status", ""),
            "progress": ms.get("progress", 0),
            "workspace": ms.get("workspace"),
            "depends_on": ms.get("depends_on", []),
        })
        for dep in ms.get("depends_on", []):
            edges.append({"from": ms_id, "to": dep, "type": "depends_on"})

    for ms in data["milestones"]:
        if ms.get("status") == "cancelled":
            continue
        for entry in ms.get("entries", []):
            req_by = entry.get("meta", {}).get("requested_by", "")
            if req_by and req_by in id_set:
                edges.append({"from": req_by, "to": ms["id"],
                              "type": "cross_task", "task_id": entry.get("id", "")})

    in_degree = {n["id"]: 0 for n in nodes}
    for n in nodes:
        for dep in n["depends_on"]:
            if dep in in_degree:
                in_degree[n["id"]] += 1

    waves = []
    remaining = dict(in_degree)
    while remaining:
        wave = sorted([nid for nid, deg in remaining.items() if deg == 0])
        if not wave:
            wave = sorted(remaining.keys())
            waves.append({"wave": len(waves) + 1, "milestones": wave, "cycle": True})
            break
        waves.append({"wave": len(waves) + 1, "milestones": wave})
        for nid in wave:
            del remaining[nid]
        for n in nodes:
            if n["id"] in remaining:
                for dep in n["depends_on"]:
                    if dep in {w for w in wave}:
                        remaining[n["id"]] -= 1

    return {"nodes": nodes, "edges": edges, "waves": waves}


ENTRY_JSON_ALWAYS = ("id", "type", "description", "status", "created_at", "done_at")

ENTRY_JSON_HANDLED_SEPARATELY = frozenset({"entries"})

_ENTRY_JSON_EMPTY = (None, "", [], {}, ())


def entries_to_json(entries: list) -> list:
    result = []
    for e in entries:
        item = {
            "id": e.get("id", ""),
            "type": e.get("type", ""),
            "description": e.get("description", ""),
            "status": e.get("status", "todo"),
            "created_at": e.get("created_at", e.get("date", "")),
            "done_at": e.get("done_at"),
        }
        for key, value in e.items():
            if key in item or key in ENTRY_JSON_HANDLED_SEPARATELY:
                continue
            if value in _ENTRY_JSON_EMPTY:
                continue
            item[key] = value
        if "priority" not in item:
            stored = e.get("meta")
            if isinstance(stored, dict) and stored.get("priority"):
                item["priority"] = stored["priority"]
        children = e.get("entries", [])
        if children:
            item["entries"] = entries_to_json(children)
        result.append(item)
    return result


def count_task_status(entries: list) -> tuple[int, int]:
    PR_DONE_STATUSES = ("done", "cancelled", "approved", "merged", "closed")
    total = 0
    done = 0
    for e in entries:
        etype = e.get("type")
        if etype in ("task", "commit", "pr", "save"):
            total += 1
            estatus = e.get("status")
            if etype == "pr":
                if estatus in PR_DONE_STATUSES:
                    done += 1
            else:
                if estatus in (work_model.DONE_STATUS, work_model.CANCELLED_STATUS):
                    done += 1
        t, d = count_task_status(e.get("entries", []))
        total += t
        done += d
    return total, done


def project_targets(data: dict) -> list:
    targets = []
    for ms in data.get("milestones", []):
        if ms.get("status") == work_model.CANCELLED_STATUS:
            continue
        total, done = count_task_status(ms.get("entries", []))
        targets.append({
            "id": ms.get("id", ""),
            "label": work_model.target_label(ms),
            "status": ms.get("status", "todo"),
            "kind": "milestone",
            "work_items_total": total,
            "work_items_done": done,
            "detail": {
                "progress": ms.get("progress", 0),
                "target_date": ms.get("target_date", ""),
                "priority": ms.get("priority", ""),
            },
        })
    return targets


def filter_cancelled(entries: list, show_all: bool = False) -> list:
    if show_all:
        return entries
    result = []
    for e in entries:
        if work_model.is_cancelled(e):
            continue
        filtered = dict(e)
        children = e.get("entries", [])
        if children:
            filtered["entries"] = filter_cancelled(children, show_all)
        result.append(filtered)
    return result


def milestone_prepare_info(ms: dict) -> dict:
    entries = ms.get("entries", [])
    total_tasks, done_tasks = count_task_status(entries)

    all_flat = _collect_entries_flat(entries)
    all_flat.sort(key=lambda x: (x[0], x[1]), reverse=True)
    recent = [{"date": d, "description": desc} for d, _, desc in all_flat[:5]]

    pending_tasks = []
    for e in entries:
        if e.get("type") == "task" and work_model.is_open(e):
            pending_tasks.append({"id": e["id"], "description": e.get("description", "")})

    return {
        "id": ms["id"],
        "title": work_model.target_label(ms),
        "status": ms.get("status", ""),
        "progress": ms.get("progress", 0),
        "total_tasks": total_tasks,
        "done_tasks": done_tasks,
        "pending_tasks": pending_tasks,
        "recent_entries": recent,
    }


def collect_retro_entries(entries: list, since: str, until: str,
                          undated: dict | None = None) -> list:
    result = []
    for entry in entries:
        stamps = date_window.stamps_of(entry, date_window.RETRO_ENTRY_STAMPS)
        date = stamps[0] if stamps else ""
        status = entry.get("status", "")
        if status == "cancelled":
            continue
        verdict = date_window.classify(date, since, until)
        in_range = verdict == date_window.IN_WINDOW
        if verdict == date_window.UNDATED and undated is not None:
            key = entry.get("type", "") or "unknown"
            undated[key] = undated.get(key, 0) + 1

        children = entry.get("entries", [])
        child_results = collect_retro_entries(
            children, since, until, undated) if children else []

        if in_range or child_results:
            item = {
                "id": entry.get("id", ""),
                "type": entry.get("type", ""),
                "description": entry.get("description", ""),
                "status": status,
                "date": date,
            }
            if entry.get("detail"):
                item["detail"] = entry["detail"]
            if entry.get("meta"):
                item["meta"] = entry["meta"]
            if entry.get("done_at"):
                item["done_at"] = entry["done_at"]
            if child_results:
                item["entries"] = child_results
            if in_range:
                result.append(item)

    return result



def deploy_void(data: dict, deploy_id: str, *, reason: str) -> dict:
    for dep in data.get("deployments", []):
        if dep.get("id") == deploy_id:
            dep["voided"] = True
            dep["void_reason"] = reason
            dep["voided_at"] = _now_iso()
            dep["voided_by"] = _get_actor()
            return dep
    raise ValueError(f"Deployment not found: {deploy_id}")


def _find_operation(data: dict, op_id: str) -> dict:
    for op in data.get("operations", []):
        if op.get("id") == op_id:
            return op
    raise ValueError(f"Operation not found: {op_id}")


def operation_open(data: dict, title: str, *,
                   schedule: str = "weekdays", log_source: str = "",
                   status: str = "open", activation_hint: str = "",
                   objective: str = "", acceptance_criteria: str = "",
                   priority: str = "",
                   author: dict | None = None) -> tuple[dict, dict]:
    if schedule not in SCHEDULE_DAYS:
        raise ValueError(f"Invalid schedule: {schedule}. Valid: {', '.join(sorted(SCHEDULE_DAYS))}")
    if status not in VALID_OP_STATUSES:
        raise ValueError(f"Invalid status: {status}. Valid: {', '.join(sorted(VALID_OP_STATUSES))}")
    if priority and priority not in _ACCEPTED_PRIORITIES:
        raise ValueError(f"Invalid priority: {priority}. Valid: {', '.join(sorted(VALID_PRIORITIES))}")
    op_id = next_op_id(data)
    op = {
        "id": op_id,
        "title": title,
        "label": title,
        "status": status,
        "opened_at": _now_iso() if status == "open" else None,
        "closed_at": None,
        "schedule": {
            "frequency": schedule,
            "days": SCHEDULE_DAYS[schedule],
        },
        "log_source": log_source or op_id,
        "entries": [],
    }
    if activation_hint:
        op["activation_hint"] = activation_hint
    if objective:
        op["objective"] = objective
    if acceptance_criteria:
        op["acceptance_criteria"] = acceptance_criteria
    if priority:
        op["priority"] = normalize_priority(priority)
    author_clean = _clean_author(author)
    if author_clean:
        op.setdefault("meta", {})["author"] = author_clean
    data.setdefault("operations", []).append(op)
    return data, op


LIFECYCLE_TRANSITIONS: dict[str, dict[str, frozenset[str]]] = {
    "operation": {
        "todo": frozenset({"in_progress", "open", "closed"}),
        "in_progress": frozenset({"open", "closed"}),
        "open": frozenset({"closed"}),
        "closed": frozenset(),
    },
    "acquisition": {
        "todo": frozenset({"in_progress", "done"}),
        "in_progress": frozenset({"done"}),
        "done": frozenset(),
    },
}


def validate_lifecycle_transition(kind: str, from_status: str, to_status: str) -> None:
    table = LIFECYCLE_TRANSITIONS.get(kind)
    if table is None:
        return
    if from_status == to_status:
        return
    allowed = table.get(from_status, frozenset())
    if to_status not in allowed:
        legal = sorted(allowed) if allowed else "none (terminal state)"
        raise ValueError(
            f"illegal {kind} transition {from_status!r} → {to_status!r}. "
            f"Allowed from {from_status!r}: {legal}. "
            f"(To revive a terminal record use `purge` / manual edit.)"
        )


def operation_set_status(data: dict, op_id: str, status: str) -> dict:
    if status not in VALID_OP_STATUSES:
        raise ValueError(f"Invalid status: {status}. Valid: {', '.join(sorted(VALID_OP_STATUSES))}")
    op = _find_operation(data, op_id)
    prev = op["status"]
    validate_lifecycle_transition("operation", prev, status)
    op["status"] = status
    if status == "open" and not op.get("opened_at"):
        op["opened_at"] = _now_iso()
    if status == "closed":
        op["closed_at"] = _now_iso()
    op.setdefault("meta", {})[f"{status}_at"] = _now_iso()
    op.setdefault("meta", {})[f"{status}_by"] = _get_actor()
    return op


OPERATION_EXECUTION_CYCLE: dict[str, frozenset[str]] = {
    "idle": frozenset({"due", "paused"}),
    "due": frozenset({"running", "paused"}),
    "running": frozenset({"idle", "paused"}),
    "paused": frozenset({"idle"}),
}
EXECUTION_PHASE_FIELD = "execution_phase"
EXECUTION_PHASE_INITIAL = "idle"
EXECUTION_PHASE_PAUSED = "paused"
VALID_EXECUTION_PHASES = frozenset(OPERATION_EXECUTION_CYCLE)


def operation_execution_phase(op: dict) -> str:
    if not isinstance(op, dict):
        return EXECUTION_PHASE_INITIAL
    return op.get(EXECUTION_PHASE_FIELD) or EXECUTION_PHASE_INITIAL


def operation_set_execution_phase(data: dict, op_id: str, to_phase: str, *,
                                  actor: str = "", reason: str = "") -> dict:
    import target_descriptor as _td
    want = (to_phase or "").strip()
    if want not in VALID_EXECUTION_PHASES:
        raise ValueError(
            f"Invalid execution phase: {want!r}. "
            f"Valid: {', '.join(sorted(VALID_EXECUTION_PHASES))}")
    op = _find_operation(data, op_id)
    cur = operation_execution_phase(op)
    if cur == want:
        return op
    adjacency = {k: sorted(v) for k, v in OPERATION_EXECUTION_CYCLE.items()}
    if not _td.adjacency_allows(adjacency, cur, want):
        allowed = sorted(OPERATION_EXECUTION_CYCLE.get(cur, frozenset()))
        raise ValueError(
            f"illegal operation execution transition {cur!r} → {want!r}. "
            f"Allowed from {cur!r}: {allowed or 'none'}.")
    op[EXECUTION_PHASE_FIELD] = want
    meta = op.setdefault("meta", {})
    stamp = _now_iso()
    meta[f"exec_{want}_at"] = stamp
    meta[f"exec_{want}_by"] = actor or _get_actor()
    if reason:
        meta[f"exec_{want}_reason"] = reason
    return op


_OPERATION_RUN_ROUTE_TO_IDLE: dict[str, tuple[str, ...]] = {
    "idle": ("due", "running", "idle"),
    "due": ("running", "idle"),
    "running": ("idle",),
    "paused": (),
}


def _validate_operation_run_route() -> None:
    assert set(_OPERATION_RUN_ROUTE_TO_IDLE) == set(OPERATION_EXECUTION_CYCLE), (
        "_OPERATION_RUN_ROUTE_TO_IDLE must cover exactly the OPERATION_EXECUTION_CYCLE "
        f"phases; got {sorted(_OPERATION_RUN_ROUTE_TO_IDLE)} vs "
        f"{sorted(OPERATION_EXECUTION_CYCLE)}")
    for start, route in _OPERATION_RUN_ROUTE_TO_IDLE.items():
        prev = start
        for nxt in route:
            assert nxt in OPERATION_EXECUTION_CYCLE.get(prev, frozenset()), (
                f"_OPERATION_RUN_ROUTE_TO_IDLE: {prev!r}→{nxt!r} is not a legal edge of "
                "OPERATION_EXECUTION_CYCLE (route drifted from the cycle graph)")
            prev = nxt


_validate_operation_run_route()


def operation_run_cycle_complete(data: dict, op_id: str, *,
                                 actor: str = "", reason: str = "run recorded") -> dict:
    op = _find_operation(data, op_id)
    for nxt in _OPERATION_RUN_ROUTE_TO_IDLE.get(operation_execution_phase(op), ()):
        operation_set_execution_phase(data, op_id, nxt, actor=actor, reason=reason)
    return op


def operation_pause(data: dict, op_id: str, *, actor: str = "",
                    reason: str = "") -> dict:
    return operation_set_execution_phase(data, op_id, EXECUTION_PHASE_PAUSED,
                                         actor=actor, reason=reason)


def operation_resume(data: dict, op_id: str, *, actor: str = "",
                     reason: str = "") -> dict:
    op = _find_operation(data, op_id)
    cur = operation_execution_phase(op)
    if cur == EXECUTION_PHASE_INITIAL:
        return op
    if cur != EXECUTION_PHASE_PAUSED:
        raise ValueError(
            f"operation {op_id} is not paused (execution phase={cur!r}); "
            f"resume only applies to a paused Operation. A due/running Operation "
            f"returns to idle when its run completes (via run_record_add), not via resume.")
    return operation_set_execution_phase(data, op_id, EXECUTION_PHASE_INITIAL,
                                         actor=actor, reason=reason)


def operation_update(data: dict, op_id: str, *,
                     title: str = "", schedule: str = "",
                     activation_hint: str = "", objective: str = "",
                     acceptance_criteria: str = "", priority: str = "",
                     log_source: str = "") -> dict:
    op = _find_operation(data, op_id)
    if title:
        work_model.set_target_label(op, title, dual_write=True)
    if schedule:
        if schedule not in SCHEDULE_DAYS:
            raise ValueError(f"Invalid schedule: {schedule}. Valid: {', '.join(sorted(SCHEDULE_DAYS))}")
        op["schedule"] = {"frequency": schedule, "days": SCHEDULE_DAYS[schedule]}
    if activation_hint:
        op["activation_hint"] = activation_hint
    if objective:
        op["objective"] = objective
    if acceptance_criteria:
        op["acceptance_criteria"] = acceptance_criteria
    if priority:
        if priority not in _ACCEPTED_PRIORITIES:
            raise ValueError(f"Invalid priority: {priority}. Valid: {', '.join(sorted(VALID_PRIORITIES))}")
        op["priority"] = normalize_priority(priority)
    if log_source:
        op["log_source"] = log_source
    return op


def operation_close(data: dict, op_id: str) -> dict:
    op = _find_operation(data, op_id)
    if op["status"] == "closed":
        raise ValueError(f"Operation {op_id} is already closed")
    validate_lifecycle_transition("operation", op.get("status", ""), "closed")
    op["status"] = "closed"
    op["closed_at"] = _now_iso()
    return op


def operation_task_add(data: dict, op_id: str, description: str, *,
                       priority: str = "", motivation: str = "",
                       acceptance_criteria: str = "") -> tuple[dict, dict]:
    op = _find_operation(data, op_id)
    if priority and priority not in _ACCEPTED_PRIORITIES:
        raise ValueError(f"Invalid priority: {priority}. Valid: {', '.join(sorted(VALID_PRIORITIES))}")
    eid = next_entry_id(data)
    entry = {
        "id": eid,
        "type": "operation_task",
        "description": description,
        "status": "todo",
        "created_at": _now_iso(),
        "done_at": None,
        "meta": {"created_by": _get_actor()},
    }
    if priority:
        entry["meta"]["priority"] = normalize_priority(priority)
    if motivation:
        entry["motivation"] = motivation
    if acceptance_criteria:
        entry["acceptance_criteria"] = acceptance_criteria
    op.setdefault("entries", []).append(entry)
    return op, entry


def operation_task_done(data: dict, entry_id: str, *, reason: str = "",
                        capture_decision: bool = True) -> dict:
    for op in data.get("operations", []):
        for e in op.get("entries", []):
            if e.get("id") == entry_id and e.get("type") == "operation_task":
                e["status"] = "done"
                e["done_at"] = _now_iso()
                if reason:
                    e["done_reason"] = reason
                if capture_decision:
                    _stage_operation_task_done_decision(
                        entry_id, op.get("id", ""), reason=reason)
                return e
    raise ValueError(f"operation_task not found: {entry_id}")


def _stage_operation_task_done_decision(entry_id: str, op_id: str, *,
                                        reason: str = "") -> dict:
    import decision_outbox
    payload = {
        "kind": "task-done",
        "decision": "done",
        "context": f"operation-task={entry_id or '?'} operation={op_id or '?'}",
        "rationale": (reason or None),
        "decided_by": decision_outbox.decided_by_for_actor(_get_actor()),
        "evidence": [],
        "related": {"task_id": entry_id or None},
    }
    return decision_outbox.stage(
        payload, verify=lambda d, _id=entry_id: _operation_task_is_done(d, _id))


def _operation_task_is_done(data: dict, entry_id: str) -> bool:
    if not entry_id:
        return False
    for op in data.get("operations", []) or []:
        for e in (op.get("entries") or []):
            if isinstance(e, dict) and e.get("id") == entry_id:
                return e.get("status") == "done"
    return False


def run_record_add(data: dict, op_id: str, *,
                   batch: str, status: str, description: str,
                   date: str = "") -> tuple[dict, dict]:
    if status not in VALID_RUN_STATUSES:
        raise ValueError(f"Invalid status: {status}. Valid: ok, warning, error")
    op = _find_operation(data, op_id)
    eid = next_entry_id(data)
    entry = {
        "id": eid,
        "type": "run_record",
        "batch": batch,
        "status": status,
        "description": description,
        "date": date or _now_iso(),
        "meta": {"created_by": _get_actor()},
    }
    op.setdefault("entries", []).append(entry)
    if op.get("status") == "open":
        operation_run_cycle_complete(data, op_id, reason="run recorded")
    return op, entry


def incident_open(data: dict, op_id: str, *,
                  title: str, description: str = "",
                  priority: str = "", opened_at: str = "") -> tuple[dict, dict]:
    op = _find_operation(data, op_id)
    eid = next_entry_id(data)
    if priority and priority not in _ACCEPTED_PRIORITIES:
        raise ValueError(f"Invalid priority: {priority}. Valid: {', '.join(sorted(VALID_PRIORITIES))}")
    entry = {
        "id": eid,
        "type": "incident",
        "title": title,
        "status": "open",
        "description": description,
        "opened_at": opened_at or _now_iso(),
        "resolved_at": None,
        "resolution": None,
        "linked_ms_task": None,
        "meta": {"created_by": _get_actor()},
    }
    if priority:
        entry["priority"] = normalize_priority(priority)
    op.setdefault("entries", []).append(entry)
    return op, entry


def incident_close(data: dict, incident_id: str, *, resolution: str) -> tuple[dict, dict]:
    result = find_entry(data, incident_id)
    if not result:
        raise ValueError(f"Incident not found: {incident_id}")
    container, _, entry, _ = result
    if entry.get("type") != "incident":
        raise ValueError(f"{incident_id} is not an incident entry")
    entry["status"] = "resolved"
    entry["resolved_at"] = _now_iso()
    entry["resolution"] = resolution
    meta = entry.setdefault("meta", {})
    meta["resolved_by"] = _get_actor()
    return container, entry


def incident_escalate(data: dict, incident_id: str, target: dict) -> tuple[dict, dict, dict]:
    result = find_entry(data, incident_id)
    if not result:
        raise ValueError(f"Incident not found: {incident_id}")
    op, _, incident, _ = result
    if incident.get("type") != "incident":
        raise ValueError(f"{incident_id} is not an incident entry")
    eid = next_entry_id(data)
    task = {
        "id": eid,
        "type": "task",
        "description": f"[Incident] {incident.get('title', incident_id)}: {incident.get('description', '')}".strip(": "),
        "status": "todo",
        "created_at": _now_iso(),
        "meta": {
            "created_by": _get_actor(),
            "escalated_from": incident_id,
            "escalated_from_op": op.get("id"),
        },
    }
    target.setdefault("entries", []).append(task)
    incident["linked_ms_task"] = eid
    return op, incident, task


def backfill_target_labels(data: dict) -> int:
    n = 0
    for ms in data.get("milestones", []):
        if work_model.ensure_target_label(ms):
            n += 1
    for op in data.get("operations", []):
        if work_model.ensure_target_label(op):
            n += 1
    return n
