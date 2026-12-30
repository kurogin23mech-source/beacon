#!/usr/bin/env python3
from __future__ import annotations

from typing import Callable, Optional

GATE_JUDGEMENT_KIND = "gate-judgement"

_staged: list = []

_STAGE_LIMIT = 64
_overflow_disclosed = False


def stage(payload: dict, *, verify: Optional[Callable[[dict], bool]]) -> dict:
    if not isinstance(payload, dict):
        raise TypeError("decision payload must be a dict")
    if not (payload.get("kind") or "").strip():
        raise ValueError("decision payload requires a non-empty 'kind'")
    if not (payload.get("decision") or "").strip():
        raise ValueError("decision payload requires a non-empty 'decision'")
    _staged.append((dict(payload), verify))
    _warn_if_never_flushed()
    return payload


def _warn_if_never_flushed() -> None:
    global _overflow_disclosed
    if len(_staged) <= _STAGE_LIMIT:
        return
    dropped = len(_staged) - _STAGE_LIMIT
    del _staged[:dropped]
    if _overflow_disclosed:
        return
    _overflow_disclosed = True
    import sys
    print(f"[beacon] warning: 判断記録の待ち行列が上限 {_STAGE_LIMIT} 件を超えました "
          f"— この実行経路は decision を積んでいますが flush していません "
          f"(flush は commands_shared.save_project が行います)。古い {dropped} 件を "
          f"捨てました。server のように別の保存経路を持つ呼び出し元は、積まずに "
          f"自分の seam で記録してください。", file=sys.stderr)


def staged() -> tuple:
    return tuple(_staged)


def discard() -> int:
    global _overflow_disclosed
    n = len(_staged)
    _staged.clear()
    _overflow_disclosed = False
    return n


def decided_by_for_actor(actor: str) -> str:
    a = (actor or "").strip().lower()
    if not (a == "human" or a.startswith("human:")):
        return "autonomous-AI"
    try:
        from commands_shared import decided_by_for_gate
    except Exception:
        return "AI-proposed-human-chose"
    return decided_by_for_gate()


def flush(data: dict) -> int:
    pending = list(_staged)
    _staged.clear()
    if not pending:
        return 0

    survivors = []
    for payload, verify in pending:
        if verify is None:
            survivors.append(payload)
            continue
        try:
            if verify(data):
                survivors.append(payload)
        except Exception:
            continue
    if not survivors:
        return 0

    try:
        from commands_shared import (best_effort_decision_write, _is_cloud_mode,
                                     _get_api_client)
    except Exception:
        return 0
    if not _is_cloud_mode():
        return 0

    written = 0
    for payload in survivors:
        _rel = payload.get("related") or {}
        _ref = next((f"{k}={_rel[k]}" for k in sorted(_rel) if _rel.get(k)), "ref=?")
        label = (f"{payload.get('kind')} for {_ref} "
                 f"decision={payload.get('decision')}")
        with best_effort_decision_write(
                label,
                recovery_hint="the state change itself is committed — do not re-apply"):
            client, config = _get_api_client()
            project_id = config.get("project_id", "")
            if not project_id:
                continue
            client.record_decision(project_id, payload)
            written += 1
    return written
