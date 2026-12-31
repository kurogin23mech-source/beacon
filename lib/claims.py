from __future__ import annotations

import json
import os
import secrets
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional


CLAIM_CHANNEL = "claim-signal"

PAYLOAD_KIND_CLAIM = "claim"
PAYLOAD_KIND_CLAIM_RESPONSE = "claim_response"
PAYLOAD_KIND_CLAIM_RELEASE = "claim_release"

CLAIM_KIND_REQUEST = "request"
CLAIM_KIND_HANDOFF = "handoff"
CLAIM_KIND_CLAIM = "claim"
_VALID_CLAIM_KINDS = frozenset({
    CLAIM_KIND_REQUEST, CLAIM_KIND_HANDOFF, CLAIM_KIND_CLAIM,
})

TARGET_MS = "ms"
TARGET_TASK = "task"
TARGET_OPERATION = "operation"
TARGET_TREK = "trek"
TARGET_FREE = "free"

_VALID_TARGET_KINDS = frozenset({
    TARGET_MS, TARGET_TASK, TARGET_OPERATION, TARGET_FREE,
})

_READABLE_TARGET_KINDS = _VALID_TARGET_KINDS | frozenset({TARGET_TREK})


def valid_target_kinds() -> frozenset:
    return _VALID_TARGET_KINDS


def readable_target_kinds() -> frozenset:
    return _READABLE_TARGET_KINDS


RESPONSE_ACCEPT = "accept"
RESPONSE_DECLINE = "decline"
_VALID_RESPONSES = frozenset({RESPONSE_ACCEPT, RESPONSE_DECLINE})

OUTCOME_COMPLETED = "completed"
OUTCOME_ABANDONED = "abandoned"
_VALID_OUTCOMES = frozenset({OUTCOME_COMPLETED, OUTCOME_ABANDONED})


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def mint_claim_id() -> str:
    return f"cl-{int(time.time())}-{secrets.token_hex(3)}"


def build_claim_payload(
    *,
    claim_kind: str,
    from_session_id: str,
    target_kind: str,
    target_id: str,
    intent: str = "",
    to_session_id: str = "",
    expires_at: str = "",
    claim_id: Optional[str] = None,
    metadata: Optional[dict] = None,
    issued_at: Optional[str] = None,
) -> dict:
    if claim_kind not in _VALID_CLAIM_KINDS:
        raise ValueError(
            f"claim_kind must be one of {sorted(_VALID_CLAIM_KINDS)}, "
            f"got {claim_kind!r}"
        )
    if not from_session_id:
        raise ValueError("from_session_id is required")
    if target_kind not in _VALID_TARGET_KINDS:
        raise ValueError(
            f"target_kind must be one of {sorted(_VALID_TARGET_KINDS)}, "
            f"got {target_kind!r}"
        )
    if not target_id:
        raise ValueError("target_id is required")
    if claim_kind in (CLAIM_KIND_REQUEST, CLAIM_KIND_HANDOFF):
        if not to_session_id:
            raise ValueError(
                f"claim_kind={claim_kind} requires to_session_id "
                "(use claim_kind=claim for broadcast)"
            )
    else:
        if to_session_id:
            raise ValueError(
                "claim_kind=claim must not set to_session_id "
                "(use request/handoff for targeted claims)"
            )

    payload: dict = {
        "kind": PAYLOAD_KIND_CLAIM,
        "claim_kind": claim_kind,
        "claim_id": claim_id or mint_claim_id(),
        "target": {"kind": target_kind, "id": target_id},
        "from_session_id": from_session_id,
        "intent": intent or "",
        "issued_at": issued_at or _utcnow_iso(),
    }
    if to_session_id:
        payload["to_session_id"] = to_session_id
    if expires_at:
        payload["expires_at"] = expires_at
    if metadata is not None:
        if not isinstance(metadata, dict):
            raise ValueError("metadata must be a dict if provided")
        payload["metadata"] = metadata
    return payload


