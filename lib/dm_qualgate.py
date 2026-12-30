from __future__ import annotations

PRE_APPROVED_CHANNELS = frozenset({
    "operation-trigger",
})

CAT_NORMAL = "normal_chat"
CAT_EXTERNAL = "external"
CAT_ACTION = "action"
CAT_CONFIDENTIAL = "confidential"


def is_pre_approved_channel(channel: str) -> bool:
    return str(channel or "") in PRE_APPROVED_CHANNELS


def _same_user(sender_user_id: str, recipient_user_id: str) -> bool:
    su = str(sender_user_id or "").strip().lower()
    ru = str(recipient_user_id or "").strip().lower()
    return bool(su) and su == ru


def classify_outbound_reply(
    channel: str = "",
    sender_project_id: str = "",
    recipient_project_id: str = "",
    actions_authorized=None,
    confidential: bool = False,
    sender_user_id: str = "",
    recipient_user_id: str = "",
) -> str:
    if confidential:
        return CAT_CONFIDENTIAL
    if actions_authorized and len(list(actions_authorized)) > 0:
        return CAT_ACTION
    if is_pre_approved_channel(channel):
        return CAT_NORMAL
    if (
        recipient_project_id and sender_project_id
        and recipient_project_id != sender_project_id
    ):
        if _same_user(sender_user_id, recipient_user_id):
            return CAT_NORMAL
        return CAT_EXTERNAL
    return CAT_NORMAL


def evaluate_outbound_qual_gate(classification: str, armed: bool) -> dict:
    if not armed:
        return {"hold": False, "category": classification, "reason": "not_armed"}
    if classification == CAT_NORMAL:
        return {"hold": False, "category": classification, "reason": CAT_NORMAL}
    return {
        "hold": True,
        "category": classification,
        "reason": f"{classification}_needs_human",
    }


def qual_hold_message(category: str) -> str:
    if category == CAT_EXTERNAL:
        return (
            "reply held: this is an autonomous cross-project message to another "
            "project's bus. armed mode holds 外部宛 (external) sends for you to "
            "review. Send it yourself (e.g. via /beacon-dm-send) if intended."
        )
    if category == CAT_CONFIDENTIAL:
        return (
            "reply held: flagged confidential. armed mode holds 機密 "
            "(confidential) sends for you to review before it leaves this session."
        )
    if category == CAT_ACTION:
        return (
            "reply held: this reply carries an authorised action. armed mode "
            "holds action付き sends for your approval (a text ping would not be "
            "held)."
        )
    return "reply held for human review."
