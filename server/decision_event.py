from __future__ import annotations

import datetime
import secrets

import _libpath
from decision_vocab import DECIDED_BY


from decision_vocab import KNOWN_DECISION_KINDS

DECISION_KINDS = KNOWN_DECISION_KINDS


NON_DECISION_KINDS: frozenset[str] = frozenset({"dm-send"})

_RELATED_KEYS: tuple[str, ...] = (
    "event_id", "trek_id", "task_id", "target_id", "in_reply_to",
)

_WHO_KEYS: tuple[str, ...] = ("session_id", "user_id", "agent")

_FORBIDDEN_FIELDS: frozenset[str] = frozenset({"outcome"})


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )


def mint_decision_event_id() -> str:
    return f"dec-{secrets.token_hex(8)}"


def _normalize_who(who: dict | None) -> dict:
    src = dict(who or {})
    return {
        "session_id": str(src.get("session_id") or ""),
        "user_id": str(src.get("user_id") or ""),
        "agent": (src.get("agent") if src.get("agent") else None),
    }


def agent_from_claims(user: dict | None) -> str | None:
    if not user:
        return None
    email = (user.get("email") or "").strip()
    return email or None


def _normalize_related(related: dict | None) -> dict:
    src = dict(related or {})
    unknown = sorted(set(src) - set(_RELATED_KEYS))
    if unknown:
        raise ValueError(
            f"unknown related key(s): {unknown} — これらを related から外し、"
            f"allowed キー {sorted(_RELATED_KEYS)} だけで再送してください。"
            f"(related は固定 shape。新しい参照キーの追加は decision_event の "
            f"_RELATED_KEYS を拡張するコード変更が必要で、呼び出し側だけでは足せません)"
        )
    return {key: (src.get(key) if src.get(key) else None) for key in _RELATED_KEYS}


def _normalize_decided_by(decided_by: str | None) -> str | None:
    if decided_by is None or decided_by == "":
        return None
    value = str(decided_by)
    if value not in DECIDED_BY:
        raise ValueError(
            f"unknown decided_by: {value!r} (allowed: {sorted(DECIDED_BY)})"
        )
    return value


def _normalize_link_list(value) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        v = value.strip()
        return [v] if v else []
    out: list[str] = []
    for item in value:
        s = str(item).strip()
        if s:
            out.append(s)
    return out


def build_decision_event(
    *,
    kind: str,
    decision: str,
    context: str = "",
    who: dict | None = None,
    rationale: str | None = None,
    related: dict | None = None,
    decided_by: str | None = None,
    evidence=None,
    options=None,
    created_at: str | None = None,
    decision_id: str | None = None,
) -> dict:
    if not kind or not str(kind).strip():
        raise ValueError("decision-event requires a non-empty 'kind'")
    if not decision or not str(decision).strip():
        raise ValueError("decision-event requires a non-empty 'decision'")

    decided_by = _normalize_decided_by(decided_by)
    evidence = _normalize_link_list(evidence)
    options = _normalize_link_list(options)

    return {
        "decision_id": decision_id or mint_decision_event_id(),
        "kind": str(kind),
        "decision": str(decision),
        "context": str(context or ""),
        "rationale": (str(rationale) if rationale else None),
        "decided_by": decided_by,
        "evidence": evidence,
        "options": options,
        "who": _normalize_who(who),
        "related": _normalize_related(related),
        "created_at": created_at or _now_iso(),
    }


def decision_event_from_dm_send(
    *,
    sender_session_id: str = "",
    sender_user_id: str = "",
    context: str = "",
    rationale: str | None = None,
    event_id: str = "",
    in_reply_to: str | None = None,
    agent: str | None = None,
) -> dict:
    return build_decision_event(
        kind="dm-send",
        decision="sent",
        context=context,
        who={
            "session_id": sender_session_id,
            "user_id": sender_user_id,
            "agent": agent,
        },
        rationale=rationale,
        related={"event_id": event_id, "in_reply_to": in_reply_to},
    )