def build_response_payload(
    *,
    claim_id: str,
    decision: str,
    from_session_id: str,
    reason: str = "",
    issued_at: Optional[str] = None,
) -> dict:
    if not claim_id:
        raise ValueError("claim_id is required")
    if decision not in _VALID_RESPONSES:
        raise ValueError(
            f"decision must be one of {sorted(_VALID_RESPONSES)}, "
            f"got {decision!r}"
        )
    if not from_session_id:
        raise ValueError("from_session_id is required")
    return {
        "kind": PAYLOAD_KIND_CLAIM_RESPONSE,
        "claim_id": claim_id,
        "decision": decision,
        "from_session_id": from_session_id,
        "reason": reason or "",
        "issued_at": issued_at or _utcnow_iso(),
    }


def build_release_payload(
    *,
    claim_id: str,
    outcome: str,
    from_session_id: str,
    reason: str = "",
    issued_at: Optional[str] = None,
) -> dict:
    if not claim_id:
        raise ValueError("claim_id is required")
    if outcome not in _VALID_OUTCOMES:
        raise ValueError(
            f"outcome must be one of {sorted(_VALID_OUTCOMES)}, "
            f"got {outcome!r}"
        )
    if not from_session_id:
        raise ValueError("from_session_id is required")
    return {
        "kind": PAYLOAD_KIND_CLAIM_RELEASE,
        "claim_id": claim_id,
        "outcome": outcome,
        "from_session_id": from_session_id,
        "reason": reason or "",
        "issued_at": issued_at or _utcnow_iso(),
    }


def parse_claim_event(event: dict) -> Optional[dict]:
    if not isinstance(event, dict):
        return None
    if event.get("channel") != CLAIM_CHANNEL:
        return None
    payload = event.get("payload") or {}
    if not isinstance(payload, dict):
        return None
    if payload.get("kind") != PAYLOAD_KIND_CLAIM:
        return None

    claim_kind = payload.get("claim_kind")
    if claim_kind not in _VALID_CLAIM_KINDS:
        return None
    target = payload.get("target") or {}
    if not isinstance(target, dict):
        return None
    tk = target.get("kind")
    ti = target.get("id")
    if tk not in _READABLE_TARGET_KINDS or not ti:
        return None
    from_sid = payload.get("from_session_id") or ""
    if not from_sid:
        return None
    claim_id = payload.get("claim_id") or ""
    if not claim_id:
        return None
    record: dict = {
        "claim_id": claim_id,
        "claim_kind": claim_kind,
        "target": {"kind": tk, "id": ti},
        "from_session_id": from_sid,
        "intent": payload.get("intent") or "",
        "issued_at": payload.get("issued_at") or "",
        "event_id": event.get("event_id") or "",
    }
    to_sid = payload.get("to_session_id") or ""
    if to_sid:
        record["to_session_id"] = to_sid
    if payload.get("expires_at"):
        record["expires_at"] = payload["expires_at"]
    if isinstance(payload.get("metadata"), dict):
        record["metadata"] = payload["metadata"]
    return record


def parse_response_event(event: dict) -> Optional[dict]:
    if not isinstance(event, dict):
        return None
    if event.get("channel") != CLAIM_CHANNEL:
        return None
    payload = event.get("payload") or {}
    if not isinstance(payload, dict):
        return None
    if payload.get("kind") != PAYLOAD_KIND_CLAIM_RESPONSE:
        return None
    decision = payload.get("decision")
    if decision not in _VALID_RESPONSES:
        return None
    claim_id = payload.get("claim_id") or ""
    if not claim_id:
        return None
    from_sid = payload.get("from_session_id") or ""
    if not from_sid:
        return None
    return {
        "claim_id": claim_id,
        "decision": decision,
        "from_session_id": from_sid,
        "reason": payload.get("reason") or "",
        "issued_at": payload.get("issued_at") or "",
        "event_id": event.get("event_id") or "",
    }


