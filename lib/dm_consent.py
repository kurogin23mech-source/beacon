from __future__ import annotations

import secrets
import time
from datetime import datetime, timezone
from typing import Iterable, Optional


try:
    import dm_qualgate as _qualgate
except ImportError:
    from lib import dm_qualgate as _qualgate


def _is_pre_approved_channel(channel: str) -> bool:
    return _qualgate.is_pre_approved_channel(channel)


CONSENT_SKIP_SAME_USER = "same_user"
CONSENT_SKIP_UNRESOLVED = "unresolved_identity"
CONSENT_SKIP_PRE_APPROVED = "pre_approved_channel"
CONSENT_SKIP_NON_DM = "non_dm_channel"
CONSENT_SKIP_OPERATION = "operation_envelope"
CONSENT_SKIP_REPLY = "reply_derived_recipient"

CONSENT_REQUIRED_CROSS_USER = "cross_user_new_send"


CONSENT_REASON_EXPLANATIONS = {
    CONSENT_SKIP_SAME_USER:
        "宛先は自分自身の別セッションなので、人間の宛先確認は要りません。",
    CONSENT_SKIP_UNRESOLVED:
        "送信元か宛先の身元が解決できず、別人と断定できないので確認は求めません "
        "(別プロジェクトの自分宛を塞いでしまわないため)。",
    CONSENT_SKIP_PRE_APPROVED:
        "人間が事前に承認した発火が載る channel なので、確認は要りません "
        "(現在は operation-trigger のみ)。",
    CONSENT_SKIP_NON_DM:
        "dm 以外の channel は特定の相手に向けた送信ではないので、確認は要りません。",
    CONSENT_SKIP_OPERATION:
        "Operation の事前承認 (envelope) で送るので、確認は要りません。",
    CONSENT_SKIP_REPLY:
        "返信は宛先を親メッセージから導くので別人に飛ばず、確認は要りません。",
    CONSENT_REQUIRED_CROSS_USER:
        "宛先が自分とは別のユーザー (別の人間) への新規 DM なので、人間が宛先を "
        "確認した証跡が要ります。無いとサーバが 403 で拒否します。"
        "プロジェクトが同じかどうかは判定に関係ありません。",
}


def channel_is_recognized(channel: str) -> bool:
    c = str(channel or "")
    if not c:
        return True
    return c == "dm" or _is_pre_approved_channel(c)


RETIRED_CONSENT_REASON_EXPLANATIONS = {
    "shared_trek_member":
        "【引退した判定】当時は送信者と受信者が同じ Trek に参加していれば、双方が "
        "AI 間のやり取りに同意済みとみなして確認を省いていました。ms-185 でこの "
        "規則は廃止され、別人宛の action 付き DM は必ず人間の確認を要します。",
    "trek_scoped_channel":
        "【引退した判定】当時は Trek (= 共同作業空間) の channel を事前承認済みと "
        "見なして確認を省いていました。ms-185 でこの規則は廃止され、現在は "
        "operation-trigger のみが事前承認済みです。",
}


def explain_consent_reason(reason: str) -> str:
    if reason in CONSENT_REASON_EXPLANATIONS:
        return CONSENT_REASON_EXPLANATIONS[reason]
    if reason in RETIRED_CONSENT_REASON_EXPLANATIONS:
        return RETIRED_CONSENT_REASON_EXPLANATIONS[reason]
    return f"判定理由 '{reason}' の説明が未登録です (lib/dm_consent.py)。"


def classify_send_consent(
    *,
    sender_user_id: str,
    recipient_user_id: str,
    channel: str = "dm",
    is_reply: bool = False,
    operation_envelope: bool = False,
) -> tuple[bool, str]:
    if sender_user_id and sender_user_id == recipient_user_id:
        return (False, CONSENT_SKIP_SAME_USER)

    if _is_pre_approved_channel(channel):
        return (False, CONSENT_SKIP_PRE_APPROVED)

    if str(channel or "") != "dm":
        return (False, CONSENT_SKIP_NON_DM)

    if operation_envelope:
        return (False, CONSENT_SKIP_OPERATION)

    if is_reply:
        return (False, CONSENT_SKIP_REPLY)

    if not (sender_user_id and recipient_user_id):
        return (False, CONSENT_SKIP_UNRESOLVED)

    return (True, CONSENT_REQUIRED_CROSS_USER)


def cross_user_send_advisory(
    *,
    sender_email: str,
    recipient_email: str,
    channel: str = "dm",
    is_reply: bool = False,
    recipient_confirmed: bool = False,
) -> Optional[str]:
    if recipient_confirmed:
        return None
    required, _reason = classify_send_consent(
        sender_user_id=sender_email or "",
        recipient_user_id=recipient_email or "",
        channel=channel,
        is_reply=is_reply,
        operation_envelope=False,
    )
    if not required:
        return None
    return (
        "Note: 宛先が別ユーザーの新規 DM に見えます。正しい宛先なら問題ありません。"
        " /beacon-dm-send を使うと宛先を人間が確認し recipient_confirmed claim を"
        " 発行します (この経路を通らない cross-user 新規 DM は server 側の 403"
        " backstop に当たることがあります)。この送信は続行します。"
    )


RECIPIENT_CONFIRMED_KIND = "recipient_confirmed"

CONSENT_CLAIM_KEY = "recipient_confirmed"


