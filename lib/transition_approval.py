_COMPLETION_STATES = {
    "milestone": frozenset({"done", "closed", "observing"}),
    "operation": frozenset({"closed"}),
}

_OBSERVING_NON_ATTAINMENT_FROM = frozenset({"todo", "done", "closed", "cancelled"})

_OPPORTUNITY_TERMINAL = frozenset({"terminal", "closed_won", "closed_lost", "lost", "won"})

_SPINE_ENFORCED_KINDS = frozenset({"milestone", "operation"})


def is_attainment_transition(target_kind, old_state, new_state, *, funnel=None):
    if new_state in _COMPLETION_STATES.get(target_kind, ()):
        if target_kind == "milestone" and new_state == "observing":
            return old_state not in _OBSERVING_NON_ATTAINMENT_FROM
        return True
    if target_kind == "opportunity":
        if new_state in _OPPORTUNITY_TERMINAL:
            return True
        if funnel and old_state in funnel and new_state in funnel:
            return funnel.index(new_state) > funnel.index(old_state)
    return False


def requires_spine_approval(target_kind, old_state, new_state, *, funnel=None):
    if target_kind not in _SPINE_ENFORCED_KINDS:
        return False
    return is_attainment_transition(target_kind, old_state, new_state, funnel=funnel)


def build_transition_approval(*, entry_id, target_id, target_kind, old_state,
                              new_state, intent, evidence=None, actor="",
                              created_at):
    return {
        "id": entry_id,
        "type": "target-transition-approval",
        "description": "%s: %s -> %s approval" % (target_id, old_state, new_state),
        "created_at": created_at,
        "done_at": None,
        "status": "pending",
        "meta": {
            "target_id": target_id,
            "target_kind": target_kind,
            "old_state": old_state,
            "new_state": new_state,
            "intent": intent,
            "evidence": list(evidence or []),
            "review_evidence": [],
            "approval_status": "pending",
            "approval_rationale": None,
            "approval_history": [],
            "actor": actor,
        },
    }


REVIEW_EVIDENCE_VERDICTS = ("attained", "partial", "not-attained")


def append_review_evidence(entry, *, verdict, summary, source, actor, at):
    if verdict not in REVIEW_EVIDENCE_VERDICTS:
        raise ValueError(
            "invalid review-evidence verdict %r (expected one of %s)"
            % (verdict, ", ".join(REVIEW_EVIDENCE_VERDICTS)))
    rec = {
        "verdict": verdict,
        "summary": summary,
        "source": source,
        "actor": actor,
        "at": at,
    }
    entry.setdefault("meta", {}).setdefault("review_evidence", []).append(rec)
    return entry


def has_review_evidence(entry):
    return bool((entry.get("meta") or {}).get("review_evidence"))


BACKLOG_GATED_PRIORITIES = ("highest", "high", "untriaged")

BACKLOG_UNGATED_PRIORITIES = ("medium", "low", "lowest")

BACKLOG_GATED_LABEL = " / ".join(BACKLOG_GATED_PRIORITIES) + " / 優先度未設定"

DISPOSITION_VERDICTS = ("done", "superseded", "blocks-attainment")


_STARTED_STATUSES = frozenset({
    "in_progress", "in_review", "waiting", "working", "leader_review",
    "user_review", "active", "blocked",
})
_DONE_STATUSES = frozenset({"done", "closed"})
_CANCELLED_STATUSES = frozenset({"cancelled", "canceled"})
_UNSTARTED_STATUSES = frozenset({"", "todo"})


def normalize_task_status(status):
    s = (status or "").strip().lower()
    if s in _UNSTARTED_STATUSES:
        return "unstarted"
    if s in _DONE_STATUSES:
        return "done"
    if s in _CANCELLED_STATUSES:
        return "cancelled"
    if s in _STARTED_STATUSES:
        return "in_progress"
    return "unstarted"