def parse_release_event(event: dict) -> Optional[dict]:
    if not isinstance(event, dict):
        return None
    if event.get("channel") != CLAIM_CHANNEL:
        return None
    payload = event.get("payload") or {}
    if not isinstance(payload, dict):
        return None
    if payload.get("kind") != PAYLOAD_KIND_CLAIM_RELEASE:
        return None
    outcome = payload.get("outcome")
    if outcome not in _VALID_OUTCOMES:
        return None
    claim_id = payload.get("claim_id") or ""
    from_sid = payload.get("from_session_id") or ""
    if not claim_id or not from_sid:
        return None
    return {
        "claim_id": claim_id,
        "outcome": outcome,
        "from_session_id": from_sid,
        "reason": payload.get("reason") or "",
        "issued_at": payload.get("issued_at") or "",
        "event_id": event.get("event_id") or "",
    }


def latest_claims_by_target(events: list[dict]) -> dict[tuple, dict]:
    state: dict[tuple, dict] = {}

    sorted_events = sorted(
        (e for e in events if isinstance(e, dict)),
        key=lambda e: e.get("created_at") or "",
    )

    pending: dict[str, dict] = {}

    for ev in sorted_events:
        if ev.get("channel") != CLAIM_CHANNEL:
            continue

        claim = parse_claim_event(ev)
        if claim:
            target_key = (claim["target"]["kind"], claim["target"]["id"])
            kind = claim["claim_kind"]

            if kind == CLAIM_KIND_CLAIM:
                if target_key in state:
                    existing = state[target_key]
                    existing.setdefault("_conflicts", []).append({
                        "claim_id": claim["claim_id"],
                        "from_session_id": claim["from_session_id"],
                        "issued_at": claim["issued_at"],
                    })
                else:
                    state[target_key] = dict(claim)
            else:
                pending[claim["claim_id"]] = dict(claim)

            continue

        response = parse_response_event(ev)
        if response:
            cid = response["claim_id"]
            if cid in pending:
                req = pending.pop(cid)
                if response["decision"] == RESPONSE_ACCEPT:
                    target_key = (req["target"]["kind"], req["target"]["id"])
                    bound = dict(req)
                    bound["from_session_id"] = response["from_session_id"]
                    bound["issued_by_session_id"] = req["from_session_id"]
                    bound["accepted_at"] = response["issued_at"]
                    if target_key in state:
                        existing = state[target_key]
                        existing.setdefault("_conflicts", []).append({
                            "claim_id": bound["claim_id"],
                            "from_session_id": bound["from_session_id"],
                            "issued_at": bound["accepted_at"],
                        })
                    else:
                        state[target_key] = bound
            continue

        release = parse_release_event(ev)
        if release:
            cid = release["claim_id"]
            for key, rec in list(state.items()):
                if rec.get("claim_id") == cid:
                    del state[key]
                    break
            pending.pop(cid, None)
            continue

    return state


def _active_claims_path(beacon_dir: Optional[str] = None) -> str:
    base = beacon_dir or os.environ.get("BEACON_DIR", "") or ".beacon"
    return os.path.join(base, "active_claims.json")


def _read_active_claims(beacon_dir: Optional[str] = None) -> dict:
    path = _active_claims_path(beacon_dir)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        return data
    except (OSError, json.JSONDecodeError):
        return {}


def _write_active_claims(data: dict, *, beacon_dir: Optional[str] = None):
    base = beacon_dir or os.environ.get("BEACON_DIR", "") or ".beacon"
    os.makedirs(base, exist_ok=True)
    path = _active_claims_path(beacon_dir)
    fd, tmp = tempfile.mkstemp(prefix=".active_claims.", dir=base)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def record_local_claim(
    claim_payload: dict, *, beacon_dir: Optional[str] = None,
) -> None:
    if not isinstance(claim_payload, dict):
        raise TypeError("claim_payload must be a dict")
    cid = claim_payload.get("claim_id")
    if not cid:
        raise ValueError("claim_payload must include claim_id")
    data = _read_active_claims(beacon_dir)
    data[cid] = claim_payload
    _write_active_claims(data, beacon_dir=beacon_dir)