def mint_confirmation_id() -> str:
    return f"rc-{int(time.time())}-{secrets.token_hex(3)}"


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_recipient_confirmed_claim(
    *,
    confirmed_by_user_id: str,
    confirmed_by_email: str = "",
    recipient_session_id: str = "",
    recipient_user_id: str = "",
    recipient_project_id: str = "",
    channel: str = "dm",
    confirmation_id: Optional[str] = None,
    confirmed_at: Optional[str] = None,
) -> dict:
    if not confirmed_by_user_id:
        raise ValueError("confirmed_by_user_id is required")
    if not (recipient_session_id or recipient_user_id):
        raise ValueError(
            "at least one of recipient_session_id / recipient_user_id "
            "is required (the claim must pin a target)"
        )
    return {
        "kind": RECIPIENT_CONFIRMED_KIND,
        "confirmation_id": confirmation_id or mint_confirmation_id(),
        "confirmed_by": {
            "user_id": confirmed_by_user_id,
            "email": confirmed_by_email or "",
        },
        "confirmed_at": confirmed_at or _utcnow_iso(),
        "recipient": {
            "session_id": recipient_session_id or "",
            "user_id": recipient_user_id or "",
            "project_id": recipient_project_id or "",
        },
        "channel": channel or "dm",
    }


def parse_recipient_confirmed_claim(obj: object) -> Optional[dict]:
    if not isinstance(obj, dict):
        return None
    if obj.get("kind") != RECIPIENT_CONFIRMED_KIND:
        return None
    confirmed_by = obj.get("confirmed_by") or {}
    if not isinstance(confirmed_by, dict):
        return None
    by_uid = str(confirmed_by.get("user_id") or "")
    if not by_uid:
        return None
    recipient = obj.get("recipient") or {}
    if not isinstance(recipient, dict):
        return None
    r_sid = str(recipient.get("session_id") or "")
    r_uid = str(recipient.get("user_id") or "")
    if not (r_sid or r_uid):
        return None
    cid = str(obj.get("confirmation_id") or "")
    if not cid:
        return None
    return {
        "kind": RECIPIENT_CONFIRMED_KIND,
        "confirmation_id": cid,
        "confirmed_by": {
            "user_id": by_uid,
            "email": str(confirmed_by.get("email") or ""),
        },
        "confirmed_at": str(obj.get("confirmed_at") or ""),
        "recipient": {
            "session_id": r_sid,
            "user_id": r_uid,
            "project_id": str(recipient.get("project_id") or ""),
        },
        "channel": str(obj.get("channel") or "dm"),
    }


def claim_matches_recipient(
    claim: object,
    *,
    recipient_session_id: str = "",
    recipient_user_id: str = "",
) -> bool:
    parsed = parse_recipient_confirmed_claim(claim)
    if parsed is None:
        return False
    pinned = parsed["recipient"]
    if pinned["session_id"] and recipient_session_id:
        if pinned["session_id"] == recipient_session_id:
            return True
    if pinned["user_id"] and recipient_user_id:
        if pinned["user_id"] == recipient_user_id:
            return True
    return False


SEND_ALLOW_CONFIRMED = "cross_user_confirmed"
SEND_DENY_MISSING_CONFIRMATION = "cross_user_missing_confirmation"
SEND_DENY_RECIPIENT_MISMATCH = "cross_user_confirmation_recipient_mismatch"


def evaluate_send(
    *,
    sender_user_id: str,
    recipient_user_id: str,
    recipient_session_id: str = "",
    channel: str = "dm",
    is_reply: bool = False,
    operation_envelope: bool = False,
    consent_claim: object = None,
) -> dict:
    consent_required, verdict = classify_send_consent(
        sender_user_id=sender_user_id,
        recipient_user_id=recipient_user_id,
        channel=channel,
        is_reply=is_reply,
        operation_envelope=operation_envelope,
    )
    if not consent_required:
        return {"allow": True, "consent_required": False, "reason": verdict}

    parsed = parse_recipient_confirmed_claim(consent_claim)
    if parsed is None:
        return {
            "allow": False,
            "consent_required": True,
            "reason": SEND_DENY_MISSING_CONFIRMATION,
        }
    if not claim_matches_recipient(
        parsed,
        recipient_session_id=recipient_session_id,
        recipient_user_id=recipient_user_id,
    ):
        return {
            "allow": False,
            "consent_required": True,
            "reason": SEND_DENY_RECIPIENT_MISMATCH,
        }
    return {
        "allow": True,
        "consent_required": True,
        "reason": SEND_ALLOW_CONFIRMED,
    }


__all__ = [
    "CONSENT_SKIP_SAME_USER",
    "CONSENT_SKIP_UNRESOLVED",
    "CONSENT_SKIP_PRE_APPROVED",
    "CONSENT_SKIP_NON_DM",
    "CONSENT_SKIP_OPERATION",
    "CONSENT_SKIP_REPLY",
    "CONSENT_REQUIRED_CROSS_USER",
    "RECIPIENT_CONFIRMED_KIND",
    "CONSENT_CLAIM_KEY",
    "SEND_ALLOW_CONFIRMED",
    "SEND_DENY_MISSING_CONFIRMATION",
    "SEND_DENY_RECIPIENT_MISMATCH",
    "CONSENT_REASON_EXPLANATIONS",
    "RETIRED_CONSENT_REASON_EXPLANATIONS",
    "classify_send_consent",
    "channel_is_recognized",
    "explain_consent_reason",
    "mint_confirmation_id",
    "build_recipient_confirmed_claim",
    "parse_recipient_confirmed_claim",
    "claim_matches_recipient",
    "evaluate_send",
]
