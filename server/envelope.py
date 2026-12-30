from __future__ import annotations

import base64
import dataclasses
import datetime
import hashlib
import hmac
import json
import os
import secrets
from typing import Any, Optional

TIER_T1 = "T1"
TIER_T2 = "T2"
TIER_T3 = "T3"
TIER_T5 = "T5"

VALID_TIERS = {TIER_T1, TIER_T2, TIER_T3, TIER_T5}

TIER_ACTION_PERMISSION = {
    TIER_T1: "auto",
    TIER_T2: "scope-auto",
    TIER_T3: "propose-only",
    TIER_T5: "forbidden",
}

TIER_INFO_DISCLOSURE = {
    TIER_T1: "free",
    TIER_T2: "scope-bound",
    TIER_T3: "inherit",
    TIER_T5: "ping-only",
}

CHAIN_DEPTH_LIMIT_DEFAULT = 5
CHAIN_DEPTH_LIMIT_OPERATION = 50
CHAIN_DEPTH_LIMIT_CROSS_PROJECT = 3

HIGH_RISK_ACTIONS = frozenset({
    "deploy",
    "project.delete",
    "project.archive",
    "milestone.delete",
    "member.bulk_change",
    "member.remove",
})


TASK_ADD_ACTION = "task.add"


def check_task_add_scope_match(envelope: dict, target_ms: str) -> bool:
    if not target_ms:
        return False
    tier = envelope.get("tier")
    if tier == TIER_T1:
        return True
    if tier == TIER_T2:
        scope = envelope.get("scope", "") or ""
        if scope == f"ms:{target_ms}":
            return True
        return _scope_contains_ms_token(scope, target_ms)
    return False


def _scope_contains_ms_token(scope: str, target_ms: str) -> bool:
    token = f"ms:{target_ms}"
    if token not in scope:
        return False
    idx = scope.find(token)
    end = idx + len(token)
    left_ok = idx == 0 or scope[idx - 1] in " \t|,;"
    right_ok = end == len(scope) or scope[end] in " \t|,;"
    return left_ok and right_ok


T5_PING_KEYS = frozenset({"ping", "ack", "status", "kind", "ts"})
T5_PING_VALUE_MAX_LEN = 32

NONCE_TTL_SECONDS = 3600

LEGACY_NO_ENVELOPE_TIER = TIER_T5


SENSITIVITY_HIGH = "high"
SENSITIVITY_LOW = "low"
VALID_SENSITIVITIES = {SENSITIVITY_HIGH, SENSITIVITY_LOW}

DEFAULT_SENSITIVITY = SENSITIVITY_HIGH

T5_RESPONSE_MODE_SCHEMA_ONLY = "schema-only"
T5_RESPONSE_MODE_FREE = "free"
VALID_T5_RESPONSE_MODES = {T5_RESPONSE_MODE_SCHEMA_ONLY, T5_RESPONSE_MODE_FREE}

T5_RESPONSE_SCHEMA_HIGH_KEYS = frozenset({"busy", "available", "ack", "task_id"})


def default_disclosure_contract() -> dict:
    return {
        "sensitivity": DEFAULT_SENSITIVITY,
        "t5_response_mode": T5_RESPONSE_MODE_SCHEMA_ONLY,
        "t5_free_text": False,
    }


def normalize_disclosure_contract(raw: Optional[dict]) -> dict:
    contract = default_disclosure_contract()
    if not isinstance(raw, dict):
        return contract
    sensitivity = raw.get("sensitivity")
    if sensitivity in VALID_SENSITIVITIES:
        contract["sensitivity"] = sensitivity
    mode = raw.get("t5_response_mode")
    if mode in VALID_T5_RESPONSE_MODES:
        contract["t5_response_mode"] = mode
    elif sensitivity == SENSITIVITY_LOW and "t5_response_mode" not in raw:
        contract["t5_response_mode"] = T5_RESPONSE_MODE_FREE
    if "t5_free_text" in raw:
        contract["t5_free_text"] = bool(raw.get("t5_free_text"))
    elif contract["sensitivity"] == SENSITIVITY_LOW:
        contract["t5_free_text"] = True
    return contract


def disclosure_contract_from_policy(policy: Optional[dict]) -> dict:
    return normalize_disclosure_contract(policy)


