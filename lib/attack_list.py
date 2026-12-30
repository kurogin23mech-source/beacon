from __future__ import annotations

COL_ACCOUNT = "account"
COL_PHASE = "phase"
COL_LAST_CONTACT = "last_contact"
COL_MEMO = "memo"

ACCOUNT_REF_PREFIX = "acc"

DEFAULT_PROSPECT_PHASES = ["未接触", "連絡済", "返信あり", "アポ"]

INITIAL_PROSPECT_PHASE = DEFAULT_PROSPECT_PHASES[0]


def attack_list_columns(phases=None) -> list:
    allowed = list(phases) if phases is not None else list(DEFAULT_PROSPECT_PHASES)
    if not allowed:
        raise ValueError("attack-list には最低 1 つの打診フェーズが必要です (phases)")
    return [
        {"key": COL_ACCOUNT, "label": "対象顧客", "type": "ref",
         "ref": ACCOUNT_REF_PREFIX},
        {"key": COL_PHASE, "label": "打診フェーズ", "type": "enum",
         "values": allowed},
        {"key": COL_LAST_CONTACT, "label": "最終接触日", "type": "date"},
        {"key": COL_MEMO, "label": "メモ", "type": "text"},
    ]


PHASE_IDX_UNTOUCHED = 0
PHASE_IDX_CONTACTED = 1
PHASE_IDX_REPLIED = 2


def phase_values(model_or_columns) -> list:
    cols = (model_or_columns.get("columns", [])
            if isinstance(model_or_columns, dict) else (model_or_columns or []))
    for c in cols:
        if isinstance(c, dict) and c.get("key") == COL_PHASE:
            return list(c.get("values") or [])
    return []


def is_reacted(phase, phase_values_list) -> bool:
    vals = phase_values_list or []
    if len(vals) <= PHASE_IDX_REPLIED:
        return False
    return phase in vals[PHASE_IDX_REPLIED:]


def find_row_by_account(rows, acc_id):
    for row in rows or []:
        if row.get("cells", {}).get(COL_ACCOUNT) == acc_id:
            return row
    return None


def is_attack_list(columns) -> bool:
    by_key = {c.get("key"): c for c in (columns or []) if isinstance(c, dict)}
    acc = by_key.get(COL_ACCOUNT)
    phase = by_key.get(COL_PHASE)
    return bool(
        acc and acc.get("type") == "ref"
        and phase and phase.get("type") == "enum"
    )