def is_backlog_gated(task):
    if (task.get("type") or "task") != "task":
        return False
    if normalize_task_status(task.get("status")) != "unstarted":
        return False
    priority = ((task.get("meta") or {}).get("priority") or "").strip().lower()
    if not priority:
        return True
    return priority in BACKLOG_GATED_PRIORITIES


def append_disposition(entry, *, task_id, verdict, reason, source, actor, at):
    if verdict not in DISPOSITION_VERDICTS:
        raise ValueError(
            "invalid disposition verdict %r (expected one of %s)"
            % (verdict, ", ".join(DISPOSITION_VERDICTS)))
    if verdict == "superseded" and not (reason or "").strip():
        raise ValueError(
            "disposition 'superseded' requires a --reason (why the task can be "
            "dropped without blocking attainment)")
    if not (task_id or "").strip():
        raise ValueError("disposition requires a task_id")
    rec = {
        "task_id": task_id,
        "verdict": verdict,
        "reason": reason or "",
        "source": source or "",
        "actor": actor,
        "at": at,
    }
    entry.setdefault("meta", {}).setdefault("dispositions", []).append(rec)
    return entry


def disposition_map(entry):
    out = {}
    for rec in (entry.get("meta") or {}).get("dispositions", []) or []:
        tid = rec.get("task_id")
        if tid:
            out[tid] = rec
    return out


def undisposed_backlog(entry, backlog):
    disposed = set(disposition_map(entry).keys())
    out = []
    for task in backlog:
        tid = task.get("id")
        if tid in disposed:
            continue
        if normalize_task_status(task.get("status")) in ("done", "cancelled"):
            continue
        out.append(task)
    return out


def blocks_attainment_backlog(entry, backlog):
    disposed = disposition_map(entry)
    out = []
    for task in backlog:
        rec = disposed.get(task.get("id"))
        if rec and rec.get("verdict") == "blocks-attainment":
            out.append(task)
    return out


def stale_done_dispositions(entry, backlog):
    disposed = disposition_map(entry)
    out = []
    for task in backlog:
        rec = disposed.get(task.get("id"))
        if not rec or rec.get("verdict") != "done":
            continue
        if normalize_task_status(task.get("status")) == "unstarted":
            out.append(task)
    return out


def format_blocks_attainment(blocking, *, target_id):
    if not blocking:
        return ""
    lines = [
        f"⛔ blocks-attainment のタスクが残っています ({target_id}) — "
        f"attained にはできません:",
    ]
    for task in blocking:
        pri = ((task.get("meta") or {}).get("priority") or "").strip() or "?"
        desc = (task.get("description") or "").strip()
        if len(desc) > 60:
            desc = desc[:57] + "..."
        lines.append(f"  - {task.get('id')} [{pri}] {desc}")
    lines.append(
        "  各タスクを完了 (beacon task done <id>) して disposition を done に更新するか、"
        "superseded[理由必須] に切り替えてください。")
    return "\n".join(lines)


def format_stale_done_warning(stale, *, target_id):
    if not stale:
        return ""
    lines = [
        f"⚠ disposition=done だが live status が未着手のタスク ({target_id}) — "
        f"台帳と実状態が乖離しています:",
    ]
    for task in stale:
        lines.append(f"  - beacon task done {task.get('id')}")
    return "\n".join(lines)


def authored_timestamp_tiebreaker(task_created_at, spec_updated_at):
    from datetime import datetime

    def _parse(ts):
        if not ts or not isinstance(ts, str):
            return None
        s = ts.strip().replace("Z", "+00:00")
        for candidate in (s, s[:19]):
            try:
                return datetime.fromisoformat(candidate).replace(tzinfo=None)
            except ValueError:
                continue
        return None

    t = _parse(task_created_at)
    s = _parse(spec_updated_at)
    if t is None or s is None:
        return None
    spec_newer = s > t
    return {
        "spec_newer": spec_newer,
        "lean": "superseded" if spec_newer else "task-valid",
        "task_created_at": task_created_at,
        "spec_updated_at": spec_updated_at,
    }


