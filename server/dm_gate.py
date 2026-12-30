from __future__ import annotations

from typing import Iterable


GATE_REASON_SAME_USER = "same_user"
GATE_REASON_NO_ACTIONS = "no_actions_authorized"
GATE_REASON_CROSS_USER_ACTION = "cross_user_action_pending_approval"


def should_gate_dm_action(
    sender_user_id: str,
    receiver_user_id: str,
    actions_authorized: Iterable[str] | None,
) -> tuple[bool, str]:
    if sender_user_id and sender_user_id == receiver_user_id:
        return (False, GATE_REASON_SAME_USER)

    actions_list = list(actions_authorized) if actions_authorized else []
    if not actions_list:
        return (False, GATE_REASON_NO_ACTIONS)

    return (True, GATE_REASON_CROSS_USER_ACTION)