@dataclasses.dataclass
class Envelope:
    tier: str
    issuer: str
    scope: Optional[str]
    actions_authorized: list[str]
    data_class: str
    issued_at: str
    expires_at: str
    project_id: str
    nonce: str
    conversation_id: str
    in_reply_to: Optional[str]
    chain_depth: int
    disclosure_contract: Optional[dict] = None
    tokens: Optional[dict] = None
    refill_policy: Optional[dict] = None
    signature: str = ""

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Envelope":
        kwargs = {}
        for f in dataclasses.fields(cls):
            if f.name in data:
                kwargs[f.name] = data[f.name]
            elif f.default is dataclasses.MISSING:
                raise KeyError(f.name)
        return cls(**kwargs)


_SIGNATURE_EXCLUDED = {"signature"}

CONSENT_CLAIM_KEY = "recipient_confirmed"


def canonical_bytes(envelope: dict) -> bytes:
    canon = {k: v for k, v in envelope.items() if k not in _SIGNATURE_EXCLUDED}
    return json.dumps(canon, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("utf-8")


_DEV_FALLBACK_SECRET = "dev-envelope-secret-CHANGE-ME"


def _server_secret() -> bytes:
    return os.environ.get(
        "BEACON_ENVELOPE_SECRET", _DEV_FALLBACK_SECRET
    ).encode("utf-8")


_DEV_FALLBACK_SCHEDULER_KEY = "dev-scheduler-key-CHANGE-ME"


def scheduler_internal_key() -> str:
    return os.environ.get(
        "BEACON_SCHEDULER_INTERNAL_KEY", _DEV_FALLBACK_SCHEDULER_KEY
    )


def is_using_dev_scheduler_key() -> bool:
    configured = os.environ.get("BEACON_SCHEDULER_INTERNAL_KEY", "")
    if not configured:
        return True
    if configured == _DEV_FALLBACK_SCHEDULER_KEY:
        return True
    stripped = configured.strip()
    if stripped.startswith("<") and stripped.endswith(">"):
        return True
    return False


def is_using_dev_fallback() -> bool:
    configured = os.environ.get("BEACON_ENVELOPE_SECRET", "")
    if not configured:
        return True
    return configured == _DEV_FALLBACK_SECRET


def sign(envelope: dict) -> str:
    mac = hmac.new(_server_secret(), canonical_bytes(envelope),
                   hashlib.sha256).digest()
    return base64.b64encode(mac).decode("ascii")


def verify_signature(envelope: dict) -> bool:
    sig = envelope.get("signature", "")
    if not sig:
        return False
    expected = sign(envelope)
    return hmac.compare_digest(sig, expected)


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )


def _plus_seconds_iso(seconds: int) -> str:
    return (datetime.datetime.now(datetime.timezone.utc)
            + datetime.timedelta(seconds=seconds)).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )


def issue_envelope(
    *,
    tier: str,
    issuer: str,
    project_id: str,
    actions_authorized: list[str],
    data_class: str = "free",
    scope: Optional[str] = None,
    conversation_id: Optional[str] = None,
    in_reply_to: Optional[str] = None,
    chain_depth: int = 0,
    ttl_seconds: int = 3600,
    disclosure_contract: Optional[dict] = None,
    disclosure_policy: Optional[dict] = None,
    consent_claim: Optional[dict] = None,
) -> dict:
    if tier not in VALID_TIERS:
        raise ValueError(f"unknown tier: {tier!r}")
    if not isinstance(chain_depth, int) or isinstance(chain_depth, bool) \
            or chain_depth < 0:
        raise ValueError("chain_depth must be >= 0")
    if tier == TIER_T1 and scope is not None:
        raise ValueError("T1 envelope must have scope=None")
    if tier == TIER_T2 and not scope:
        raise ValueError("T2 envelope requires non-empty scope")
    if tier in (TIER_T3, TIER_T5) and scope is not None:
        raise ValueError(f"{tier} envelope must have scope=None")
    from approved_actions import ApprovedActionsError, validate_actions
    try:
        validate_actions(
            actions_authorized,
            allow_last_segment_wildcard=(tier == TIER_T2),
        )
    except ApprovedActionsError as exc:
        raise ValueError(str(exc)) from exc

    issued_at = _now_iso()
    expires_at = _plus_seconds_iso(ttl_seconds)
    nonce = secrets.token_urlsafe(16)
    convo = conversation_id or secrets.token_urlsafe(8)

    if disclosure_contract is not None:
        contract = normalize_disclosure_contract(disclosure_contract)
    elif disclosure_policy is not None:
        contract = disclosure_contract_from_policy(disclosure_policy)
    else:
        contract = default_disclosure_contract()

    body: dict[str, Any] = {
        "tier": tier,
        "issuer": issuer,
        "scope": scope,
        "actions_authorized": list(actions_authorized),
        "data_class": data_class,
        "issued_at": issued_at,
        "expires_at": expires_at,
        "project_id": project_id,
        "nonce": nonce,
        "conversation_id": convo,
        "in_reply_to": in_reply_to,
        "chain_depth": chain_depth,
        "disclosure_contract": contract,
        "tokens": None,
        "refill_policy": None,
    }
    if consent_claim is not None:
        body[CONSENT_CLAIM_KEY] = consent_claim
    body["signature"] = sign(body)
    return body