def decision_event_from_scope_approval(
    *,
    decision: str,
    decider_user_id: str = "",
    decider_session_id: str = "",
    event_id: str = "",
    context: str = "",
    rationale: str | None = None,
    agent: str | None = None,
) -> dict:
    return build_decision_event(
        kind="scope-approval",
        decision=decision,
        context=context,
        who={
            "session_id": decider_session_id,
            "user_id": decider_user_id,
            "agent": agent,
        },
        rationale=rationale,
        decided_by="human-delegated",
        related={"event_id": event_id},
    )


def decision_event_from_task_done(
    *,
    entry_id: str,
    done_reason: str | None = None,
    decided_by: str = "autonomous-AI",
    evidence=None,
    decider_session_id: str = "",
    decider_user_id: str = "",
    agent: str | None = None,
    context: str = "",
) -> dict:
    ev = list(_normalize_link_list(evidence))
    return build_decision_event(
        kind="task-done",
        decision="done",
        context=context,
        who={
            "session_id": decider_session_id,
            "user_id": decider_user_id,
            "agent": agent,
        },
        rationale=done_reason,
        decided_by=decided_by,
        evidence=ev,
        related={"task_id": entry_id},
    )


def decision_event_from_completion_verdict(
    *,
    target_id: str,
    verdict: str = "done",
    done_reason: str | None = None,
    decided_by: str = "AI-proposed-human-chose",
    evidence=None,
    decider_session_id: str = "",
    decider_user_id: str = "",
    agent: str | None = None,
    context: str = "",
) -> dict:
    ev = list(_normalize_link_list(evidence))
    return build_decision_event(
        kind="completion-verdict",
        decision=(verdict or "done"),
        context=context,
        who={
            "session_id": decider_session_id,
            "user_id": decider_user_id,
            "agent": agent,
        },
        rationale=done_reason,
        decided_by=decided_by,
        evidence=ev,
        related={"target_id": target_id},
    )


def maybe_dm_send_record(
    *,
    channel: str,
    payload: dict | None,
    sender_session_id: str = "",
    sender_user_id: str = "",
    context: str = "",
    rationale: str = "",
    event_id: str = "",
    agent: str | None = None,
) -> dict | None:
    if channel != "dm":
        return None
    in_reply_to = (
        payload.get("in_reply_to") if isinstance(payload, dict) else None
    )
    return decision_event_from_dm_send(
        sender_session_id=sender_session_id,
        sender_user_id=sender_user_id,
        context=context,
        rationale=(rationale or None),
        event_id=event_id,
        in_reply_to=in_reply_to,
        agent=(agent or None),
    )


def assert_no_outcome(record: dict) -> None:
    bad = _FORBIDDEN_FIELDS & set(record or {})
    if bad:
        raise ValueError(
            f"decision-event must not carry outcome-like fields: {sorted(bad)} "
            f"(SPEC §設計方針2 — 結果で相談行為を評価しない)"
        )


def _row_session_id(row: dict) -> str:
    return str((row.get("who") or {}).get("session_id") or "")


def _row_target_id(row: dict) -> str:
    related = row.get("related") or {}
    return str(related.get("target_id") or row.get("target_id") or "")


def effective_exclude_kinds(exclude_kinds, kind: str = "") -> frozenset:
    if not exclude_kinds:
        return frozenset()
    return frozenset(exclude_kinds) - ({kind} if kind else frozenset())


def window_decision_events(rows, *, kind: str = "", limit: int = 100,
                           since: str = "", session: str = "",
                           target: str = "", exclude_kinds=None) -> list[dict]:
    out = list(rows or [])
    if kind:
        out = [r for r in out if (r.get("kind") or "") == kind]
    if exclude_kinds:
        _ex = effective_exclude_kinds(exclude_kinds, kind)
        if _ex:
            out = [r for r in out if (r.get("kind") or "") not in _ex]
    if session:
        out = [r for r in out if _row_session_id(r) == session]
    if target:
        out = [r for r in out if _row_target_id(r) == target]
    if since:
        out = [r for r in out if (r.get("created_at") or "") > since]
    out.sort(key=lambda r: (r.get("created_at", ""), r.get("decision_id", "")))
    if limit and limit > 0:
        out = out[-limit:]
    return out

