from __future__ import annotations

from typing import Optional

import work_base


TODO_STATUS = "todo"
DONE_STATUS = "done"
CANCELLED_STATUS = work_base.CANCELLED_STATUS


TARGET_ADVANCEMENT_FRAME = (
    "target (= 進める対象: milestone / opportunity / operation / trek 等) は、"
    "座って眺める箱ではなく前へ進めるものです。仕事を進めるとは、いま進行中の "
    "target のフェーズ / 状態を次の段階へ前進させること。滞留は『放置してよい』"
    "ではなく『まだ前進していない』状態を意味します。どの操作も最後に「この "
    "target を次に前進させる一手」を意識してください。"
)


def target_advancement_frame(data: dict) -> str:
    return (data.get("target_advancement_frame") or "").strip() or \
        TARGET_ADVANCEMENT_FRAME


LABEL = "label"

_LEGACY_LABEL_KEYS = ("title", "name")


def target_label(target: dict) -> str:
    if not isinstance(target, dict):
        return ""
    v = target.get(LABEL)
    if v:
        return v
    for k in _LEGACY_LABEL_KEYS:
        v = target.get(k)
        if v:
            return v
    return ""


TARGET_LINK = "target"

_TARGET_PREFIX_KIND = {
    "ms": "milestone",
    "op": "operation",
    "opp": "opportunity",
    "acc": "account",
    "acq": "acquisition",
    "tk": "trek",
}

_LEGACY_LINK_KEYS = ("milestone", "operation", "trek_id")

_KIND_LEGACY_LINK_KEY = {
    "milestone": "milestone",
    "operation": "operation",
    "trek": "trek_id",
}


def target_kind(target_id: str) -> str:
    if not target_id or not isinstance(target_id, str):
        return ""
    prefix = target_id.split("-", 1)[0]
    return _TARGET_PREFIX_KIND.get(prefix, "")


def known_target_prefixes() -> tuple:
    return tuple(sorted(p + "-" for p in _TARGET_PREFIX_KIND))


def target_id_prefix(kind: str) -> str:
    want = (kind or "").strip()
    for prefix, k in _TARGET_PREFIX_KIND.items():
        if k == want:
            return prefix + "-"
    return ""


def doc_target(meta: dict) -> str:
    if not isinstance(meta, dict):
        return ""
    v = meta.get(TARGET_LINK)
    if isinstance(v, str) and v.strip():
        return v.strip()
    for k in _LEGACY_LINK_KEYS:
        v = meta.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def legacy_link_key_for(target_id: str) -> str:
    return _KIND_LEGACY_LINK_KEY.get(target_kind(target_id), "")


def present_legacy_label_key(target: dict) -> str:
    if not isinstance(target, dict):
        return ""
    for k in _LEGACY_LABEL_KEYS:
        if target.get(k):
            return k
    return ""


def set_target_label(target: dict, label: str, *, dual_write: bool = True,
                     legacy_key: str = "") -> dict:
    target[LABEL] = label
    if dual_write:
        lk = legacy_key or present_legacy_label_key(target) or "title"
        target[lk] = label
    return target


def ensure_target_label(target: dict) -> bool:
    if not isinstance(target, dict):
        return False
    if target.get(LABEL):
        return False
    legacy = target_label(target)
    if not legacy:
        return False
    target[LABEL] = legacy
    return True


BACKFILL_MARKER = "target_labels_backfill"


def stamp_target_labels_backfill(data: dict, *, dev_count: int,
                                 sales_count: int, version: str = "",
                                 at: str = "") -> dict:
    data[BACKFILL_MARKER] = {
        "at": at or work_base.now_iso(),
        "version": version,
        "dev_count": dev_count,
        "sales_count": sales_count,
    }
    return data


def target_labels_backfilled(data: dict) -> bool:
    if not isinstance(data, dict):
        return False
    marker = data.get(BACKFILL_MARKER)
    return isinstance(marker, dict) and bool(marker.get("at"))


DONE_AT = "done_at"


def work_item_status(item: dict) -> str:
    if not isinstance(item, dict):
        return ""
    return item.get("status", "")


