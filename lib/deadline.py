from __future__ import annotations

import work_model


TRANSITION_UNSET = "unset"
TRANSITION_SCHEDULED = "scheduled"
TRANSITION_DUE = "due"
TRANSITION_OVERDUE = "overdue"
TRANSITION_SETTLED = "settled"


TERMINAL_STATUSES = frozenset({work_model.DONE_STATUS, work_model.CANCELLED_STATUS})


DEADLINE_KEYS = ("deadline", "target_date")


def temporal_status(due_date: str, today: str, *, settled: bool = False) -> str:
    if settled:
        return TRANSITION_SETTLED
    d = (due_date or "").strip()
    if not d:
        return TRANSITION_UNSET
    if d < today:
        return TRANSITION_OVERDUE
    if d == today:
        return TRANSITION_DUE
    return TRANSITION_SCHEDULED


def scan_overdue(items, due_date_of, settled_of, today: str) -> list:
    out = []
    for it in items:
        st = temporal_status(due_date_of(it), today, settled=bool(settled_of(it)))
        if st in (TRANSITION_DUE, TRANSITION_OVERDUE):
            out.append((it, st))
    out.sort(key=lambda pair: (due_date_of(pair[0]) or ""))
    return out


def deadline_of(item: dict) -> str:
    for key in DEADLINE_KEYS:
        value = item.get(key)
        if value:
            return str(value).strip()
    return ""


def is_settled(item: dict) -> bool:
    return (item.get("status") or "") in TERMINAL_STATUSES


def work_item_temporal_status(item: dict, today: str) -> str:
    return temporal_status(deadline_of(item), today, settled=is_settled(item))


def overdue_work_items(items, today: str) -> list:
    return scan_overdue(items, deadline_of, is_settled, today)


REMINDED_FOR_KEY = "deadline_reminded_for"


def pending_reminders(items, today: str) -> list:
    out = []
    for item, st in overdue_work_items(items, today):
        if item.get(REMINDED_FOR_KEY) == deadline_of(item):
            continue
        out.append((item, st))
    return out


def mark_reminded(item: dict) -> None:
    item[REMINDED_FOR_KEY] = deadline_of(item)


REMINDED_AT_KEY = "deadline_reminded_at"


def stamp_marks(pairs, marks, now_iso: str) -> int:
    wanted = {(m.get("target_id", ""), m.get("item_id", "")): m.get("deadline", "")
              for m in (marks or [])}
    if not wanted:
        return 0
    stamped = 0
    for key, item in pairs:
        if not isinstance(item, dict):
            continue
        if wanted.get(key) != deadline_of(item):
            continue
        mark_reminded(item)
        item[REMINDED_AT_KEY] = now_iso
        stamped += 1
    return stamped
