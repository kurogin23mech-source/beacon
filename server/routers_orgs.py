from __future__ import annotations

from typing import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import _libpath
import org as org_mod
import store_router as db


class OrgCreate(BaseModel):
    name: str


class OrgMemberAdd(BaseModel):
    email: str
    role: str = "member"


def make_router(
    require_auth: Callable,
    *,
    is_auth_enabled: Callable[[], bool],
    load_org_for_member: Callable[[str, dict], dict],
) -> APIRouter:
    for _name, _dep in (
        ("require_auth", require_auth),
        ("is_auth_enabled", is_auth_enabled),
        ("load_org_for_member", load_org_for_member),
    ):
        if not callable(_dep):
            raise TypeError(
                f"routers_orgs.make_router: {_name} must be callable, "
                f"got {type(_dep).__name__} — pass a function "
                f"(e.g. is_auth_enabled=lambda: _auth_enabled), not a value."
            )

    router = APIRouter()

    @router.post("/api/orgs")
    def create_org_endpoint(body: OrgCreate, user: dict = Depends(require_auth)):
        import datetime
        if not body.name or not body.name.strip():
            raise HTTPException(status_code=400, detail="org name is required")
        creator = user.get("sub", "")
        if not creator:
            raise HTTPException(
                status_code=400,
                detail="creating an org requires an authenticated user "
                       "(auth 無効モードでは org を作成できません)",
            )
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        doc = org_mod.new_org(
            body.name,
            creator_user_id=creator,
            creator_email=user.get("email", ""),
            now=now,
        )
        db.save_org(doc["org_id"], doc)
        return doc

    @router.get("/api/orgs")
    def list_orgs_endpoint(user: dict = Depends(require_auth)):
        user_filter = user.get("sub") if is_auth_enabled() else None
        return db.list_orgs_for_user(user_filter)

    @router.get("/api/orgs/{org_id}")
    def get_org_endpoint(org_id: str, user: dict = Depends(require_auth)):
        doc = db.get_org(org_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="org not found")
        if is_auth_enabled() and not org_mod.is_org_member(doc, user.get("sub", "")):
            raise HTTPException(status_code=404, detail="org not found")
        return doc

    @router.post("/api/orgs/{org_id}/members")
    def add_org_member_endpoint(org_id: str, body: OrgMemberAdd,
                                user: dict = Depends(require_auth)):
        import datetime
        org = load_org_for_member(org_id, user)
        email = (body.email or "").strip()
        if not email:
            raise HTTPException(status_code=400, detail="email is required")
        if "@" not in email:
            raise HTTPException(
                status_code=400,
                detail="add-member takes an email address, not a user-id")
        try:
            org_mod.validate_invitable_role(body.role)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        found = db.find_user_by_email(email)
        if not found:
            raise HTTPException(
                status_code=404,
                detail=f"no Beacon user for email '{email}' "
                       "(先に相手がサインアップする必要があります)")
        invitee_uid, _ = found
        if org_mod.is_org_member(org, invitee_uid):
            raise HTTPException(
                status_code=409,
                detail=f"{email} is already a member "
                       "(role の変更は add-member ではなく別操作で行います)")
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        org_mod.add_org_member(org, invitee_uid, role=body.role, email=email,
                               added_by=user.get("sub", ""), now=now)
        db.save_org(org["org_id"], org)
        return org

    @router.delete("/api/orgs/{org_id}/members/{target}")
    def remove_org_member_endpoint(org_id: str, target: str,
                                   user: dict = Depends(require_auth)):
        org = load_org_for_member(org_id, user)
        if is_auth_enabled() and not org_mod.is_destructive_allowed(org, user.get("sub", "")):
            raise HTTPException(
                status_code=403,
                detail="removing an org member requires owner")
        member = org_mod.find_org_member(org, target)
        if not member:
            raise HTTPException(status_code=404,
                                detail=f"org member '{target}' not found")
        try:
            org_mod.remove_org_member(org, member.get("user_id"))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        db.save_org(org["org_id"], org)
        return org

    @router.delete("/api/orgs/{org_id}")
    def delete_org_endpoint(org_id: str, user: dict = Depends(require_auth)):
        org = load_org_for_member(org_id, user)
        if is_auth_enabled() and not org_mod.is_destructive_allowed(org, user.get("sub", "")):
            raise HTTPException(status_code=403,
                                detail="deleting an org requires owner")
        try:
            org_mod.assert_org_deletable(org)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        db.delete_org(org_id)
        return {"org_id": org_id, "deleted": True}

    @router.get("/api/orgs/{org_id}/overview")
    def org_overview_endpoint(org_id: str, user: dict = Depends(require_auth)):
        org = load_org_for_member(org_id, user)
        uid = user.get("sub", "")
        projects_out = []
        for summ in (db.list_projects(uid) or []):
            qid = summ.get("project_id") or summ.get("id")
            if not qid:
                continue
            q = db.get_project(qid)
            if not q or org_mod.project_org_id(q) != org_id:
                continue
            rows, seen = [], set()
            owner_id = q.get("owner")
            if owner_id:
                rows.append({"user_id": owner_id, "role": "owner"})
                seen.add(owner_id)
            for m in (q.get("members") or []):
                mid = m.get("user_id")
                if not mid or mid in seen:
                    continue
                seen.add(mid)
                rows.append({"user_id": mid, "role": m.get("role", "viewer")})
            guest_ids = org_mod.external_guest_user_ids(org, [r["user_id"] for r in rows])
            for r in rows:
                r["external_guest"] = r["user_id"] in guest_ids
            projects_out.append({"project_id": qid, "name": q.get("name", ""),
                                 "members": rows})
        return {"org_id": org_id, "name": org.get("name", ""),
                "projects": projects_out}

    return router