def is_done(item: dict) -> bool:
    return work_item_status(item) == DONE_STATUS


def is_cancelled(item: dict) -> bool:
    return work_item_status(item) == CANCELLED_STATUS


def is_open(item: dict) -> bool:
    return work_item_status(item) not in (DONE_STATUS, CANCELLED_STATUS)


BALL_SELF = "self"
BALL_COUNTERPART = "counterpart"
BALL_NONE = ""
VALID_BALL = (BALL_SELF, BALL_COUNTERPART, BALL_NONE)

BALL_FIELD = "who_has_the_ball"


def normalize_ball(value: str) -> str:
    return value if value in VALID_BALL else BALL_NONE


def mark_done(item: dict, *, at: str = "", actor: str = "",
              reason: str = "", outcome: str = "",
              acknowledge: bool = False, exempt: str = "",
              ac_verdicts: list = None, ac_waive: str = "",
              ac_flag_names: tuple = (),
              verb: str = "done") -> dict:
    import terminal_gate
    reason = terminal_gate.require_audit(
        verb, reason=reason, acknowledge=acknowledge, exempt=exempt)
    _ac_flags = {}
    if ac_flag_names:
        _ac_flags = {"verdict_flag": ac_flag_names[0],
                     "waive_flag": ac_flag_names[1]}
    adjudication = terminal_gate.require_ac_adjudication(
        verb, item.get("acceptance_criteria") or "",
        verdicts=ac_verdicts, waive=ac_waive, **_ac_flags)
    item["status"] = DONE_STATUS
    item[DONE_AT] = at or work_base.now_iso()
    meta = item.setdefault("meta", {})
    meta["done_by"] = actor or work_base.current_actor()
    meta["done_reason"] = reason
    meta["ac_adjudication"] = adjudication
    if outcome:
        meta["done_outcome"] = outcome
    return item


LINKED_ID = "linked_id"


def evidence_linked_id(evidence: dict) -> str:
    if not isinstance(evidence, dict):
        return ""
    return evidence.get(LINKED_ID, "")


def link_evidence(evidence: dict, work_item_id: str) -> dict:
    if work_item_id:
        evidence[LINKED_ID] = work_item_id
    return evidence


def close_work_item_with_evidence(work_item: dict, evidence: dict, *,
                                  at: str = "", actor: str = "",
                                  reason: str = "",
                                  acknowledge: bool = False,
                                  outcome: str = "") -> tuple:
    link_evidence(evidence, work_item.get("id", ""))
    mark_done(work_item, at=at, actor=actor, reason=reason,
              acknowledge=acknowledge, outcome=outcome)
    return work_item, evidence


def new_target(target_id: str, label: str, *, status: str = TODO_STATUS,
               created_at: str = "", created_by: str = "",
               assignee: str = "", **extra) -> dict:
    target = {
        "id": target_id,
        LABEL: label,
        "status": status,
        "created_at": created_at or work_base.now_iso(),
        "created_by": created_by or work_base.current_actor(),
        "assignee": assignee,
    }
    target.update(extra)
    return target


def new_work_item(item_id: str, description: str, *, status: str = TODO_STATUS,
                  created_at: str = "", **extra) -> dict:
    item = {
        "id": item_id,
        "description": description,
        "status": status,
        "created_at": created_at or work_base.now_iso(),
    }
    item.update(extra)
    return item


def new_evidence(evidence_id: str, *, linked_id: str = "",
                 created_at: str = "", **extra) -> dict:
    evidence = {
        "id": evidence_id,
        LINKED_ID: linked_id,
        "created_at": created_at or work_base.now_iso(),
    }
    evidence.update(extra)
    return evidence


def find_by_id(records, rec_id: str) -> Optional[dict]:
    for r in records or []:
        if isinstance(r, dict) and r.get("id") == rec_id:
            return r
    return None


def collect_ids(records) -> list:
    out = []
    for r in records or []:
        if isinstance(r, dict) and r.get("id"):
            out.append(r["id"])
    return out
