from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional


VALID_INVITE_ROLES = {"viewer", "editor"}
DEFAULT_EXPIRY_DAYS = 7


def generate_token(project_id: str = "") -> str:
    suffix = secrets.token_urlsafe(32)
    if project_id:
        return f"{project_id}.{suffix}"
    return suffix


def parse_token_project_id(token: str) -> str:
    if not token or "." not in token:
        return ""
    pid, _, _ = token.partition(".")
    return pid


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _expiry_iso(days: int = DEFAULT_EXPIRY_DAYS) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def _is_expired(expires_at: str) -> bool:
    try:
        dt = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
    except Exception:
        return True
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt < datetime.now(timezone.utc)


def invitations_list(data: dict) -> list:
    inv = data.get("invitations")
    if not isinstance(inv, list):
        return []
    return [i for i in inv if isinstance(i, dict)]


def invitation_create(
    data: dict,
    *,
    email: str,
    role: str,
    invited_by_user_id: str,
    invited_by_email: str = "",
    expiry_days: int = DEFAULT_EXPIRY_DAYS,
    project_id: str = "",
) -> tuple[dict, str]:
    if not email or "@" not in email:
        raise ValueError("email is required and must look like an address")
    email = email.strip().lower()
    if role not in VALID_INVITE_ROLES:
        raise ValueError(
            f"Invalid invite role: {role}. Valid: {', '.join(sorted(VALID_INVITE_ROLES))}"
        )
    invitations = data.setdefault("invitations", [])
    if not isinstance(invitations, list):
        invitations = []
        data["invitations"] = invitations

    for inv in invitations:
        if (isinstance(inv, dict)
                and inv.get("email") == email
                and not _is_expired(inv.get("expires_at", ""))):
            raise ValueError(
                f"A live invitation for '{email}' already exists. "
                "Cancel it first to issue a new token."
            )

    members = data.get("members") or []
    if isinstance(members, list):
        for m in members:
            if isinstance(m, dict) and (m.get("email") or "").lower() == email:
                raise ValueError(f"'{email}' is already a project member")

    token = generate_token(project_id)
    invitation = {
        "id": secrets.token_urlsafe(8),
        "token_hash": hash_token(token),
        "email": email,
        "role": role,
        "invited_by": invited_by_user_id,
        "invited_by_email": invited_by_email,
        "created_at": _now_iso(),
        "expires_at": _expiry_iso(expiry_days),
    }
    invitations.append(invitation)
    return invitation, token


def invitation_cancel(data: dict, invitation_id: str) -> dict:
    invitations = data.get("invitations") or []
    if not isinstance(invitations, list):
        raise ValueError(f"Invitation not found: {invitation_id}")
    for i, inv in enumerate(invitations):
        if isinstance(inv, dict) and inv.get("id") == invitation_id:
            return invitations.pop(i)
    raise ValueError(f"Invitation not found: {invitation_id}")


def invitation_find_by_token(data: dict, token: str) -> Optional[dict]:
    th = hash_token(token)
    for inv in invitations_list(data):
        if inv.get("token_hash") == th:
            if _is_expired(inv.get("expires_at", "")):
                return None
            return inv
    return None


def invitation_consume(data: dict, token: str) -> dict:
    th = hash_token(token)
    invitations = data.get("invitations") or []
    if not isinstance(invitations, list):
        raise ValueError("invitation not found")
    for i, inv in enumerate(invitations):
        if not isinstance(inv, dict):
            continue
        if inv.get("token_hash") != th:
            continue
        if _is_expired(inv.get("expires_at", "")):
            invitations.pop(i)
            raise ValueError("invitation expired")
        return invitations.pop(i)
    raise ValueError("invitation not found")


def invitation_sweep_expired(data: dict) -> int:
    invitations = data.get("invitations") or []
    if not isinstance(invitations, list):
        return 0
    kept = [inv for inv in invitations
            if isinstance(inv, dict) and not _is_expired(inv.get("expires_at", ""))]
    removed = len(invitations) - len(kept)
    data["invitations"] = kept
    return removed


def invitation_public_view(inv: dict, *, include_token_hash: bool = False) -> dict:
    out = {
        "id": inv.get("id", ""),
        "email": inv.get("email", ""),
        "role": inv.get("role", ""),
        "invited_by": inv.get("invited_by", ""),
        "invited_by_email": inv.get("invited_by_email", ""),
        "created_at": inv.get("created_at", ""),
        "expires_at": inv.get("expires_at", ""),
    }
    if include_token_hash:
        out["token_hash"] = inv.get("token_hash", "")
    return out
