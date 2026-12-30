from __future__ import annotations

import json
from typing import Callable, Optional


REPORT = "report"
REQUEST = "request"


REPORT_SCHEMA = {
    "kind":       {"required": True,  "type": "string",
                   "desc": "報告の種別。サーバ authoring rule の選択キー (例 commit / task_done / meeting_ended)"},
    "actor":      {"required": True,  "type": "string",
                   "desc": "その事実を起こした/決めた主体 (session actor)。記録の author ではない"},
    "payload":    {"required": True,  "type": "object",
                   "desc": "種別固有の生事実。authoring rule が消費する (commit なら hash/message/resolves)"},
    "subject":    {"required": False, "type": "string",
                   "desc": "報告が関わる target ref (ms-id / task-id / opportunity-id 等)。空なら rule が解決 (beacon log の auto-pick と同義)"},
    "evidence":   {"required": False, "type": "array",
                   "desc": "裏取りの参照 (commit hash / URL 等)。append-only 監査の証跡"},
    "occurred_at":{"required": False, "type": "string",
                   "desc": "事実が起きた時刻 (ISO8601)。空なら author 時刻で補完"},
    "origin_verb":{"required": False, "type": "string",
                   "desc": "この報告を emit した CLI verb (監査/routing 用、例 task_done)"},
    "session_id": {"required": False, "type": "string",
                   "desc": "報告元セッション id (provenance)"},
    "source":     {"required": False, "type": "string",
                   "desc": "報告経路のラベル (human / auto-op 等、beacon log の meta.source と同義)"},
    "idempotency_key": {"required": False, "type": "string",
                   "desc": "重複 author を弾く鍵。空なら kind+subject+payload から導出"},
}

REQUEST_SCHEMA = {
    "action":     {"required": True,  "type": "string",
                   "desc": "認可を求めるアクション名 (例 pr_merge / operation_approve)"},
    "actor":      {"required": True,  "type": "string",
                   "desc": "認可を求める主体 (session actor)"},
    "subject":    {"required": False, "type": "string",
                   "desc": "アクションの対象 target ref"},
    "payload":    {"required": False, "type": "object",
                   "desc": "アクション固有の文脈"},
    "origin_verb":{"required": False, "type": "string", "desc": "emit した CLI verb"},
    "session_id": {"required": False, "type": "string", "desc": "要求元セッション id"},
    "requested_at":{"required": False, "type": "string", "desc": "要求時刻 (ISO8601)"},
}


def describe_report_schema() -> dict:
    return {k: dict(v) for k, v in REPORT_SCHEMA.items()}


def describe_request_schema() -> dict:
    return {k: dict(v) for k, v in REQUEST_SCHEMA.items()}


def make_report(*, kind: str, actor: str, payload: Optional[dict] = None,
                subject: str = "", evidence: Optional[list] = None,
                occurred_at: str = "", origin_verb: str = "",
                session_id: str = "", source: str = "",
                idempotency_key: str = "") -> dict:
    if not (kind or "").strip():
        raise ValueError("report.kind must be a non-empty string")
    if not (actor or "").strip():
        raise ValueError("report.actor must be a non-empty string")
    return {
        "mode": REPORT,
        "kind": kind.strip(),
        "actor": actor.strip(),
        "payload": dict(payload or {}),
        "subject": subject or "",
        "evidence": list(evidence or []),
        "occurred_at": occurred_at or "",
        "origin_verb": origin_verb or "",
        "session_id": session_id or "",
        "source": source or "",
        "idempotency_key": idempotency_key or "",
    }


def make_request(*, action: str, actor: str, subject: str = "",
                 payload: Optional[dict] = None, origin_verb: str = "",
                 session_id: str = "", requested_at: str = "") -> dict:
    if not (action or "").strip():
        raise ValueError("request.action must be a non-empty string")
    if not (actor or "").strip():
        raise ValueError("request.actor must be a non-empty string")
    return {
        "mode": REQUEST,
        "action": action.strip(),
        "actor": actor.strip(),
        "subject": subject or "",
        "payload": dict(payload or {}),
        "origin_verb": origin_verb or "",
        "session_id": session_id or "",
        "requested_at": requested_at or "",
    }


def _validate_against(obj: dict, schema: dict, label: str) -> list:
    problems: list = []
    if not isinstance(obj, dict):
        return [f"{label} は dict である必要があります"]
    for key, spec in schema.items():
        typ = spec.get("type")
        required = spec.get("required")
        present = key in obj and obj[key] is not None
        if not present:
            if required:
                problems.append(f"{label}.{key} は必須です ({spec.get('desc', '')})")
            continue
        if not _type_ok(obj[key], typ):
            problems.append(
                f"{label}.{key} は type={typ} である必要があります")
            continue
        if required and typ == "string" and not obj[key].strip():
            problems.append(f"{label}.{key} は必須です ({spec.get('desc', '')})")
    return problems


def _type_ok(val, typ: str) -> bool:
    if typ == "string":
        return isinstance(val, str)
    if typ == "object":
        return isinstance(val, dict)
    if typ == "array":
        return isinstance(val, list)
    return True


def validate_report(report: dict) -> list:
    return _validate_against(report, REPORT_SCHEMA, "report")


def validate_request(request: dict) -> list:
    return _validate_against(request, REQUEST_SCHEMA, "request")


def report_key(report: dict) -> str:
    if report.get("idempotency_key"):
        return str(report["idempotency_key"])
    kind = report.get("kind", "")
    subject = report.get("subject", "")
    payload = report.get("payload") or {}
    sig = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return f"{kind}|{subject}|{sig}"


AuthoringRule = Callable[[dict, dict], dict]


def new_authoring_registry() -> dict:
    return {}


def register_authoring_rule(rules: dict, kind: str, fn: AuthoringRule, *,
                            replace: bool = False) -> None:
    if not isinstance(rules, dict):
        raise ValueError("rules must be a registry dict (see new_authoring_registry)")
    if not (kind or "").strip():
        raise ValueError("authoring rule kind must be non-empty")
    if not callable(fn):
        raise ValueError("authoring rule must be callable")
    k = kind.strip()
    if k in rules and not replace:
        raise ValueError(
            f"authoring rule for kind '{k}' is already registered "
            f"(pass replace=True to intentionally swap it)")
    rules[k] = fn


def authoring_rule_for(rules: dict, kind: str) -> Optional[AuthoringRule]:
    return rules.get((kind or "").strip())


def apply_report(project_data: dict, report: dict, *, rules: dict,
                 seen: dict, authorizing_scope: Optional[set] = None,
                 target_project_id: str = "") -> dict:
    if not isinstance(seen, dict):
        raise ValueError(
            "seen must be a dict (key→key dedup ledger); a set fails only after "
            "the mutation is applied. Build one with an empty {}.")
    problems = validate_report(report)
    if problems:
        return {"status": "invalid", "problems": problems}
    if authorizing_scope is not None and target_project_id:
        if target_project_id not in authorizing_scope:
            return {"status": "out_of_scope",
                    "target_project_id": target_project_id,
                    "authorizing_scope": sorted(authorizing_scope)}
    key = report_key(report)
    if key in seen:
        return {"status": "duplicate", "report_key": key}
    rule = authoring_rule_for(rules, report.get("kind", ""))
    if rule is None:
        return {"status": "no_rule", "kind": report.get("kind", ""), "report_key": key}
    result = rule(project_data, report)
    seen[key] = key
    return {"status": "authored", "report_key": key, "result": result}