@dataclasses.dataclass
class VerifyResult:
    passed: bool
    effective_tier: str
    steps: dict[str, str]
    rejection_reason: Optional[str] = None

    def to_audit_dict(self) -> dict:
        return {
            "passed": self.passed,
            "effective_tier": self.effective_tier,
            "steps": dict(self.steps),
            "rejection_reason": self.rejection_reason,
        }


def _tier_internal_consistent(envelope: dict) -> Optional[str]:
    tier = envelope.get("tier")
    scope = envelope.get("scope")
    if tier == TIER_T1 and scope is not None:
        return "T1 must have scope=None"
    if tier == TIER_T2 and not scope:
        return "T2 requires non-empty scope"
    if tier in (TIER_T3, TIER_T5) and scope is not None:
        return f"{tier} must have scope=None"
    if envelope.get("tokens") is not None:
        return "tokens field reserved for Phase 2 (must be null)"
    if envelope.get("refill_policy") is not None:
        return "refill_policy field reserved for Phase 2 (must be null)"
    return None


def _within_time_window(envelope: dict, now: Optional[datetime.datetime] = None
                        ) -> Optional[str]:
    now = now or datetime.datetime.now(datetime.timezone.utc)
    try:
        issued = _parse_iso(envelope.get("issued_at", ""))
        expires = _parse_iso(envelope.get("expires_at", ""))
    except ValueError as e:
        return f"unparseable timestamp: {e}"
    if not issued or not expires:
        return "missing issued_at/expires_at"
    if issued > now:
        return "issued_at is in the future"
    if expires <= now:
        return "envelope expired"
    return None


def _parse_iso(value: str) -> Optional[datetime.datetime]:
    if not value:
        return None
    cleaned = value.replace("Z", "+00:00")
    return datetime.datetime.fromisoformat(cleaned)


def _chain_depth_limit(envelope: dict, *, cross_project: bool = False) -> int:
    if cross_project:
        return CHAIN_DEPTH_LIMIT_CROSS_PROJECT
    tier = envelope.get("tier")
    if tier == TIER_T2:
        return CHAIN_DEPTH_LIMIT_OPERATION
    return CHAIN_DEPTH_LIMIT_DEFAULT


def _action_permitted_by_tier(envelope: dict, action: Optional[str]) -> Optional[str]:
    if action is None:
        return None
    tier = envelope.get("tier")
    if tier == TIER_T5:
        return "T5 cannot request actions"
    authorized = envelope.get("actions_authorized") or []
    if action not in authorized and tier in (TIER_T1, TIER_T2):
        return f"action {action!r} not in actions_authorized"
    if action in HIGH_RISK_ACTIONS and tier != TIER_T1:
        return f"high-risk action {action!r} requires T1"
    return None


def _payload_disclosure_ok(envelope: dict, payload: dict) -> Optional[str]:
    if envelope.get("tier") != TIER_T5:
        return None
    if not isinstance(payload, dict):
        return "T5 payload must be a dict"
    return validate_t5_payload(payload)


def validate_t5_payload(payload: dict) -> Optional[str]:
    extra = set(payload.keys()) - T5_PING_KEYS
    if extra:
        return f"T5 payload keys not in allowlist: {sorted(extra)}"
    for key, value in payload.items():
        if isinstance(value, str):
            if len(value) > T5_PING_VALUE_MAX_LEN:
                return f"T5 payload field {key!r} exceeds {T5_PING_VALUE_MAX_LEN} chars"
        elif isinstance(value, (int, float, bool)) or value is None:
            continue
        else:
            return f"T5 payload field {key!r} must be primitive"
    return None


