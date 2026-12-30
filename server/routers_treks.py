from __future__ import annotations

import json as _json
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

import store_router as db

_DEFAULT_MIGRATION_PHASE = "pre-A"
_VALID_MIGRATION_PHASES = ("pre-A", "A", "B", "C")
_MIGRATION_PHASE_META_KEY = "migration_phase"


def _get_migration_phase(trek_doc: dict) -> str:
    meta = trek_doc.get("meta") or {}
    phase = meta.get(_MIGRATION_PHASE_META_KEY) or _DEFAULT_MIGRATION_PHASE
    if phase not in _VALID_MIGRATION_PHASES:
        return _DEFAULT_MIGRATION_PHASE
    return phase


def _is_session_id_keyed(trek_doc: dict) -> bool:
    return _get_migration_phase(trek_doc) in ("A", "B", "C")


def _find_member(trek_doc: dict, *, user_id: str = "",
                 session_id: str = "") -> Optional[dict]:
    members = trek_doc.get("members") or []
    if session_id:
        for m in members:
            if m.get("session_id") == session_id:
                return m
        return None
    if not user_id:
        return None
    for m in members:
        if m.get("user_id") == user_id:
            return m
    return None


def make_router(
    require_auth: Callable,
    *,
    _require_admin: Callable,
    is_auth_enabled: Callable[[], bool],
) -> APIRouter:
    for _name, _dep in (
        ("require_auth", require_auth),
        ("_require_admin", _require_admin),
        ("is_auth_enabled", is_auth_enabled),
    ):
        if not callable(_dep):
            raise TypeError(
                f"routers_treks.make_router: {_name} must be callable, "
                f"got {type(_dep).__name__} — pass a function, not a value."
            )

    router = APIRouter()

    def _trek_find_member_dual(
        t: dict, *, user_id: str, session_id: str = "",
    ) -> Optional[dict]:
        if session_id and _is_session_id_keyed(t):
            m = _find_member(t, session_id=session_id)
            if m is not None:
                return m
        return _find_member(t, user_id=user_id)

    def _load_trek_for_read(
        trek_id: str, user: dict, request: "Request | None" = None,
    ) -> dict:
        t = db.get_trek(trek_id)
        if t is None:
            raise HTTPException(status_code=404,
                                detail=f"Trek '{trek_id}' not found")
        if not is_auth_enabled():
            return t
        uid = user.get("sub", "")
        creator_uid = (t.get("creator_actor") or {}).get("user_id", "")
        if creator_uid == uid:
            return t
        caller_sid = ""
        if request is not None:
            caller_sid = request.headers.get("X-Beacon-Session", "") or ""
        if _trek_find_member_dual(t, user_id=uid,
                                  session_id=caller_sid) is not None:
            return t
        raise HTTPException(status_code=403,
                            detail="Not a member of this trek")

    @router.get("/api/treks")
    def list_treks_endpoint(
        status: Optional[str] = None,
        include_archived: bool = False,
        all_actors: bool = False,
        user: dict = Depends(require_auth),
    ):
        if all_actors:
            _require_admin(user)
            actor_filter = None
        else:
            actor_filter = user.get("sub") if is_auth_enabled() else None
        return db.list_treks(
            actor_id=actor_filter,
            status=status,
            include_archived=include_archived,
        )

    @router.get("/api/treks/{trek_id}")
    def get_trek_endpoint(trek_id: str, user: dict = Depends(require_auth)):
        return _load_trek_for_read(trek_id, user)

    @router.get("/api/treks/{trek_id}/logs.jsonl")
    def trek_logs_jsonl_endpoint(trek_id: str, request: Request,
                                 since: str = "",
                                 user: dict = Depends(require_auth)):
        _load_trek_for_read(trek_id, user, request)
        rows = db.list_trek_logs(trek_id, limit=10000, since=since or "")

        def _generator():
            for row in rows:
                try:
                    yield _json.dumps(row, ensure_ascii=False) + "\n"
                except Exception:
                    continue

        return StreamingResponse(_generator(),
                                 media_type="application/x-ndjson")

    return router
