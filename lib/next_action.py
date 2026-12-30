import os
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import core
import work_model

_STATUS_ORDER = {"in_progress": 0, "todo": 1}
_STATUS_ORDER_DEFAULT = 2


def priority_rank(priority: Optional[str]) -> int:
    scale = core._PRIORITY_SCALE_ORDER
    if not priority:
        return len(scale)
    normalized = core.normalize_priority(priority)
    if normalized in scale:
        return scale.index(normalized)
    return len(scale)


def entry_priority(entry: Dict[str, Any]) -> str:
    top = entry.get("priority")
    if top:
        return top
    meta = entry.get("meta")
    if isinstance(meta, dict) and meta.get("priority"):
        return meta["priority"]
    return ""


def iter_open_tasks(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    for entry in entries or []:
        if entry.get("type") == "task" and work_model.is_open(entry):
            found.append(entry)
        found.extend(iter_open_tasks(entry.get("entries") or []))
    return found


def sort_key(entry: Dict[str, Any]) -> Tuple[int, int, str]:
    return (
        priority_rank(entry_priority(entry)),
        _STATUS_ORDER.get(entry.get("status", "todo"), _STATUS_ORDER_DEFAULT),
        entry.get("created_at") or "",
    )


def rank_open_tasks(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(iter_open_tasks(entries), key=sort_key)


def select_next_task(entries: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    ranked = rank_open_tasks(entries)
    return ranked[0] if ranked else None


def explain_choice(entry: Dict[str, Any]) -> str:
    priority = entry_priority(entry)
    status = entry.get("status", "todo")
    if priority and priority != core.UNTRIAGED_PRIORITY:
        reason = "priority={0}".format(priority)
    elif priority == core.UNTRIAGED_PRIORITY:
        reason = "priority 未 triage (= 判断待ち、全 severity より後)"
    else:
        reason = "priority 未設定 (= 全 severity より後)"
    if status == "in_progress":
        reason += " / 着手済み"
    return reason