def verify(
    envelope: Optional[dict],
    *,
    project_id: str,
    payload: dict,
    requested_action: Optional[str],
    nonce_store: "NonceStore",
    parent_lookup: "ParentLookup",
    sender_session_id: str,
    cross_project: bool = False,
    now: Optional[datetime.datetime] = None,
) -> VerifyResult:
    steps: dict[str, str] = {}

    if envelope is None:
        steps["envelope_present"] = "missing → legacy T5"
        if requested_action is not None:
            return VerifyResult(
                passed=False,
                effective_tier=TIER_T5,
                steps=steps,
                rejection_reason=("legacy/missing envelope cannot request "
                                  "actions (T5-equivalent)"),
            )
        t5_check = validate_t5_payload(payload if isinstance(payload, dict) else {})
        if t5_check:
            steps["legacy_t5_payload"] = t5_check
            return VerifyResult(
                passed=False,
                effective_tier=TIER_T5,
                steps=steps,
                rejection_reason=None,
            )
        steps["legacy_t5_payload"] = "ok"
        return VerifyResult(passed=True, effective_tier=TIER_T5, steps=steps)

    if not verify_signature(envelope):
        steps["signature"] = "fail"
        return _degrade_to_t5(envelope, payload, requested_action, steps,
                              "signature verify failed")
    steps["signature"] = "ok"

    tier = envelope.get("tier")
    if tier not in VALID_TIERS:
        steps["tier"] = f"unknown: {tier!r}"
        return _degrade_to_t5(envelope, payload, requested_action, steps,
                              f"unknown tier {tier!r}")
    consistency = _tier_internal_consistent(envelope)
    if consistency:
        steps["tier_consistency"] = consistency
        return _degrade_to_t5(envelope, payload, requested_action, steps,
                              consistency)
    steps["tier_consistency"] = "ok"

    if envelope.get("project_id") != project_id:
        steps["project_match"] = (
            f"envelope.project_id={envelope.get('project_id')!r} "
            f"!= receiving project_id={project_id!r}")
        return _degrade_to_t5(envelope, payload, requested_action, steps,
                              "project_id mismatch", cross_project_dm=True)
    steps["project_match"] = "ok"

    time_fail = _within_time_window(envelope, now=now)
    if time_fail:
        steps["time_window"] = time_fail
        return _degrade_to_t5(envelope, payload, requested_action, steps,
                              time_fail)
    steps["time_window"] = "ok"

    nonce = envelope.get("nonce")
    if not nonce or not nonce_store.check_and_record(project_id, nonce):
        steps["nonce"] = "replay or missing"
        return _degrade_to_t5(envelope, payload, requested_action, steps,
                              "nonce replay or missing")
    steps["nonce"] = "ok"

    parent_id = envelope.get("in_reply_to")
    if parent_id:
        parent = parent_lookup.find_parent(project_id, parent_id)
        if not parent:
            steps["in_reply_to"] = "parent not found"
            return _degrade_to_t5(envelope, payload, requested_action, steps,
                                  "in_reply_to parent missing")
        parent_recipient = (parent.get("payload") or {}).get("recipient_session_id")
        if parent_recipient and sender_session_id and parent_recipient != sender_session_id:
            steps["in_reply_to"] = (
                f"sender={sender_session_id!r} was not parent recipient="
                f"{parent_recipient!r}")
            return _degrade_to_t5(envelope, payload, requested_action, steps,
                                  "in_reply_to sender/recipient mismatch")
        steps["in_reply_to"] = "ok"
    else:
        steps["in_reply_to"] = "n/a"

    depth = envelope.get("chain_depth", 0)
    limit = _chain_depth_limit(envelope, cross_project=cross_project)
    if (not isinstance(depth, int) or isinstance(depth, bool)
            or not (0 <= depth <= limit)):
        steps["chain_depth"] = f"depth={depth} out of [0, {limit}]"
        return _degrade_to_t5(envelope, payload, requested_action, steps,
                              f"chain_depth {depth} out of [0, {limit}]")
    steps["chain_depth"] = f"ok ({depth}/{limit})"

    action_fail = _action_permitted_by_tier(envelope, requested_action)
    if action_fail:
        steps["action_permission"] = action_fail
        return _degrade_to_t5(envelope, payload, requested_action, steps,
                              action_fail)
    steps["action_permission"] = "ok"

    disclosure_fail = _payload_disclosure_ok(envelope, payload)
    if disclosure_fail:
        steps["disclosure"] = disclosure_fail
        return _degrade_to_t5(envelope, payload, requested_action, steps,
                              disclosure_fail)
    steps["disclosure"] = "ok"

    return VerifyResult(passed=True, effective_tier=tier, steps=steps)