_WINDOW_FILTERS: tuple = (
    ("kind", ("$.kind",), "eq"),
    ("session", ("$.who.session_id",), "eq"),
    ("target", ("$.related.target_id", "$.target_id"), "eq"),
    ("since", ("$.created_at",), "gt"),
    ("exclude_kinds", ("$.kind",), "not_in"),
)

_WINDOW_ORDER: tuple = ("$.created_at",)


def window_filter_spec() -> tuple:
    return _WINDOW_FILTERS


def _row_value(row: dict, paths) -> str:
    for path in paths:
        cur = row
        for part in path.lstrip("$.").split("."):
            if not isinstance(cur, dict):
                cur = None
                break
            cur = cur.get(part)
        if cur:
            return str(cur)
    return ""


def mysql_window_sql(*, kind: str = "", limit: int = 100, since: str = "",
                     session: str = "", target: str = "", exclude_kinds=None):
    values = {"kind": kind, "session": session, "target": target,
              "since": since, "exclude_kinds": exclude_kinds}
    if exclude_kinds:
        values["exclude_kinds"] = sorted(effective_exclude_kinds(exclude_kinds, kind))
    clauses: list = []
    params: list = []
    for name, paths, op in _WINDOW_FILTERS:
        value = values.get(name)
        if not value:
            continue
        expr = _mysql_coalesced_expr(paths)
        if op == "eq":
            clauses.append(f"{expr} = %s")
            params.append(value)
        elif op == "gt":
            clauses.append(f"{expr} > %s")
            params.append(value)
        elif op == "not_in":
            holes = ", ".join(["%s"] * len(value))
            clauses.append(f"{expr} NOT IN ({holes})")
            params.extend(value)
    tail = "".join(f" AND {c}" for c in clauses)
    order = ", ".join(f"{_mysql_coalesced_expr((p,))} DESC" for p in _WINDOW_ORDER)
    tail += f" ORDER BY {order}, sk DESC"
    if limit and limit > 0:
        tail += " LIMIT %s"
        params.append(int(limit))
    return tail, params


def _mysql_coalesced_expr(paths) -> str:
    inner = ", ".join(
        f"NULLIF(JSON_UNQUOTE(JSON_EXTRACT(data, '{p}')), 'null')" for p in paths)
    return f"COALESCE({inner}, '')"

def mysql_window_eval(rows, sql: str, params) -> list:
    out = list(rows or [])
    idx = 0
    for name, paths, op in _WINDOW_FILTERS:
        expr = _mysql_coalesced_expr(paths)
        if op == "not_in":
            marker = f"{expr} NOT IN ("
            if marker not in sql:
                continue
            holes = sql.split(marker, 1)[1].split(")", 1)[0].count("%s")
            excluded = {str(v) for v in params[idx:idx + holes]}
            idx += holes
            out = [r for r in out if _row_value(r, paths) not in excluded]
            continue
        symbol = "=" if op == "eq" else ">"
        if f"{expr} {symbol} %s" not in sql:
            continue
        value = str(params[idx])
        idx += 1
        if op == "eq":
            out = [r for r in out if _row_value(r, paths) == value]
        else:
            out = [r for r in out if _row_value(r, paths) > value]
    order_expr = _mysql_coalesced_expr(_WINDOW_ORDER)
    if f"ORDER BY {order_expr} DESC" in sql:
        out.sort(key=lambda r: (_row_value(r, _WINDOW_ORDER),
                                str(r.get("decision_id") or "")), reverse=True)
    if "LIMIT %s" in sql:
        out = out[:int(params[-1])]
    return out

COMPLETION_DECISION_KINDS: frozenset[str] = frozenset({"completion-verdict"})


def completion_dedup_key(row: dict) -> tuple[str, str, str] | None:
    kind = str((row or {}).get("kind") or "")
    if kind not in COMPLETION_DECISION_KINDS:
        return None
    target_id = _row_target_id(row or {})
    if not target_id.strip():
        return None
    return (target_id, kind, str((row or {}).get("decision") or ""))


def find_duplicate_completion(rows, record: dict) -> dict | None:
    key = completion_dedup_key(record or {})
    if key is None:
        return None
    for row in (rows or []):
        if completion_dedup_key(row) == key:
            return row
    return None
