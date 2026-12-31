from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable, NamedTuple

AUTO_EXECUTE = "auto-execute"
PROPOSE_TO_AI = "propose-to-ai"
NOTIFY_USER_ONLY = "notify-user-only"

OPERATION_TRIGGER_CHANNEL = "operation-trigger"

GATED_PROVENANCE_CHANNELS = frozenset({
    "operation-trigger",
})

RETIRED_PROVENANCE_CHANNELS: frozenset = frozenset({
    "trek-trigger",
    "trek-progress-check",
    "trek-task-review",
    "trek-leader-digest",
})

OPERATION_ENVELOPE_TIER = "T2"

_DOWNGRADE_ALLOWLIST_MISS = ""
DOWNGRADE_NON_SYSTEM_ENVELOPE = "non-system-envelope"
DOWNGRADE_RETIRED_CHANNEL = "retired-provenance-channel"

_SAFE_ID_RE = re.compile(r"[^A-Za-z0-9_-]")


def sanitize_id(raw: object, *, fallback: str = "?", maxlen: int = 64) -> str:
    cleaned = _SAFE_ID_RE.sub("", str(raw or ""))[:maxlen]
    return cleaned or fallback


def has_approved_operation_envelope(ev: dict) -> bool:
    env = ev.get("envelope")
    if not isinstance(env, dict):
        return False
    if env.get("tier") != OPERATION_ENVELOPE_TIER:
        return False
    scope = env.get("scope")
    payload = ev.get("payload")
    op_id = payload.get("op_id") if isinstance(payload, dict) else None
    return bool(scope) and bool(op_id) and scope == op_id


class ProvenanceRequirement(NamedTuple):
    predicate: Callable[[dict], bool]
    advice: str


_OPERATION_ADVICE = (
    "channel は許可リスト済だが、この op_id を人間が承認した封筒 "
    f"(tier={OPERATION_ENVELOPE_TIER}) が付いていない / 承認の scope が "
    "この op_id を指していません。"
    "`beacon operation approve <op-id>` で承認すると直ります"
)

PROVENANCE_REQUIREMENTS = {
    OPERATION_TRIGGER_CHANNEL: ProvenanceRequirement(
        has_approved_operation_envelope, _OPERATION_ADVICE),
}


def has_required_provenance(ev: dict) -> bool:
    requirement = PROVENANCE_REQUIREMENTS.get(str(ev.get("channel") or ""))
    if requirement is None:
        return False
    return requirement.predicate(ev)


UNKNOWN_REASON_SENTINEL = "この受信 hook が知りません"


def downgrade_advice(reason: str, channel: str = "", *,
                     retired_channels=RETIRED_PROVENANCE_CHANNELS) -> str:
    if not reason:
        if str(channel or "") in retired_channels:
            return ("この channel は引退済みで、サーバはもう発行しません "
                    "(許可リストにも入っていません)。`beacon bus auto-execute add` "
                    "で許可しても自律実行にはならないので、登録しないでください")
        return "channel not in bus_auto_execute_channels (= 人間が許可する前)"
    if reason == DOWNGRADE_RETIRED_CHANNEL:
        return ("channel は allowlist 済だが、サーバが発行する channel では "
                "なくなっています (= 古い opt-in が残った状態)。"
                "`beacon bus auto-execute remove --channel <名前>` で外してください")
    if reason == DOWNGRADE_NON_SYSTEM_ENVELOPE:
        requirement = PROVENANCE_REQUIREMENTS.get(str(channel or ""))
        if requirement is None:
            return (f"channel は許可リスト済だが、要求された証拠の封筒が付いて "
                    f"いません (channel='{channel or '?'}' の要求が "
                    "PROVENANCE_REQUIREMENTS に無いため、回復手段を提示できません)")
        return requirement.advice
    return (f"理由タグ '{reason}' は{UNKNOWN_REASON_SENTINEL} "
            "(= bus_delivery に理由が足され、hook が追従していない)")


def read_auto_execute_channels(root: "str | Path") -> list[str]:
    path = Path(root) / ".beacon" / "project.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    raw = data.get("bus_auto_execute_channels")
    if not isinstance(raw, list):
        return []
    return [c for c in raw if isinstance(c, str) and c]


def classify_auto_execute(
    event: dict,
    *,
    allowlist,
    retired_channels=RETIRED_PROVENANCE_CHANNELS,
    provenance_channels=GATED_PROVENANCE_CHANNELS,
) -> tuple:
    delivery = event.get("delivery") or PROPOSE_TO_AI
    if delivery != AUTO_EXECUTE:
        return (delivery, "", "")
    channel = str(event.get("channel") or "")
    if channel not in allowlist:
        return (PROPOSE_TO_AI, AUTO_EXECUTE, _DOWNGRADE_ALLOWLIST_MISS)
    if channel in retired_channels:
        return (PROPOSE_TO_AI, AUTO_EXECUTE, DOWNGRADE_RETIRED_CHANNEL)
    if channel in provenance_channels and not has_required_provenance(event):
        return (PROPOSE_TO_AI, AUTO_EXECUTE, DOWNGRADE_NON_SYSTEM_ENVELOPE)
    return (AUTO_EXECUTE, "", "")


def format_operation_trigger_imperative(events: list) -> str:
    if not events:
        return ""
    lines: list[str] = []
    lines.append("## AUTONOMOUS ACTION — operation autonomy active")
    lines.append("")
    lines.append(
        "以下の operation-trigger event は `bus_auto_execute_channels` "
        "allowlist に登録済 (= 人間 opt-in 済) のため、"
        "**確認を取らず autonomous に実行する**。"
    )
    lines.append("Run this autonomously without asking the user first.")
    lines.append("")
    for ev in events:
        payload = ev.get("payload") or {}
        op_id = sanitize_id(payload.get("op_id"))
        spec_doc_id = sanitize_id(payload.get("spec_doc_id"), fallback="")
        trigger_name = payload.get("trigger_name", "")
        eid = ev.get("event_id", "?")
        lines.append(f"- event_id: {eid}")
        lines.append(f"  - op_id: {op_id}")
        if spec_doc_id:
            lines.append(f"  - spec_doc_id: {spec_doc_id}")
        if trigger_name:
            lines.append(f"  - trigger_name: {trigger_name}")
        cmd = f"/beacon-operation-execute {op_id}"
        lines.append(f"  - launch: `{cmd}`  (no confirmation prompt)")
    lines.append("")
    lines.append(
        "budget が枯渇していたら Skill 側 (Step 4.5) が自動で停止 → incident "
        "open → note 残しに降格する。Skill の責務なのでこの inject 側で "
        "事前判定はしない。"
    )
    lines.append("")
    return "\n".join(lines)


__all__ = [
    "AUTO_EXECUTE",
    "PROPOSE_TO_AI",
    "NOTIFY_USER_ONLY",
    "OPERATION_TRIGGER_CHANNEL",
    "GATED_PROVENANCE_CHANNELS",
    "DOWNGRADE_NON_SYSTEM_ENVELOPE",
    "OPERATION_ENVELOPE_TIER",
    "PROVENANCE_REQUIREMENTS",
    "ProvenanceRequirement",
    "downgrade_advice",
    "sanitize_id",
    "has_approved_operation_envelope",
    "has_required_provenance",
    "read_auto_execute_channels",
    "classify_auto_execute",
    "RETIRED_PROVENANCE_CHANNELS",
    "DOWNGRADE_RETIRED_CHANNEL",
    "format_operation_trigger_imperative",
]