def _degrade_to_t5(envelope: dict, payload: dict,
                   requested_action: Optional[str], steps: dict[str, str],
                   reason: str, *, cross_project_dm: bool = False) -> VerifyResult:
    if requested_action is not None:
        return VerifyResult(
            passed=False,
            effective_tier=TIER_T5,
            steps=steps,
            rejection_reason=(f"{reason} (action {requested_action!r} "
                              "forbidden under T5 degrade)"),
        )
    t5_check = validate_t5_payload(payload if isinstance(payload, dict) else {})
    if t5_check:
        if cross_project_dm:
            steps["cross_project_dm_soft_degrade"] = t5_check
            return VerifyResult(
                passed=False,
                effective_tier=TIER_T5,
                steps=steps,
                rejection_reason=None,
            )
        return VerifyResult(
            passed=False,
            effective_tier=TIER_T5,
            steps=steps,
            rejection_reason=f"{reason} (T5 payload check: {t5_check})",
        )
    steps["soft_degrade_reason"] = reason
    return VerifyResult(
        passed=False,
        effective_tier=TIER_T5,
        steps=steps,
        rejection_reason=None,
    )


def decide_delivery(
    *,
    envelope: Optional[dict],
    effective_tier: str,
    requested_action: Optional[str],
    requested_delivery: str,
    t5_payload_conforms: bool = True,
) -> str:
    if effective_tier == TIER_T5:
        if requested_action is not None:
            return "notify-user-only"
        if requested_delivery == "auto-execute":
            return "notify-user-only" if not t5_payload_conforms else "propose-to-ai"
        if not t5_payload_conforms:
            return "notify-user-only"
        return requested_delivery

    if effective_tier == TIER_T3:
        if requested_action is not None and requested_delivery == "auto-execute":
            return "propose-to-ai"
        return requested_delivery

    if effective_tier == TIER_T2:
        authorized = set(envelope.get("actions_authorized") or [])
        if requested_action is not None and requested_action not in authorized:
            if requested_delivery == "auto-execute":
                return "propose-to-ai"
        return requested_delivery

    return requested_delivery


REPLY_KIND_SCHEMA = "schema"
REPLY_KIND_QUERY = "query"
REPLY_KIND_FREE = "free"
VALID_REPLY_KINDS = {REPLY_KIND_SCHEMA, REPLY_KIND_QUERY, REPLY_KIND_FREE}

T5_QUERY_KEYS = frozenset({"question", "ref", "kind"})
T5_QUERY_VALUE_MAX_LEN = 200


@dataclasses.dataclass
class DisclosureVerdict:
    permit: bool
    reason: str
    rewrite_to: Optional[dict] = None

    def to_audit_dict(self) -> dict:
        return {
            "permit": self.permit,
            "reason": self.reason,
            "rewrite_to": dict(self.rewrite_to) if self.rewrite_to else None,
        }


def _validate_query_payload(payload: dict) -> Optional[str]:
    if not isinstance(payload, dict):
        return "query payload must be a dict"
    extra = set(payload.keys()) - T5_QUERY_KEYS
    if extra:
        return f"query payload keys not in allowlist: {sorted(extra)}"
    for key, value in payload.items():
        if isinstance(value, str):
            if len(value) > T5_QUERY_VALUE_MAX_LEN:
                return (f"query payload field {key!r} exceeds "
                        f"{T5_QUERY_VALUE_MAX_LEN} chars")
        elif isinstance(value, (int, float, bool)) or value is None:
            continue
        else:
            return f"query payload field {key!r} must be primitive"
    return None


def _validate_high_sensitivity_schema(payload: dict) -> Optional[str]:
    if not isinstance(payload, dict):
        return "high-sensitivity reply payload must be a dict"
    keys = set(payload.keys())
    extra = keys - T5_RESPONSE_SCHEMA_HIGH_KEYS
    if extra:
        return (f"high-sensitivity reply keys not in allowlist "
                f"{sorted(T5_RESPONSE_SCHEMA_HIGH_KEYS)}: {sorted(extra)}")
    for key, value in payload.items():
        if isinstance(value, str):
            if len(value) > T5_PING_VALUE_MAX_LEN:
                return (f"high-sensitivity reply field {key!r} exceeds "
                        f"{T5_PING_VALUE_MAX_LEN} chars")
        elif isinstance(value, (int, float, bool)) or value is None:
            continue
        else:
            return f"high-sensitivity reply field {key!r} must be primitive"
    return None


