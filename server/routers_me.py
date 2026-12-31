from __future__ import annotations

import logging
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

import store_router as db

logger = logging.getLogger("beacon.server")

_STORE_ERRORS = (RuntimeError, ConnectionError, TimeoutError, OSError,
                 ValueError, KeyError)


class MeMachineUpsert(BaseModel):
    fingerprint: str
    hostname: Optional[str] = None
    agent: Optional[str] = None


class MeHeartbeat(BaseModel):
    project_id: str
    machine_id: str
    parent_pid: int
    cwd: Optional[str] = None
    branch: Optional[str] = None
    focus_milestone: Optional[str] = None
    agent: Optional[dict] = None


class MeProfileUpdate(BaseModel):
    display_name: str = ""


def make_router(
    require_auth: Callable,
    *,
    stamp_session_liveness: Callable[..., None],
    session_is_live: Callable[..., bool],
    is_member: Callable[[dict, str], bool],
    load_project: Optional[Callable[[str, dict], dict]] = None,
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/me/profile")
    def me_get_profile(user: dict = Depends(require_auth)):
        uid = user.get("sub")
        if not uid:
            raise HTTPException(status_code=401, detail="user has no sub claim")
        udata = db.get_user(uid) or {}
        email = (udata.get("email") or user.get("email") or "").strip()
        display_name = (udata.get("display_name") or "").strip()
        return {
            "user_id": uid,
            "email": email,
            "display_name": display_name,
        }

    @router.patch("/api/me/profile")
    def me_update_profile(body: MeProfileUpdate, user: dict = Depends(require_auth)):
        uid = user.get("sub")
        if not uid:
            raise HTTPException(status_code=401, detail="user has no sub claim")
        display_name = (body.display_name or "").strip()
        udata = db.get_user(uid)
        if not udata:
            email = (user.get("email") or "").strip()
            try:
                db.get_or_create_user(uid, email)
            except Exception:
                pass
        try:
            ok = db.update_user(uid, {"display_name": display_name})
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"profile update failed: {e}")
        if not ok:
            raise HTTPException(status_code=404, detail="user record not found")
        return {
            "status": "ok",
            "user_id": uid,
            "display_name": display_name,
        }

    @router.get("/api/me/projects")
    def me_list_projects(user: dict = Depends(require_auth)):
        uid = user.get("sub")
        if not uid:
            raise HTTPException(status_code=401, detail="user has no sub claim")
        items = db.list_projects(user_id=uid, include_archived=False)
        result = []
        for item in items:
            pid = item.get("project_id", "")
            if not pid:
                continue
            project = db.get_project(pid) or {}
            if project.get("owner") == uid:
                role = "owner"
            else:
                members = project.get("members", []) or []
                role = ""
                for m in members:
                    if m.get("user_id") == uid:
                        role = m.get("role", "member") or "member"
                        break
                if not role:
                    logger.warning(
                        "me_list_projects: project %s reached me-endpoint without "
                        "resolvable role for user %s; skipping",
                        pid, uid,
                    )
                    continue
            result.append({
                "id": pid,
                "name": item.get("name", ""),
                "role": role,
            })
        return result

    @router.get("/api/me/recap")
    def me_recap(from_: Optional[str] = Query(default=None, alias="from"),
                 to: Optional[str] = None,
                 limit: int = 0,
                 user: dict = Depends(require_auth)):
        import progress_window as _pw

        uid = user.get("sub")
        if not uid:
            raise HTTPException(status_code=401, detail="user has no sub claim")
        if load_project is None:
            raise HTTPException(status_code=501,
                                detail="recap is not wired on this server")

        window = {"from": (from_ or "").strip(), "to": (to or "").strip()}
        rows = []
        for item in db.list_projects(user_id=uid, include_archived=False) or []:
            pid = (item.get("project_id") or "").strip()
            if not pid:
                continue
            name = item.get("name", "") or pid
            try:
                data = load_project(pid, user)
            except Exception as exc:
                logger.warning("me_recap: load_project(%s) failed: %s",
                               pid, exc)
                rows.append({"project_id": pid, "name": name,
                             "error": f"{type(exc).__name__}: {exc}"})
                continue
            try:
                documents = db.list_documents(pid) or []
            except _STORE_ERRORS as exc:
                logger.warning("me_recap: list_documents(%s) failed: %s",
                               pid, exc)
                documents = None
            try:
                decisions = db.list_decision_events(pid, limit=500) or []
            except _STORE_ERRORS as exc:
                logger.warning("me_recap: list_decision_events(%s) failed: %s",
                               pid, exc)
                decisions = None
            rows.append({
                "project_id": pid, "name": name,
                "result": _pw.derive(data,
                                     from_date=window["from"],
                                     to_date=window["to"],
                                     documents=documents,
                                     decisions=decisions,
                                     evidence_limit=0),
            })

        out = _pw.aggregate(rows, from_date=window["from"], to_date=window["to"])
        out["projects_scanned"] = len(rows)
        out["source"] = "server"
        if limit and limit > 0:
            out["projects"] = out["projects"][:limit]
        return out

    @router.get("/api/me/sessions")
    def me_list_sessions(
        live_only: bool = False,
        since_minutes: int = 5,
        healthy_only: bool = False,
        machine: str = "",
        agent: str = "",
        user: dict = Depends(require_auth),
    ):
        uid = user.get("sub")
        if not uid:
            raise HTTPException(status_code=401, detail="user has no sub claim")

        import datetime
        now_dt = datetime.datetime.now(datetime.timezone.utc)

        items = db.list_projects(user_id=uid, include_archived=False)

        all_sessions: list[dict] = []
        for item in items:
            pid = item.get("project_id", "")
            if not pid:
                continue
            sessions = db.list_sessions(pid)
            pname = item.get("name", "")
            for s in sessions:
                s["project_id"] = pid
                s["project_name"] = pname
                stamp_session_liveness(s, pid, now_dt)
            all_sessions.extend(sessions)

        def _matches(s: dict) -> bool:
            actor = s.get("actor") or {}
            if machine and actor.get("machine", "") != machine:
                return False
            if agent and actor.get("agent", "") != agent:
                return False
            return True

        filtered = [s for s in all_sessions if _matches(s)] if (machine or agent) else all_sessions

        if live_only:
            cutoff = now_dt - datetime.timedelta(minutes=since_minutes)
            cutoff_iso = cutoff.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            filtered = [s for s in filtered if session_is_live(s, cutoff_iso)]

        if healthy_only:
            filtered = [s for s in filtered if s.get("live") is True]

        filtered.sort(key=lambda s: s.get("last_active", ""), reverse=True)
        return filtered

    @router.post("/api/me/machine")
    def me_upsert_machine(
        body: MeMachineUpsert, user: dict = Depends(require_auth)
    ):
        uid = user.get("sub")
        if not uid:
            raise HTTPException(status_code=401, detail="user has no sub claim")
        if not body.fingerprint:
            raise HTTPException(
                status_code=400, detail="fingerprint is required"
            )
        machine_id, minted = db.get_or_mint_machine(
            uid, body.fingerprint,
            hostname=body.hostname or body.fingerprint,
            agent=body.agent or "",
        )
        return {
            "machine_id": machine_id,
            "minted": minted,
            "fingerprint": body.fingerprint,
        }

    @router.post("/api/me/heartbeat")
    def me_heartbeat(body: MeHeartbeat, user: dict = Depends(require_auth)):
        uid = user.get("sub")
        if not uid:
            raise HTTPException(status_code=401, detail="user has no sub claim")
        if not body.project_id or not body.machine_id:
            raise HTTPException(
                status_code=400,
                detail="project_id and machine_id are required",
            )
        if not isinstance(body.parent_pid, int) or body.parent_pid <= 0:
            raise HTTPException(
                status_code=400, detail="parent_pid must be a positive integer",
            )
        project = db.get_project(body.project_id)
        if not project:
            raise HTTPException(status_code=404, detail="project not found")
        if not is_member(project, uid):
            raise HTTPException(
                status_code=403,
                detail="not a member of this project",
            )

        metadata = {}
        if body.branch:
            metadata["git"] = {"branch": body.branch}
        if body.focus_milestone:
            metadata["focus"] = {"milestone": {"id": body.focus_milestone}}
        if body.agent:
            metadata["agent"] = body.agent
        result = db.get_or_mint_session_by_tuple(
            body.project_id,
            body.machine_id,
            body.parent_pid,
            user_id=uid,
            cwd=body.cwd or "",
            metadata=metadata,
        )
        return result

    return router
