from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Optional, Tuple

TOKEN_PREFIX = "bmk."

_KEY_ID_BYTES = 9
_SECRET_BYTES = 32


def _rand_key_id() -> str:
    return secrets.token_urlsafe(_KEY_ID_BYTES)


def _rand_secret() -> str:
    return secrets.token_urlsafe(_SECRET_BYTES)


def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def format_token(project_id: str, key_id: str, secret: str) -> str:
    return f"{TOKEN_PREFIX}{project_id}.{key_id}.{secret}"


def looks_like_machine_key(raw: str) -> bool:
    return isinstance(raw, str) and raw.startswith(TOKEN_PREFIX)


def parse_token(raw: str) -> Optional[Tuple[str, str, str]]:
    if not looks_like_machine_key(raw):
        return None
    body = raw[len(TOKEN_PREFIX):]
    parts = body.rsplit(".", 2)
    if len(parts) != 3:
        return None
    project_id, key_id, secret = parts
    if not project_id or not key_id or not secret:
        return None
    return project_id, key_id, secret


def build_record(
    project_id: str,
    key_id: str,
    secret: str,
    *,
    label: str = "",
    created_by: str = "",
    now: str,
) -> dict:
    return {
        "key_id": key_id,
        "project_id": project_id,
        "secret_hash": hash_secret(secret),
        "label": label,
        "created_by": created_by,
        "created_at": now,
        "revoked_at": None,
    }


def issue(
    project_id: str,
    *,
    label: str = "",
    created_by: str = "",
    now: str,
    key_id: Optional[str] = None,
    secret: Optional[str] = None,
) -> Tuple[str, dict]:
    key_id = key_id or _rand_key_id()
    secret = secret or _rand_secret()
    raw = format_token(project_id, key_id, secret)
    record = build_record(
        project_id, key_id, secret,
        label=label, created_by=created_by, now=now,
    )
    return raw, record


def verify_token(raw: str, record: Optional[dict]) -> Optional[dict]:
    parsed = parse_token(raw)
    if parsed is None:
        return None
    project_id, key_id, secret = parsed
    if not record:
        return None
    if record.get("project_id") != project_id:
        return None
    if record.get("key_id") != key_id:
        return None
    if record.get("revoked_at"):
        return None
    stored_hash = record.get("secret_hash", "")
    if not stored_hash:
        return None
    if not hmac.compare_digest(hash_secret(secret), stored_hash):
        return None
    return record


def redacted(record: dict) -> dict:
    return {
        "key_id": record.get("key_id", ""),
        "project_id": record.get("project_id", ""),
        "label": record.get("label", ""),
        "created_by": record.get("created_by", ""),
        "created_at": record.get("created_at", ""),
        "revoked_at": record.get("revoked_at"),
        "revoked": bool(record.get("revoked_at")),
    }