def format_backlog_gap(undisposed, *, target_id, spec_updated_at=None):
    if not undisposed:
        return ""
    verdicts = "|".join(DISPOSITION_VERDICTS)
    lines = [
        f"⚠ 未着手の重要タスク ({target_id}) — attainment 承認前に明示 disposition が必要:",
    ]
    showed_tiebreaker = False
    for task in undisposed:
        pri = ((task.get("meta") or {}).get("priority") or "").strip() or "?"
        desc = (task.get("description") or "").strip()
        if len(desc) > 60:
            desc = desc[:57] + "..."
        lines.append(f"  - {task.get('id')} [{pri}] {desc}")
        if spec_updated_at:
            tb = authored_timestamp_tiebreaker(task.get("created_at"), spec_updated_at)
            if tb:
                showed_tiebreaker = True
                tdate = (task.get("created_at") or "")[:10]
                sdate = (spec_updated_at or "")[:10]
                if tb["spec_newer"]:
                    lines.append(
                        f"      ↳ 矛盾時の tie-breaker: SPEC({sdate}) が task({tdate}) より"
                        f"新しい → last-written-intent は SPEC 側 = superseded 候補")
                else:
                    lines.append(
                        f"      ↳ 矛盾時の tie-breaker: task({tdate}) が SPEC({sdate}) より"
                        f"新しい → タスク側の意図が有効 = done/blocks-attainment で disposition")
    lines.append(
        f"  各タスクに: beacon target attach-disposition <entry-id> "
        f"--task <task-id> --disposition <{verdicts}> [--reason <text> (superseded 時必須)]")
    lines.append(
        "  (superseded は理由必須。disposition は独立 judge / 人間承認を経て確定 — "
        "実装者の自己申告では attained にできません。)")
    if showed_tiebreaker:
        lines.append(
            "  ※ tie-breaker は『矛盾が検出された時』の後勝ち裁定のみ (矛盾の検出と最終判断は "
            "judge/人間)。doc 単位 updated_at は粗く、無関係 section の変更でも SPEC が新しく"
            "見えうるため、blind auto-supersede せず必ず確認すること。")
    return "\n".join(lines)


def assess_completion_criteria(*, has_spec, objective="", acceptance="", intent=""):
    reasons = []
    if not has_spec and not (objective or "").strip() and not (acceptance or "").strip():
        reasons.append("no_written_criteria")
    if not (intent or "").strip():
        reasons.append("no_intent")
    return reasons


_CRITERIA_GAP_TEXT = {
    "no_written_criteria": (
        "完了条件 (SPEC / 目的 / 受入条件) が原典に一つも記載されていません。"
        "何を満たせば done かが書かれていないので、承認前に基準を確認してください"
    ),
    "no_intent": (
        "達成理由 (intent) が渡されていません。「なぜ done と考えるか」を明示すると "
        "レビュアーが判断しやすくなります"
    ),
}


def format_criteria_gap(reasons, *, target_id):
    if not reasons:
        return ""
    lines = [f"⚠ 完了条件の gap ({target_id}) — hard-block はしません、依頼は作成済:"]
    for r in reasons:
        text = _CRITERIA_GAP_TEXT.get(r)
        if text:
            lines.append(f"  - {text}")
    return "\n".join(lines)


def append_verdict(entry, *, status, rationale="", actor="", at, gate=None):
    if status not in ("approved", "rejected"):
        raise ValueError("invalid verdict status: %r" % (status,))
    m = entry["meta"]
    m["approval_status"] = status
    m["approval_rationale"] = rationale
    hist = {
        "status": status,
        "rationale": rationale,
        "actor": actor,
        "at": at,
    }
    if gate:
        hist["gate"] = gate
        m["approval_gate"] = gate
    m["approval_history"].append(hist)
    entry["status"] = "approved" if status == "approved" else "cancelled"
    entry["done_at"] = at
    return m["new_state"] if status == "approved" else None
