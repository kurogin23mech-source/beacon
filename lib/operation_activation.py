from __future__ import annotations

from typing import Iterable


PENDING_OP_HEADER = "Pending Operation 活性化議論:"
"""Section header the Skill renders above the per-Operation bullets."""

PENDING_OP_DETAIL_HINT = (
    "  ※ 詳細は `beacon operation show <op-id>` で展開できます。"
    "活性化したい場合は `beacon operation set-status <op-id> open`、"
    "準備項目を進める場合は `/beacon-operation-setup` を使ってください。"
)
"""Trailing hint line appended unless ``detail_hint=False``."""

VERDICT_ACTIVATE_NOW = "activate-now"
VERDICT_NEEDS_AI_JUDGEMENT = "needs-ai-judgement"
VERDICT_PREP_FIRST = "prep-first"
VERDICT_UNPARSEABLE = "unparseable"
VALID_VERDICTS = (
    VERDICT_ACTIVATE_NOW,
    VERDICT_NEEDS_AI_JUDGEMENT,
    VERDICT_PREP_FIRST,
    VERDICT_UNPARSEABLE,
)


def _operation_tasks(op: dict) -> list[dict]:
    entries = (op or {}).get("entries") or []
    return [e for e in entries if isinstance(e, dict) and e.get("type") == "operation_task"]


def _count_open_operation_tasks(op: dict) -> tuple[int, int]:
    tasks = _operation_tasks(op)
    total = len(tasks)
    open_count = sum(1 for t in tasks if t.get("status") != "done")
    return open_count, total


def classify_pending_operation(op: dict) -> dict:
    op_id = (op or {}).get("id") or "(unknown-op)"
    title = (op or {}).get("title") or ""
    status = (op or {}).get("status") or ""
    hint = ((op or {}).get("activation_hint") or "").strip()
    open_tasks, total_tasks = _count_open_operation_tasks(op)

    if open_tasks > 0:
        verdict = VERDICT_PREP_FIRST
        reason = f"OperationTasks {open_tasks}/{total_tasks} 件未完了 — 先に消化する"
    elif not hint:
        verdict = VERDICT_UNPARSEABLE
        reason = "activation_hint 未設定 — /beacon-operation-setup でヒントを書き起こしてください"
    else:
        verdict = VERDICT_NEEDS_AI_JUDGEMENT
        reason = "structural 前提は満たされている (= hint あり / tasks 完了) — AI が hint 条件を文脈評価する"

    return {
        "op_id": op_id,
        "title": title,
        "status": status,
        "verdict": verdict,
        "reason": reason,
        "activation_hint": hint,
        "open_tasks": open_tasks,
        "total_tasks": total_tasks,
    }


def _is_pending_op(op: dict) -> bool:
    return (op or {}).get("status") in ("todo", "in_progress")


def filter_pending_only(ops: Iterable[dict]) -> list[dict]:
    return [op for op in (ops or []) if _is_pending_op(op)]


def _format_one_bullet(classification: dict) -> str:
    op_id = classification.get("op_id") or "(unknown-op)"
    title = classification.get("title") or ""
    status = classification.get("status") or ""
    verdict = classification.get("verdict") or ""
    reason = classification.get("reason") or ""
    return f"  - [{op_id}] \"{title}\" [{status}] verdict={verdict}: {reason}"


def format_pending_activation_section(ops: Iterable[dict] | None,
                                      *, detail_hint: bool = True) -> str:
    pending = filter_pending_only(ops or [])
    if not pending:
        return ""
    n = len(pending)
    lines = [f"{PENDING_OP_HEADER} {n} 件"]
    for op in pending:
        lines.append(_format_one_bullet(classify_pending_operation(op)))
    if detail_hint:
        lines.append(PENDING_OP_DETAIL_HINT)
    return "\n".join(lines)