def effective_tier_for_disclosure(envelope: Optional[dict]) -> str:
    if envelope is None:
        return TIER_T5
    tier = envelope.get("tier")
    in_reply_to = envelope.get("in_reply_to")
    if tier == TIER_T5 and in_reply_to:
        return TIER_T3
    return tier or TIER_T5


def _ack_only_rewrite() -> dict:
    return {"ack": True}


def disclosure_gate_check(
    envelope: Optional[dict],
    *,
    reply_kind: str,
    reply_payload: dict,
) -> DisclosureVerdict:
    if reply_kind not in VALID_REPLY_KINDS:
        return DisclosureVerdict(
            permit=False,
            reason=f"unknown reply_kind {reply_kind!r}",
            rewrite_to=_ack_only_rewrite(),
        )

    if envelope is None:
        contract = default_disclosure_contract()
    else:
        contract = normalize_disclosure_contract(
            envelope.get("disclosure_contract")
        )

    sensitivity = contract.get("sensitivity", SENSITIVITY_HIGH)
    response_mode = contract.get("t5_response_mode", T5_RESPONSE_MODE_SCHEMA_ONLY)
    allow_free_text = bool(contract.get("t5_free_text", False))

    effective_tier = effective_tier_for_disclosure(envelope)
    in_reply_chain = (effective_tier == TIER_T3)

    if reply_kind == REPLY_KIND_SCHEMA:
        fail = _validate_high_sensitivity_schema(reply_payload)
        if fail:
            return DisclosureVerdict(
                permit=False,
                reason=fail,
                rewrite_to=_ack_only_rewrite(),
            )
        return DisclosureVerdict(permit=True, reason="schema reply permitted")

    if reply_kind == REPLY_KIND_QUERY:
        if sensitivity == SENSITIVITY_HIGH and not in_reply_chain:
            return DisclosureVerdict(
                permit=False,
                reason=("query replies refused on high-sensitivity project "
                        "(send a schema reply with task_id reference instead)"),
                rewrite_to=_ack_only_rewrite(),
            )
        fail = _validate_query_payload(reply_payload)
        if fail:
            return DisclosureVerdict(
                permit=False,
                reason=fail,
                rewrite_to=_ack_only_rewrite(),
            )
        return DisclosureVerdict(permit=True, reason="query reply permitted")

    if sensitivity == SENSITIVITY_HIGH:
        return DisclosureVerdict(
            permit=False,
            reason=("free-text replies refused on high-sensitivity project "
                    "(use a schema reply: ack / busy / available / task_id)"),
            rewrite_to=_ack_only_rewrite(),
        )
    if response_mode == T5_RESPONSE_MODE_SCHEMA_ONLY:
        return DisclosureVerdict(
            permit=False,
            reason="response_mode=schema-only forbids free-text replies",
            rewrite_to=_ack_only_rewrite(),
        )
    if not allow_free_text:
        return DisclosureVerdict(
            permit=False,
            reason="t5_free_text disabled on this project",
            rewrite_to=_ack_only_rewrite(),
        )
    return DisclosureVerdict(permit=True, reason="free reply permitted")


class NonceStore:
    def check_and_record(self, project_id: str, nonce: str) -> bool:
        raise NotImplementedError


class InMemoryNonceStore(NonceStore):
    def __init__(self) -> None:
        self._seen: dict[str, tuple[str, float]] = {}

    def check_and_record(self, project_id: str, nonce: str) -> bool:
        import time
        now = time.time()
        expired = [n for n, (_, exp) in self._seen.items() if exp < now]
        for n in expired:
            self._seen.pop(n, None)
        key = nonce
        if key in self._seen:
            return False
        self._seen[key] = (project_id, now + NONCE_TTL_SECONDS)
        return True


class ParentLookup:
    def find_parent(self, project_id: str, event_id: str) -> Optional[dict]:
        raise NotImplementedError


class FunctionParentLookup(ParentLookup):
    def __init__(self, fn) -> None:
        self._fn = fn

    def find_parent(self, project_id: str, event_id: str) -> Optional[dict]:
        return self._fn(project_id, event_id)
