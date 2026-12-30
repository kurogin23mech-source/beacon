from __future__ import annotations

from typing import Optional

import sales_entities as se
import work_base

INJECT_SOURCE_MARKER = "injected"


def inject_inbound_communication(
    data: dict,
    target_id: str,
    summary: str,
    *,
    channel: str = "email",
    body: str = "",
    source_ref: str = "",
    source_url: str = "",
    occurred_at: str = "",
    at: str = "",
) -> dict:
    container, _linked = se.resolve_communication_target(data, target_id)
    if container is None:
        raise ValueError(
            "inject target not found (opp-…/acc-… target or act-…/nrt-… work "
            f"item): {target_id}")

    stamp = at or work_base.now_iso()

    source: dict = {INJECT_SOURCE_MARKER: True}
    if source_ref:
        source["ref"] = source_ref
    if source_url:
        source["url"] = source_url

    ball_before = se.derive_ball(container)

    comm_id = se.communication_add(
        data,
        target_id,
        summary,
        direction=se.COMM_INBOUND,
        channel=channel,
        body=body,
        source=source,
        occurred_at=occurred_at or stamp,
        created_at=stamp,
    )

    ball_after = se.derive_ball(container)

    return {
        "comm_id": comm_id,
        "target_id": container.get("id", target_id),
        "channel": (channel or "").strip().lower() or "other",
        "direction": se.COMM_INBOUND,
        "ball_before": ball_before,
        "ball_after": ball_after,
        "ingested": ball_after == se.BALL_SELF,
    }


def is_injected(comm: dict) -> bool:
    return bool((comm or {}).get("source", {}).get(INJECT_SOURCE_MARKER))