def release_local_claim(
    claim_id: str, *, beacon_dir: Optional[str] = None,
) -> bool:
    data = _read_active_claims(beacon_dir)
    if claim_id in data:
        del data[claim_id]
        _write_active_claims(data, beacon_dir=beacon_dir)
        return True
    return False


def list_local_claims(
    *,
    mine: Optional[str] = None,
    target_kind: Optional[str] = None,
    target_id: Optional[str] = None,
    beacon_dir: Optional[str] = None,
) -> list[dict]:
    data = _read_active_claims(beacon_dir)
    out = []
    for cid, rec in data.items():
        if mine and rec.get("from_session_id") != mine:
            continue
        if target_kind or target_id:
            target = rec.get("target") or {}
            if target_kind and target.get("kind") != target_kind:
                continue
            if target_id and target.get("id") != target_id:
                continue
        out.append(rec)
    out.sort(key=lambda r: r.get("issued_at") or "")
    return out


_cloud_provider: Optional["_CloudProvider"] = None


class _CloudProvider:
    def resolve(self):
        return None


def register_cloud_provider(provider) -> None:
    global _cloud_provider
    _cloud_provider = provider


def _resolve_cloud() -> Optional[tuple]:
    p = _cloud_provider
    if p is None:
        return None
    try:
        result = p() if callable(p) else p.resolve()
    except Exception:
        return None
    if not result:
        return None
    try:
        client, project_id = result
    except (TypeError, ValueError):
        return None
    if not project_id:
        return None
    return client, project_id


def _record_cloud_claim(claim_payload: dict) -> bool:
    resolved = _resolve_cloud()
    if not resolved:
        return False
    client, project_id = resolved
    cid = claim_payload.get("claim_id")
    if not cid:
        return False
    try:
        client.save_active_claim(project_id, cid, claim_payload)
        return True
    except Exception:
        return False


def _release_cloud_claim(claim_id: str) -> Optional[bool]:
    resolved = _resolve_cloud()
    if not resolved:
        return None
    client, project_id = resolved
    try:
        result = client.delete_active_claim(project_id, claim_id)
    except Exception:
        return None
    if isinstance(result, dict):
        return bool(result.get("deleted"))
    return True


def _list_cloud_claims() -> Optional[list[dict]]:
    resolved = _resolve_cloud()
    if not resolved:
        return None
    client, project_id = resolved
    try:
        return client.list_active_claims(project_id)
    except Exception:
        return None


def record_claim(
    claim_payload: dict, *, beacon_dir: Optional[str] = None,
) -> None:
    record_local_claim(claim_payload, beacon_dir=beacon_dir)
    _record_cloud_claim(claim_payload)


def release_claim(
    claim_id: str, *, beacon_dir: Optional[str] = None,
) -> bool:
    cloud_outcome = _release_cloud_claim(claim_id)
    local_dropped = release_local_claim(claim_id, beacon_dir=beacon_dir)
    if cloud_outcome is None:
        return local_dropped
    return bool(cloud_outcome) or local_dropped


def list_claims(
    *,
    mine: Optional[str] = None,
    target_kind: Optional[str] = None,
    target_id: Optional[str] = None,
    beacon_dir: Optional[str] = None,
) -> list[dict]:
    cloud_records = _list_cloud_claims()
    if cloud_records is None:
        return list_local_claims(
            mine=mine, target_kind=target_kind, target_id=target_id,
            beacon_dir=beacon_dir,
        )
    out: list[dict] = []
    for rec in cloud_records:
        if mine and rec.get("from_session_id") != mine:
            continue
        if target_kind or target_id:
            target = rec.get("target") or {}
            if target_kind and target.get("kind") != target_kind:
                continue
            if target_id and target.get("id") != target_id:
                continue
        out.append(rec)
    out.sort(key=lambda r: r.get("issued_at") or "")
    return out
