from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import _libpath
import core
import operations
import store_router as db


class AdminUserUpdate(BaseModel):
    role: str


class AdminOwnerTransfer(BaseModel):
    new_owner_id: str


def make_router(
    require_auth: Callable,
    *,
    require_admin: Callable[[dict], None],
    apply_op_and_broadcast: Callable[..., Any],
) -> APIRouter:
    for _name, _dep in (
        ("require_auth", require_auth),
        ("require_admin", require_admin),
        ("apply_op_and_broadcast", apply_op_and_broadcast),
    ):
        if not callable(_dep):
            raise TypeError(
                f"routers_admin.make_router: {_name} must be callable, "
                f"got {type(_dep).__name__} — pass a function, not a value."
            )

    router = APIRouter()

    @router.get("/api/admin/users")
    def admin_list_users(user: dict = Depends(require_auth)):
        require_admin(user)
        return db.list_users()

    @router.patch("/api/admin/users/{user_id}")
    def admin_update_user(user_id: str, body: AdminUserUpdate,
                          user: dict = Depends(require_auth)):
        require_admin(user)
        if body.role not in ("admin", "user"):
            raise HTTPException(status_code=400, detail="Role must be 'admin' or 'user'")
        if user_id == user.get("sub"):
            raise HTTPException(status_code=400, detail="Cannot change your own admin role")
        if not db.update_user(user_id, {"role": body.role}):
            raise HTTPException(status_code=404, detail=f"User '{user_id}' not found")
        return {"user_id": user_id, "role": body.role}

    @router.delete("/api/admin/users/{user_id}")
    def admin_delete_user(user_id: str, user: dict = Depends(require_auth)):
        require_admin(user)
        if user_id == user.get("sub"):
            raise HTTPException(status_code=400, detail="Cannot delete yourself")
        if not db.delete_user(user_id):
            raise HTTPException(status_code=404, detail=f"User '{user_id}' not found")
        return {"user_id": user_id, "status": "deleted"}

    @router.get("/api/admin/projects")
    def admin_list_projects(user: dict = Depends(require_auth)):
        require_admin(user)
        return db.list_all_projects()

    @router.get("/api/admin/projects/ownerless")
    def admin_list_ownerless_projects(user: dict = Depends(require_auth)):
        require_admin(user)
        rows = []
        for p in db.list_all_projects():
            if p.get("owner"):
                continue
            pid = p.get("project_id", "")
            full = db.get_project(pid) or {} if pid else {}
            rows.append({
                "project_id": pid,
                "name": p.get("name", "") or full.get("name", ""),
                "objective": (full.get("objective") or "")[:200],
                "archived": bool(full.get("archived", False)),
                "member_count": p.get("member_count", 0),
                "milestone_count": p.get("milestone_count", 0),
                "target_count": p.get("target_count"),
                "updated_at": p.get("updated_at", ""),
            })
        return {"count": len(rows), "projects": rows}

    @router.delete("/api/admin/projects/{project_id}")
    def admin_delete_project(project_id: str, user: dict = Depends(require_auth)):
        require_admin(user)
        if not db.delete_project(project_id):
            raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
        return {"project_id": project_id, "status": "deleted"}

    @router.post("/api/admin/trash/sweep")
    def admin_trash_sweep(days: int = 30,
                          dry_run: bool = False,
                          user: dict = Depends(require_auth)):
        require_admin(user)
        days = max(1, days)
        summary = {
            "days": days,
            "dry_run": dry_run,
            "projects_scanned": 0,
            "ms_purged": 0,
            "task_purged": 0,
            "doc_purged": 0,
            "projects": [],
        }
        for proj in db.list_all_projects():
            pid = proj["project_id"]
            summary["projects_scanned"] += 1
            if dry_run:
                try:
                    data_now = operations.load_project_consistent(pid)
                except LookupError:
                    data_now = {}
                per_proj_result = core.sweep_trashed_in_project(
                    data_now, days=days, apply=False,
                )
            else:
                def _sweep_op(data, _days=days):
                    result = core.sweep_trashed_in_project(
                        data, days=_days, apply=True,
                    )
                    return data, result
                per_proj_result = apply_op_and_broadcast(
                    pid, _sweep_op,
                    op_name="trash.sweep",
                    actor="system",
                    reason=f"{days}d auto-purge",
                )
            doc_purged = db.sweep_trashed_documents(pid, days=days, dry_run=dry_run)
            ms_ids = per_proj_result.get("ms_purged_ids", [])
            task_ids = per_proj_result.get("task_purged_ids", [])
            summary["ms_purged"] += len(ms_ids)
            summary["task_purged"] += len(task_ids)
            summary["doc_purged"] += len(doc_purged)
            if ms_ids or task_ids or doc_purged:
                if not dry_run:
                    db.append_changelog(pid, {
                        "op": "trash.sweep.detail",
                        "actor": "system",
                        "reason": f"{days}d auto-purge",
                        "project_id": pid,
                        "payload": {
                            "days": days,
                            "milestone_ids": ms_ids,
                            "task_ids": task_ids,
                            "doc_ids": doc_purged,
                        },
                    })
                summary["projects"].append({
                    "project_id": pid,
                    "ms_purged": ms_ids,
                    "task_purged": task_ids,
                    "doc_purged": doc_purged,
                })
        return summary

    @router.patch("/api/admin/projects/{project_id}/owner")
    def admin_transfer_owner(project_id: str, body: AdminOwnerTransfer,
                             user: dict = Depends(require_auth)):
        require_admin(user)
        new_owner = db.get_user(body.new_owner_id)
        if new_owner is None:
            raise HTTPException(
                status_code=404, detail=f"User '{body.new_owner_id}' not found"
            )

        def op(data: dict):
            data["owner"] = body.new_owner_id
            data["members"] = [
                m for m in data.get("members", []) if m.get("user_id") != body.new_owner_id
            ]
            return data, {
                "project_id": project_id,
                "new_owner": body.new_owner_id,
                "email": new_owner.get("email", ""),
            }

        return apply_op_and_broadcast(
            project_id, op, op_name="admin.transfer_owner", actor=user.get("sub", ""),
        )

    @router.get("/api/admin/me")
    def admin_check(user: dict = Depends(require_auth)):
        user_data = db.get_user(user.get("sub", ""))
        is_admin = user_data.get("role") == "admin" if user_data else False
        return {"is_admin": is_admin}

    return router
