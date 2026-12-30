from __future__ import annotations

import deliverable_capture as _dc


def _record_completion_decision(target: dict, verdict: str, reason: str) -> None:
    from commands_shared import (best_effort_completion_decision,
                                 record_completion_decision, _is_cloud_mode,
                                 _get_api_client, decided_by_for_gate)
    tid = ((target or {}).get("id") or "").strip()
    with best_effort_completion_decision(tid, verdict):
        if not _is_cloud_mode():
            return
        if not tid:
            return
        client, config = _get_api_client()
        project_id = config.get("project_id", "")
        if not project_id:
            return
        record_completion_decision(client, project_id, {
            "kind": "completion-verdict",
            "decision": (verdict or "done"),
            "rationale": (reason or None),
            "decided_by": decided_by_for_gate(),
            "evidence": [],
            "related": {"target_id": tid},
        }, target_id=tid, verdict=(verdict or "done"))


def on_target_completion(data: dict, target: dict, *, verdict: str = "done",
                         reason: str = "", at: str | None = None,
                         actor: str | None = None) -> None:
    _dc.capture_target_completion(data, target, reason=reason, at=at, actor=actor)
    _record_completion_decision(target, verdict, reason)
