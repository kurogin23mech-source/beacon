from __future__ import annotations

from typing import Any

RECEIVING = "receiving"
NEVER_STARTED = "never_started"
STALE = "stale"

_VERDICTS = frozenset({RECEIVING, NEVER_STARTED, STALE})


def classify_receive(row: dict[str, Any]) -> dict[str, Any]:
    last_poll = str(row.get("last_poll_at") or "").strip()
    bridge = bool(row.get("bridge"))
    health = row.get("poll_health")
    healthy = bool(health.get("healthy")) if isinstance(health, dict) else False

    if not last_poll:
        return {
            "verdict": NEVER_STARTED,
            "can_receive_live": False,
            "headline": "送信専用 (受信 bridge 未起動)",
            "advice": (
                "この cwd では受信 bridge が一度も起動していません "
                "(= .mcp.json 無し / channel 未 install の可能性)。"
                "`beacon bus send` は効きますが、他セッションからの DM は "
                "live-wake せず、次回 prompt の catch-up でのみ届きます。"
                "`beacon channel install` でこの cwd の受信を有効化できます。"
            ),
        }
    if bridge and healthy:
        return {
            "verdict": RECEIVING,
            "can_receive_live": True,
            "headline": "受信中",
            "advice": "",
        }
    return {
        "verdict": STALE,
        "can_receive_live": False,
        "headline": "受信 bridge 停止の可能性",
        "advice": (
            f"受信 bridge が過去に起動しましたが、現在は live に poll して "
            f"いません (最終 poll: {last_poll})。セッションが落ちた / aging "
            f"out した可能性があります。"
        ),
    }
