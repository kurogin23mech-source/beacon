from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Callable, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import store_router as db
import bus_liveness
import _libpath
import core
import inspect
import occupation
import target_engine as te
import root_target

_WORK_ITEM_RESERVED_KWARGS = frozenset(
    n for n, p in inspect.signature(occupation.add_work_item).parameters.items()
    if p.kind is inspect.Parameter.KEYWORD_ONLY)
import machine_key as machine_key_mod
import operation_period
import operations

import envelope as envelope_mod
import work_model
import deliverable_capture
import deliverable_resolve
import sales_entities
import master_adapter
import approved_actions as approved_actions_mod
import disclosure as disclosure_mod
import master_binding
import master_projection
import org as org_mod
import phantom_done_evidence as phantom_done_mod
import invitations as invitations_mod
import datetime
import decision_event as decision_event_mod
import idempotency as _idem

_audit_logger = logging.getLogger("beacon.audit")


class ProjectCreate(BaseModel):
    name: str
    objective: str = ""

class MachineKeyIssueBody(BaseModel):
    label: str = ""

class MachineRunRecordBody(BaseModel):
    batch: str
    status: Literal["ok", "warning", "error"]
    description: str = ""
    date: str = ""

class MachineIncidentBody(BaseModel):
    title: str
    description: str = ""
    priority: Literal[
        "highest", "high", "medium", "middle", "low", "lowest", ""
    ] = ""
    opened_at: str = ""

class MilestoneCreate(BaseModel):
    title: str
    target_date: str = ""
    description: str = ""
    priority: str = ""
    objective: str = ""
    acceptance_criteria: str = ""


class TargetCreate(BaseModel):
    kind: str
    label: str
    fields: Dict[str, Any] = {}


class WorkItemCreate(BaseModel):
    description: str
    status: str = ""
    extra: Dict[str, Any] = {}

class MilestoneUpdate(BaseModel):
    title: str = ""
    progress: str = ""
    target_date: str = ""
    status: str = ""
    description: str = ""
    priority: Optional[str] = None
    objective: str = ""
    acceptance_criteria: str = ""

class EntryCreate(BaseModel):
    description: str
    type: str = "task"
    date: str = ""
    detail: str = ""
    priority: str = ""

class EntryUpdate(BaseModel):
    description: str = ""
    status: str = ""
    detail: str = ""
    date: str = ""
    priority: Optional[str] = None

class LogCommit(BaseModel):
    hash: str
    message: str
    date: str
    summary: str = ""
    ms_id: str = ""
    progress: str = ""

class SummaryUpdate(BaseModel):
    text: str

class DecisionRecordBody(BaseModel):
    kind: str
    decision: str
    context: str = ""
    rationale: Optional[str] = None
    decided_by: Optional[str] = None
    evidence: Optional[list] = None
    options: Optional[list] = None
    related: Optional[dict] = None

class OperationApproveRequest(BaseModel):
    spec_doc_id: str
    ttl_seconds: int = 30 * 365 * 86400

class OperationRevokeRequest(BaseModel):
    reason: str = "manual revoke"

class OperationFireClaimRequest(BaseModel):
    session_id: str = ""

class DocumentSave(BaseModel):
    title: str
    content: str
    scope: Optional[str] = None

class DeleteRequest(BaseModel):
    reason: str = ""
    acknowledge: bool = False

class ActiveClaimSave(BaseModel):
    payload: dict

class PurgeRequest(BaseModel):
    reason: str
    index: Optional[int] = None


def _master_linking_enabled() -> bool:
    return os.environ.get("BEACON_MASTER_LINKING_ENABLED", "").strip().lower() in (
        "1", "true", "yes", "on")

def _link_body_accounts_to_master(body: dict) -> None:
    if not _master_linking_enabled():
        return
    try:
        binding = master_binding.resolve_master_binding(body)
        system = binding.get("system", "")
        org_id = binding.get("org_id", "")
        if system != master_binding.BEACON_DEFAULT_SYSTEM or not org_id:
            return
        adapter = master_adapter.get_master_adapter()
        result = master_projection.link_project_accounts(
            body, adapter, org_id=org_id, now=core._now_iso(), system=system)
        if result.get("skipped"):
            logging.getLogger(__name__).info(
                "master linking skipped entries=%s", result["skipped"])
    except Exception as exc:
        logging.getLogger(__name__).warning("master linking failed: %s", exc)


def _require_decided_by(value: str) -> str:
    if value in decision_event_mod.DECIDED_BY:
        return value
    raise HTTPException(
        status_code=400,
        detail=(f"unknown decided_by: {value!r} "
                f"(allowed: {sorted(decision_event_mod.DECIDED_BY)})"),
    )


def _check_phantom_done_evidence(
    project_id: str,
    entry_id: str,
    user: dict,
    request: Optional[Request] = None,
) -> Optional[dict]:
    if os.environ.get("BEACON_PHANTOM_DONE_GATE", "1") == "0":
        return None
    try:
        data = operations.load_project_consistent(project_id)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    found = core.find_entry(data, entry_id)
    if not found:
        return None
    _, _, entry, _ = found
    recent_commits = phantom_done_mod.collect_recent_commits(data)
    assessment = phantom_done_mod.evaluate_done_evidence(entry, recent_commits)
    if assessment.get("has_evidence"):
        return assessment
    sid = ""
    if request is not None:
        try:
            sid = request.headers.get("X-Beacon-Session", "") or ""
        except Exception:
            sid = ""
    uid = ""
    if isinstance(user, dict):
        uid = user.get("sub") or user.get("email") or ""
    log_record = {
        "evt": "task.done.phantom_done_warning",
        "severity": "WARNING",
        "phantom_done_warning": True,
        "task_id": entry_id,
        "project_id": project_id,
        "user_id": uid,
        "session_id": sid,
        "task_description": (entry.get("description") or "")[:200],
        "task_keywords_sample": assessment.get("task_keywords", [])[:20],
        "commit_window": assessment.get("window", 0),
        "threshold": assessment.get("threshold"),
        "match_type": assessment.get("match_type", "none"),
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    try:
        _audit_logger.warning(json.dumps(log_record, ensure_ascii=False))
    except Exception:
        pass
    return assessment

def _spec_doc_for_op(project_id: str, op_id: str, spec_doc_id: str) -> dict:
    doc = db.get_document(project_id, spec_doc_id)
    if not doc:
        raise HTTPException(
            status_code=404, detail=f"SPEC doc not found: {spec_doc_id}"
        )
    content = doc.get("content", "") or ""
    declared_scope = db._extract_frontmatter_field(content, "scope")
    if declared_scope != "spec":
        raise HTTPException(
            status_code=400,
            detail=(f"doc {spec_doc_id} has scope={declared_scope!r}, "
                    f"expected 'spec'"),
        )
    declared_op = db._extract_frontmatter_field(content, "operation")
    if declared_op != op_id:
        raise HTTPException(
            status_code=400,
            detail=(f"SPEC doc {spec_doc_id} is bound to operation "
                    f"{declared_op!r}, not {op_id!r}"),
        )
    return doc

def _resolve_sales_funnels(data: dict, enriched: dict) -> dict:
    enriched.update(sales_entities.payload_funnels(data))
    return enriched


def _enrich_project(data: dict) -> dict:
    enriched = {**data}
    milestones = []
    for ms in data.get("milestones", []):
        entries = ms.get("entries", [])
        total, done = core.count_task_status(entries)
        milestones.append({
            **ms,
            "entries": core.entries_to_json(entries),
            "total_tasks": total,
            "done_tasks": done,
        })
    enriched["milestones"] = milestones
    enriched["targets"] = occupation.project_targets(data)
    enriched["root"] = root_target.project_as_root_target(data)
    return _resolve_sales_funnels(data, enriched)

def _enrich_project_slim(data: dict) -> dict:
    enriched = {**data}
    for tab_scoped in ("pushes", "deployments", "worktree_sessions"):
        enriched.pop(tab_scoped, None)
    milestones = []
    for ms in data.get("milestones", []):
        entries = ms.get("entries", [])
        total, done = core.count_task_status(entries)
        slim_ms = {k: v for k, v in ms.items() if k != "entries"}
        slim_ms["total_tasks"] = total
        slim_ms["done_tasks"] = done
        milestones.append(slim_ms)
    enriched["milestones"] = milestones
    enriched["root"] = root_target.project_as_root_target(data)
    return _resolve_sales_funnels(data, enriched)

def _build_document_change_payload(project_id: str, doc_id: str, op: str,
                                   fallback_title: str = "",
                                   fallback_scope: str | None = None) -> dict:
    saved = db.get_document(project_id, doc_id) or {}
    scope = saved.get("scope") or fallback_scope or "memo"
    payload = {
        "op": op,
        "doc_id": doc_id,
        "title": saved.get("title", fallback_title),
        "scope": scope,
        "updated_at": saved.get("updated_at", ""),
    }
    milestone = saved.get("milestone")
    if milestone:
        payload["milestone"] = milestone
    return payload


class EnvelopeIssueRequest(BaseModel):
    tier: str
    actions_authorized: list[str] = []
    scope: Optional[str] = None
    data_class: str = "free"
    conversation_id: Optional[str] = None
    in_reply_to: Optional[str] = None
    chain_depth: int = 0
    ttl_seconds: int = 3600
    recipient_confirmed: Optional[dict] = None


class CheckTaskAddRequest(BaseModel):
    envelope: dict
    target_ms: str
    payload: dict = {}


class DMRespondBody(BaseModel):
    decision: str
    context: str = ""
    rationale: str = ""


class BusCursorAdvance(BaseModel):
    last_seen_at: str


class BusEventReceiptAck(BaseModel):
    stage: str
    recipient_session_id: str


_RECEIPT_STAGES = ("delivered", "opened")

_UNREAD_SCAN_CAP = int(os.environ.get("BEACON_BUS_UNREAD_SCAN_CAP", "2000") or "2000")
_UNREAD_FRONTIER_HEADER = "X-Bus-Unread-Frontier"


def _walk_unread_events(list_events, addressed, *, project_id, since, channel,
                        raw_limit, limit, scan_cap=_UNREAD_SCAN_CAP):
    collected: list = []
    scan_since = since
    frontier = since
    scanned = 0
    while scanned < scan_cap:
        batch = list_events(project_id, since=scan_since, channel=channel,
                            limit=raw_limit)
        if not batch:
            break
        scanned += len(batch)
        for e in batch:
            created = e.get("created_at", "")
            if created and created > frontier:
                frontier = created
            if addressed(e):
                collected.append(e)
        if limit and len(collected) >= limit:
            break
        last_created = batch[-1].get("created_at", "")
        if not last_created or last_created == scan_since:
            break
        scan_since = last_created
        if len(batch) < raw_limit:
            break
    if limit:
        collected = collected[:limit]
    return collected, frontier


def _get_envelope_nonce_store():
    global _envelope_nonce_store_singleton
    try:
        return _envelope_nonce_store_singleton
    except NameError:
        _envelope_nonce_store_singleton = envelope_mod.InMemoryNonceStore()
        return _envelope_nonce_store_singleton


def _get_envelope_parent_lookup():
    return envelope_mod.FunctionParentLookup(lambda _pid, _eid: None)


def make_router(
    require_auth: Callable,
    *,
    _load: Callable,
    _load_meta_only: Callable,
    _require_project_role: Callable,
    _require_write: Callable,
    _require_owner: Callable,
    _apply_op_and_broadcast: Callable,
    _resolve_author: Callable,
    _save: Callable,
    _broadcast_project_after_write: Callable,
    _broadcast_document_change: Callable,
    require_envelope_for_action: Callable,
    is_auth_enabled: Callable[[], bool],
) -> APIRouter:
    for _name, _dep in (
        ("require_auth", require_auth), ("_load", _load),
        ("_load_meta_only", _load_meta_only),
        ("_require_project_role", _require_project_role),
        ("_require_write", _require_write), ("_require_owner", _require_owner),
        ("_apply_op_and_broadcast", _apply_op_and_broadcast),
        ("_resolve_author", _resolve_author), ("_save", _save),
        ("_broadcast_project_after_write", _broadcast_project_after_write),
        ("_broadcast_document_change", _broadcast_document_change),
        ("require_envelope_for_action", require_envelope_for_action),
        ("is_auth_enabled", is_auth_enabled),
    ):
        if not callable(_dep):
            raise TypeError(
                f"routers_projects.make_router: {_name} must be callable, "
                f"got {type(_dep).__name__} — pass a function, not a value."
            )

    router = APIRouter()

    @router.get("/api/projects/{project_id}/version")
    def get_project_version(project_id: str, user: dict = Depends(require_auth)):
        if user.get("is_admin"):
            try:
                data = operations.load_project_consistent(project_id)
            except LookupError:
                raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
        else:
            data, _role = _require_project_role(project_id, user)

        pushes = data.get("pushes") or []
        sortable = []
        for p in pushes:
            if not isinstance(p, dict):
                continue
            sortable.append((p.get("pushed_at", "") or "", p))
        sortable.sort(key=lambda x: x[0], reverse=True)

        latest_semver = ""
        latest_at = ""
        commits_since = 0
        for _, p in sortable:
            meta = p.get("meta") or {}
            sem = p.get("semver") or meta.get("semver") or ""
            if sem and not latest_semver:
                latest_semver = sem
                latest_at = p.get("pushed_at", "")
                break
            commits_since += p.get("commit_count", 0) or 0

        return {
            "latest_pushed_semver": latest_semver,
            "latest_pushed_at": latest_at,
            "commits_since_release": commits_since,
            "total_pushes": len(pushes),
            "tag": latest_semver,
        }

    @router.get("/api/projects")
    def list_projects(include_archived: bool = False, user: dict = Depends(require_auth)):
        return db.list_projects(user_id=user.get("sub"), include_archived=include_archived)

    @router.post("/api/projects/{project_id}/archive")
    def archive_project(
        project_id: str,
        user: dict = Depends(require_auth),
        _envelope: dict = Depends(require_envelope_for_action("project.archive")),
    ):
        _require_project_role(project_id, user, allowed=("owner",))
        def op(data: dict):
            data["archived"] = True
            return data, {"status": "archived", "project_id": project_id}
        return _apply_op_and_broadcast(
            project_id, op, op_name="project.archive", actor=user.get("sub", ""),
        )

    @router.post("/api/projects/{project_id}/unarchive")
    def unarchive_project(project_id: str, user: dict = Depends(require_auth)):
        _require_project_role(project_id, user, allowed=("owner",))
        def op(data: dict):
            data["archived"] = False
            return data, {"status": "unarchived", "project_id": project_id}
        return _apply_op_and_broadcast(
            project_id, op, op_name="project.unarchive", actor=user.get("sub", ""),
        )

    @router.post("/api/projects/{project_id}/migrate-to-v2")
    def migrate_project_to_v2(
        project_id: str,
        user: dict = Depends(require_auth),
        _envelope: dict = Depends(
            require_envelope_for_action("project.migrate.v2")
        ),
    ):
        _require_project_role(project_id, user, allowed=("owner",))

        try:
            result = operations.migrate_v1_to_v2(project_id)
        except LookupError:
            raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
        except RuntimeError as e:
            raise HTTPException(status_code=500, detail=str(e))

        return result

    @router.post("/api/projects/{project_id}")
    def create_project(project_id: str, body: ProjectCreate,
                       user: dict = Depends(require_auth)):
        existing = db.get_project(project_id)
        if existing is not None:
            raise HTTPException(status_code=409, detail=f"Project '{project_id}' already exists")
        owner_sub = user.get("sub")
        if not owner_sub:
            raise HTTPException(status_code=401, detail="Authenticated user has no sub claim")
        data = {
            "name": body.name,
            "objective": body.objective,
            "milestones": [],
            "owner": owner_sub,
            "members": [],
            "schema_version": (
                operations.SCHEMA_V2_BETA
                if os.environ.get("BEACON_STORE_BACKEND", "firestore").lower() == "firestore"
                else 1
            ),
        }
        _save(project_id, data)
        return {"status": "created", "project_id": project_id}

    @router.get("/api/projects/{project_id}")
    def get_project(project_id: str, slim: bool = False,
                    user: dict = Depends(require_auth)):
        raw = _load(project_id, user)
        return _enrich_project_slim(raw) if slim else _enrich_project(raw)

    @router.get("/api/projects/{project_id}/disclosed-accounts")
    def get_disclosed_accounts(project_id: str, user: dict = Depends(require_auth)):
        p_data = _load_meta_only(project_id, user)
        lens_org = org_mod.project_org_id(p_data)
        uid = user.get("sub", "")
        adapter = master_adapter.get_master_adapter()
        disclosed: list[dict] = []
        for summ in (db.list_projects(uid) or []):
            qid = summ.get("project_id") or summ.get("id")
            if not qid or qid == project_id:
                continue
            q = db.get_project(qid)
            if not q or org_mod.project_org_id(q) != lens_org:
                continue
            for acc in q.get("accounts", []) or []:
                if disclosure_mod.can_disclose(acc, {project_id}):
                    disclosed.append(master_projection.account_read_view(acc, adapter, {
                        "home_project_id": qid,
                        "home_project_name": q.get("name", ""),
                    }))
        return {"project_id": project_id, "disclosed_accounts": disclosed}

    @router.get("/api/projects/{project_id}/milestones/{milestone_id}/entries")
    def get_milestone_entries(project_id: str, milestone_id: str,
                              user: dict = Depends(require_auth)):
        raw = _load(project_id, user)
        for ms in raw.get("milestones", []):
            if ms.get("id") == milestone_id:
                entries = ms.get("entries", [])
                return {
                    "milestone_id": milestone_id,
                    "entries": core.entries_to_json(entries),
                }
        raise HTTPException(status_code=404, detail="milestone not found")

    @router.get("/api/projects/{project_id}/pushes")
    def get_project_pushes(project_id: str, user: dict = Depends(require_auth)):
        raw = _load(project_id, user)
        return {"pushes": raw.get("pushes", [])}

    @router.get("/api/projects/{project_id}/deployments")
    def get_project_deployments(project_id: str, user: dict = Depends(require_auth)):
        raw = _load(project_id, user)
        return {"deployments": raw.get("deployments", [])}

    @router.get("/api/projects/{project_id}/worktree-sessions")
    def get_project_worktree_sessions(project_id: str,
                                      user: dict = Depends(require_auth)):
        raw = _load(project_id, user)
        return {"worktree_sessions": raw.get("worktree_sessions", [])}

    @router.put("/api/projects/{project_id}")
    def put_project(project_id: str, body: dict,
                    user: dict = Depends(require_auth)):
        try:
            core.validate_project(body)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if not body.get("owner") and is_auth_enabled():
            body["owner"] = user.get("sub", "")
        _link_body_accounts_to_master(body)
        operations.replace_project(
            project_id, body,
            actor=user.get("sub", ""),
            reason="PUT /api/projects (whole-document replace)",
        )
        _broadcast_project_after_write(project_id)
        return {"status": "ok", "project_id": project_id}

    @router.post("/api/projects/{project_id}/milestones")
    def create_milestone(project_id: str, body: MilestoneCreate,
                         user: dict = Depends(require_auth)):
        author = _resolve_author(user)

        def op(data: dict):
            _require_write(data, user)
            try:
                ms_id = core.milestone_add(
                    data, body.title, body.target_date,
                    description=body.description,
                    priority=body.priority,
                    objective=body.objective,
                    acceptance_criteria=body.acceptance_criteria,
                    author=author,
                )
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            return data, {"ms_id": ms_id, "title": body.title}
        return _apply_op_and_broadcast(
            project_id, op, op_name="milestone.create", actor=user.get("sub", ""),
        )

    @router.post("/api/projects/{project_id}/targets")
    def create_target_generic(project_id: str, body: TargetCreate,
                              user: dict = Depends(require_auth)):
        actor = user.get("sub", "")

        def op(data: dict):
            _require_write(data, user)
            import target_state as _tstate
            if body.kind in _tstate.BUILTIN_TARGET_CLASSES:
                _coll = _tstate.BUILTIN_TARGET_CLASSES[body.kind].get(
                    "collection", f"{body.kind}s")
                raise HTTPException(
                    status_code=400,
                    detail=(f"target-class {body.kind!r} is a built-in class; create "
                            f"it through its own endpoint (POST /api/projects/{{id}}/"
                            f"{_coll}), which carries the bespoke fields the generic "
                            f"route does not. This route is for descriptor-defined "
                            f"classes."))
            desc = occupation.effective_get_descriptor(data, body.kind)
            if desc is None:
                declared = sorted({d.get("kind")
                                   for d in occupation.effective_descriptors(data)
                                   if isinstance(d, dict) and d.get("kind")})
                raise HTTPException(
                    status_code=400,
                    detail=(f"target-class {body.kind!r} cannot be created here. "
                            f"This route creates descriptor-defined classes: "
                            f"{declared or '(none declared)'}. Built-in classes "
                            f"(milestone / opportunity) use their own endpoints "
                            f"(e.g. POST /api/projects/{{id}}/milestones)."))
            try:
                target = te.create_target(data, desc, label=body.label,
                                          fields=body.fields or None, actor=actor)
            except te.TargetEngineError as e:
                raise HTTPException(status_code=400, detail=str(e))
            return data, {"id": target.get("id"), "kind": body.kind}
        return _apply_op_and_broadcast(
            project_id, op, op_name="target.create", actor=actor,
        )

    @router.post("/api/projects/{project_id}/targets/{target_id}/work-items")
    def add_work_item_generic(project_id: str, target_id: str,
                              body: WorkItemCreate,
                              user: dict = Depends(require_auth)):
        actor = user.get("sub", "")
        author = _resolve_author(user)

        def op(data: dict):
            _require_write(data, user)
            extra = dict(body.extra or {})
            reserved = _WORK_ITEM_RESERVED_KWARGS & extra.keys()
            if reserved:
                raise HTTPException(
                    status_code=400,
                    detail=(f"extra must not contain reserved key(s) "
                            f"{sorted(reserved)}; pass description / status at the "
                            f"top level"))
            try:
                item = occupation.add_work_item_via_frontend(
                    data, target_id, description=body.description,
                    status=body.status, author=author, **extra)
            except (ValueError, TypeError) as e:
                raise HTTPException(status_code=400, detail=str(e))
            return data, {"id": item.get("id"), "target_id": target_id}
        return _apply_op_and_broadcast(
            project_id, op, op_name="work_item.create", actor=actor,
        )

    @router.get("/api/projects/{project_id}/milestones/{ms_id}")
    def get_milestone(project_id: str, ms_id: str,
                      user: dict = Depends(require_auth)):
        data = _load(project_id, user)
        for ms in data["milestones"]:
            if ms["id"] == ms_id:
                entries = ms.get("entries", [])
                total, done = core.count_task_status(entries)
                return {
                    **ms,
                    "total_tasks": total,
                    "done_tasks": done,
                    "entries": core.entries_to_json(entries),
                }
        raise HTTPException(status_code=404, detail=f"Milestone '{ms_id}' not found")

    @router.patch("/api/projects/{project_id}/milestones/{ms_id}")
    def update_milestone(project_id: str, ms_id: str, body: MilestoneUpdate,
                         user: dict = Depends(require_auth)):
        def op(data: dict):
            _require_write(data, user)
            try:
                ms = core.milestone_update(
                    data, ms_id,
                    title=body.title, progress=body.progress,
                    target_date=body.target_date, status=body.status,
                    description=body.description,
                    priority=body.priority or "",
                    objective=body.objective,
                    acceptance_criteria=body.acceptance_criteria,
                )
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            return data, {
                "id": ms["id"], "title": work_model.target_label(ms), "status": ms["status"],
                "progress": ms.get("progress", 0),
            }
        return _apply_op_and_broadcast(
            project_id, op, op_name="milestone.update", actor=user.get("sub", ""),
        )

    @router.post("/api/projects/{project_id}/milestones/{ms_id}/start")
    def start_milestone(project_id: str, ms_id: str,
                        user: dict = Depends(require_auth)):
        def op(data: dict):
            _require_write(data, user)
            try:
                ms = core.milestone_start(data, ms_id)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            return data, {"id": ms["id"], "title": work_model.target_label(ms), "status": "in_progress"}
        return _apply_op_and_broadcast(
            project_id, op, op_name="milestone.start", actor=user.get("sub", ""),
        )

    @router.post("/api/projects/{project_id}/milestones/{ms_id}/done")
    def done_milestone(project_id: str, ms_id: str,
                       user: dict = Depends(require_auth),
                       decided_by: str = Query("AI-proposed-human-chose")):
        decided_by = _require_decided_by(decided_by)
        captured: dict = {}

        def op(data: dict):
            _require_write(data, user)
            try:
                ms = core.milestone_done(data, ms_id)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            captured["done_reason"] = (ms.get("meta") or {}).get("done_reason", "")
            deliverable_capture.capture_target_completion(
                data, ms, reason=captured["done_reason"])
            return data, {"id": ms["id"], "title": work_model.target_label(ms), "status": "done"}
        result = _apply_op_and_broadcast(
            project_id, op, op_name="milestone.done", actor=user.get("sub", ""),
        )
        try:
            _cv_rec = decision_event_mod.decision_event_from_completion_verdict(
                target_id=ms_id,
                verdict="done",
                done_reason=(captured.get("done_reason") or None),
                decided_by=decided_by,
                decider_user_id=user.get("sub", ""),
                agent=decision_event_mod.agent_from_claims(user),
            )
            _cv_id = db.append_decision_event(project_id, _cv_rec)
            if _cv_id and _cv_id != _cv_rec.get("decision_id"):
                logging.getLogger(__name__).warning(
                    "completion-verdict for ms_id=%s was NOT appended — an identical "
                    "completion decision already exists (%s); this call's done_reason "
                    "is not recorded.", ms_id, _cv_id,
                )
        except Exception as _dec_exc:
            logging.getLogger(__name__).warning(
                "append_decision_event (completion-verdict) failed for ms_id=%s: %s",
                ms_id, _dec_exc,
            )
        return result

    @router.delete("/api/projects/{project_id}/milestones/{ms_id}")
    def delete_milestone(project_id: str, ms_id: str,
                         body: Optional[DeleteRequest] = None,
                         user: dict = Depends(require_auth)):
        reason = (body.reason if body else "") or ""
        def op(data: dict):
            _require_write(data, user)
            try:
                ms = core.milestone_delete(data, ms_id, reason=reason)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            return data, {"id": ms["id"], "status": "cancelled"}
        return _apply_op_and_broadcast(
            project_id, op, op_name="milestone.delete", actor=user.get("sub", ""),
        )

    @router.post("/api/projects/{project_id}/milestones/{ms_id}/purge")
    def purge_milestone(
        project_id: str,
        ms_id: str,
        body: PurgeRequest,
        user: dict = Depends(require_auth),
        _envelope: dict = Depends(require_envelope_for_action("milestone.purge")),
    ):
        if not body.reason:
            raise HTTPException(
                status_code=400,
                detail="reason is required for purge (audit trail per "
                       "data-immutability-principle)",
            )
        def op(data: dict):
            _require_owner(data, user)
            try:
                ms = core.milestone_purge(
                    data, ms_id, reason=body.reason, index=body.index,
                )
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            return data, {
                "id": ms["id"], "title": work_model.target_label(ms), "purged": True,
            }
        return _apply_op_and_broadcast(
            project_id, op, op_name="milestone.purge", actor=user.get("sub", ""),
            reason=body.reason,
        )

    @router.post("/api/projects/{project_id}/milestones/{ms_id}/entries")
    def create_entry(project_id: str, ms_id: str, body: EntryCreate,
                     user: dict = Depends(require_auth)):
        author = _resolve_author(user)

        def op(data: dict):
            _require_write(data, user)
            try:
                eid = core.task_add(
                    data, ms_id, body.description,
                    entry_type=body.type, date=body.date, detail=body.detail,
                    priority=body.priority,
                    author=author,
                )
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            return data, {"entry_id": eid, "description": body.description}
        return _apply_op_and_broadcast(
            project_id, op, op_name="entry.create", actor=user.get("sub", ""),
        )

    @router.patch("/api/projects/{project_id}/entries/{entry_id}")
    def update_entry(project_id: str, entry_id: str, body: EntryUpdate,
                     user: dict = Depends(require_auth)):
        author = _resolve_author(user)

        if (body.date or "").strip():
            raise HTTPException(
                status_code=400,
                detail="date is no longer accepted on this route — it only ever "
                       "stamped done_at for a status=done write, which now goes "
                       "through POST /entries/{entry_id}/done with a reason "
                       "(ms-166 e-6893). Omit date.",
            )

        def op(data: dict):
            _require_write(data, user)
            try:
                ms, entry = core.task_update(
                    data, entry_id,
                    description=body.description, status=body.status,
                    detail=body.detail,
                    priority=body.priority or "",
                    author=author,
                )
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            return data, core.entries_to_json([entry])[0]
        return _apply_op_and_broadcast(
            project_id, op, op_name="entry.update", actor=user.get("sub", ""),
        )

    @router.post("/api/projects/{project_id}/entries/{entry_id}/done")
    def done_entry(project_id: str, entry_id: str, request: Request,
                   user: dict = Depends(require_auth),
                   decided_by: str = Query("autonomous-AI"),
                   reason: str = Query(""),
                   acknowledge: bool = Query(False),
                   ac: list = Query(default=[]),
                   ac_waive: str = Query("")):
        decided_by = _require_decided_by(decided_by)
        import datetime
        today = datetime.date.today().isoformat()
        author = _resolve_author(user)

        captured: dict = {}

        def op(data: dict):
            _require_write(data, user)
            try:
                ms, entry = core.task_done(data, entry_id, date=today,
                                           reason=reason,
                                           acknowledge=acknowledge,
                                           ac_verdicts=list(ac or []),
                                           ac_waive=ac_waive,
                                           ac_flag_names=("?ac=", "?ac_waive="),
                                           capture_decision=False,
                                           author=author)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            meta = entry.get("meta") or {}
            captured["done_reason"] = meta.get("done_reason", "")
            return data, {"entry_id": entry_id, "status": "done",
                          "ac_adjudication": meta.get("ac_adjudication")}
        result = _apply_op_and_broadcast(
            project_id, op, op_name="entry.done", actor=user.get("sub", ""),
        )
        assessment = None
        try:
            assessment = _check_phantom_done_evidence(
                project_id, entry_id, user, request=request,
            )
            if (
                isinstance(result, dict)
                and isinstance(assessment, dict)
                and not assessment.get("has_evidence", True)
            ):
                result = {
                    **result,
                    "phantom_done_warning": {
                        "task_id": entry_id,
                        "match_type": assessment.get("match_type", "none"),
                        "commit_window": assessment.get("window", 0),
                        "threshold": assessment.get("threshold"),
                        "message": (
                            "No commit in the recent window references this "
                            "task. Done allowed (= flag, not filter), but the "
                            "lack of physical evidence is logged for audit "
                            "(ms-95 / e-2726)."
                        ),
                    },
                }
        except Exception:
            pass
        try:
            matched = []
            if isinstance(assessment, dict):
                matched = [
                    f"commit:{c.get('hash')}"
                    for c in (assessment.get("matched_commits") or [])
                    if isinstance(c, dict) and c.get("hash")
                ]
            db.append_decision_event(
                project_id,
                decision_event_mod.decision_event_from_task_done(
                    entry_id=entry_id,
                    done_reason=(captured.get("done_reason") or None),
                    decided_by=decided_by,
                    evidence=matched,
                    decider_user_id=user.get("sub", ""),
                    agent=decision_event_mod.agent_from_claims(user),
                ),
            )
        except Exception as _dec_exc:
            logging.getLogger(__name__).warning(
                "append_decision_event (task-done) failed for entry_id=%s: %s",
                entry_id, _dec_exc,
            )
        return result

    @router.post("/api/projects/{project_id}/decisions")
    def record_decision(project_id: str, body: DecisionRecordBody,
                        request: Request,
                        user: dict = Depends(require_auth)):
        data = db.get_project(project_id)
        if not data:
            raise HTTPException(status_code=404, detail="project not found")
        _require_write(data, user)
        sid = ""
        try:
            sid = request.headers.get("X-Beacon-Session", "") or ""
        except Exception:
            sid = ""
        try:
            rec = decision_event_mod.build_decision_event(
                kind=body.kind,
                decision=body.decision,
                context=body.context or "",
                rationale=body.rationale,
                decided_by=body.decided_by,
                evidence=body.evidence,
                options=body.options,
                who={"user_id": user.get("sub", ""), "session_id": sid,
                     "agent": decision_event_mod.agent_from_claims(user)},
                related=(body.related or {}),
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        try:
            decision_id = db.append_decision_event(project_id, rec)
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"decision stream append failed: {exc}",
            )
        return _idem.disclose({
            "decision_id": decision_id,
            "kind": rec["kind"],
        }, no_op=bool(decision_id and decision_id != rec.get("decision_id")),
            legacy="deduplicated")

    @router.get("/api/projects/{project_id}/decisions")
    def list_decisions(project_id: str,
                       kind: str = Query(""),
                       limit: int = Query(100),
                       since: str = Query(""),
                       session: str = Query(""),
                       target: str = Query(""),
                       user: dict = Depends(require_auth)):
        _load(project_id, user)
        _exclude = (decision_event_mod.NON_DECISION_KINDS if not kind else None)
        _excluded = sorted(_exclude) if _exclude else []
        try:
            rows = db.list_decision_events(
                project_id, kind=kind, limit=limit, since=since,
                session=session, target=target, exclude_kinds=_exclude)
        except Exception as exc:
            raise HTTPException(
                status_code=502, detail=f"decision stream read failed: {exc}")
        return {"decisions": rows, "count": len(rows), "excluded_kinds": _excluded}

    @router.get("/api/projects/{project_id}/deliverables")
    def list_deliverables(project_id: str,
                          user: dict = Depends(require_auth)):
        data = _load(project_id, user)
        try:
            rows = deliverable_resolve.resolve_project_deliverables(data)
        except Exception as exc:
            raise HTTPException(
                status_code=502, detail=f"deliverable resolve failed: {exc}")
        unresolved = [r.get("ref") or r.get("target_class", "?")
                      for r in rows if not r.get("resolved", {}).get("found")]
        return {"deliverables": rows, "count": len(rows),
                "all_resolved": not unresolved, "unresolved": unresolved}

    @router.delete("/api/projects/{project_id}/entries/{entry_id}")
    def delete_entry(project_id: str, entry_id: str,
                     body: Optional[DeleteRequest] = None,
                     user: dict = Depends(require_auth)):
        reason = (body.reason if body else "") or ""
        acknowledge = bool(body.acknowledge) if body else False

        def op(data: dict):
            _require_write(data, user)
            try:
                entry = core.task_delete(data, entry_id, reason=reason,
                                         acknowledge=acknowledge)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            return data, {"entry_id": entry_id, "status": "cancelled"}
        return _apply_op_and_broadcast(
            project_id, op, op_name="entry.delete", actor=user.get("sub", ""),
        )

    @router.post("/api/projects/{project_id}/entries/{entry_id}/purge")
    def purge_entry(
        project_id: str,
        entry_id: str,
        body: PurgeRequest,
        user: dict = Depends(require_auth),
        _envelope: dict = Depends(require_envelope_for_action("entry.purge")),
    ):
        if not body.reason:
            raise HTTPException(
                status_code=400,
                detail="reason is required for purge (audit trail per "
                       "data-immutability-principle)",
            )
        def op(data: dict):
            _require_owner(data, user)
            try:
                entry = core.entry_purge(
                    data, entry_id, reason=body.reason, index=body.index,
                )
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            return data, {
                "entry_id": entry.get("id", entry_id),
                "description": entry.get("description", ""),
                "purged": True,
            }
        return _apply_op_and_broadcast(
            project_id, op, op_name="entry.purge", actor=user.get("sub", ""),
            reason=body.reason,
        )

    @router.post("/api/projects/{project_id}/operations/{op_id}/purge")
    def purge_operation(
        project_id: str,
        op_id: str,
        body: PurgeRequest,
        user: dict = Depends(require_auth),
        _envelope: dict = Depends(require_envelope_for_action("operation.purge")),
    ):
        if not body.reason:
            raise HTTPException(
                status_code=400,
                detail="reason is required for purge (audit trail per "
                       "data-immutability-principle)",
            )
        def op(data: dict):
            _require_owner(data, user)
            try:
                purged = core.operation_purge(
                    data, op_id, reason=body.reason, index=body.index,
                )
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            return data, {
                "id": purged.get("id", op_id),
                "title": work_model.target_label(purged),
                "purged": True,
            }
        return _apply_op_and_broadcast(
            project_id, op, op_name="operation.purge", actor=user.get("sub", ""),
            reason=body.reason,
        )

    @router.post("/api/projects/{project_id}/operations/{op_id}/envelopes")
    def operation_approve(
        project_id: str,
        op_id: str,
        body: OperationApproveRequest,
        user: dict = Depends(require_auth),
    ):
        data, _role = _require_project_role(
            project_id, user, allowed=("owner", "editor")
        )
        if not core.find_operations(data, op_id):
            raise HTTPException(
                status_code=404, detail=f"operation not found: {op_id}"
            )
        spec_doc = _spec_doc_for_op(project_id, op_id, body.spec_doc_id)
        content = spec_doc.get("content", "")
        try:
            raw_actions = approved_actions_mod.parse_spec_frontmatter(content)
        except approved_actions_mod.ApprovedActionsError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if raw_actions is None:
            raise HTTPException(
                status_code=400,
                detail=("SPEC doc has no `approved_actions` field in YAML "
                        "frontmatter; nothing to authorize"),
            )
        if not raw_actions:
            raise HTTPException(
                status_code=400,
                detail=("`approved_actions` is empty — an envelope with no "
                        "authorized actions is meaningless"),
            )
        try:
            approved_actions_mod.validate_actions(
                raw_actions, allow_last_segment_wildcard=True
            )
        except approved_actions_mod.ApprovedActionsError as exc:
            raise HTTPException(
                status_code=400, detail=f"invalid approved_actions: {exc}"
            )

        issuer = user.get("email") or user.get("sub") or "dev"
        try:
            envelope_dict = envelope_mod.issue_envelope(
                tier=envelope_mod.TIER_T2,
                issuer=issuer,
                project_id=project_id,
                scope=op_id,
                actions_authorized=raw_actions,
                ttl_seconds=body.ttl_seconds,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        record = db.issue_operation_envelope(
            project_id=project_id,
            op_id=op_id,
            spec_doc_id=body.spec_doc_id,
            spec_revision_id=spec_doc.get("revision_id", ""),
            envelope_dict=envelope_dict,
            approved_actions=raw_actions,
            created_by=issuer,
        )
        return record

    @router.post(
        "/api/projects/{project_id}/operations/{op_id}/envelopes/{envelope_id}/revoke"
    )
    def operation_revoke(
        project_id: str,
        op_id: str,
        envelope_id: str,
        body: OperationRevokeRequest,
        user: dict = Depends(require_auth),
    ):
        _require_project_role(project_id, user, allowed=("owner", "editor"))
        existing = db.get_operation_envelope(project_id, envelope_id)
        if not existing:
            raise HTTPException(
                status_code=404, detail=f"envelope not found: {envelope_id}"
            )
        if existing.get("op_id") != op_id:
            raise HTTPException(
                status_code=400,
                detail=(f"envelope {envelope_id} belongs to operation "
                        f"{existing.get('op_id')!r}, not {op_id!r}"),
            )
        revoked_by = user.get("email") or user.get("sub") or "dev"
        record = db.revoke_operation_envelope(
            project_id, envelope_id, revoked_by, body.reason or "manual revoke"
        )
        return record

    @router.get("/api/projects/{project_id}/operations/{op_id}/envelopes")
    def operation_envelopes_list(
        project_id: str,
        op_id: str,
        status: Optional[str] = Query(None, description="active | revoked"),
        user: dict = Depends(require_auth),
    ):
        _load(project_id, user)
        if status and status not in ("active", "revoked"):
            raise HTTPException(
                status_code=400, detail="status must be 'active' or 'revoked'"
            )
        return db.list_operation_envelopes(project_id, op_id=op_id, status=status)

    @router.post("/api/projects/{project_id}/operation-fires/{op_id}/claim")
    def operation_fire_claim(
        project_id: str,
        op_id: str,
        body: OperationFireClaimRequest,
        user: dict = Depends(require_auth),
    ):
        data = _load(project_id, user)
        import datetime
        op = next((o for o in data.get("operations", [])
                   if o.get("id") == op_id), None)
        frequency = ((op or {}).get("schedule") or {}).get("frequency", "")
        now = datetime.datetime.now(datetime.timezone.utc)
        period = operation_period.period_key(frequency, now)
        return db.claim_operation_fire_if_new(
            project_id, op_id, period, body.session_id or ""
        )

    @router.post("/api/projects/{project_id}/log")
    def log_commit(project_id: str, body: LogCommit,
                   user: dict = Depends(require_auth)):
        author = _resolve_author(user)

        def op(data: dict):
            _require_write(data, user)
            try:
                result = core.log_commit(
                    data, ms_id=body.ms_id, commit_hash=body.hash,
                    message=body.message, date=body.date,
                    summary=body.summary, progress=body.progress,
                    author=author,
                )
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            return data, result
        return _apply_op_and_broadcast(
            project_id, op, op_name="project.log", actor=user.get("sub", ""),
        )

    @router.patch("/api/projects/{project_id}/summary")
    def update_summary(project_id: str, body: SummaryUpdate,
                       user: dict = Depends(require_auth)):
        data = _load(project_id, user)
        _require_write(data, user)
        existing = data.get("summary", "")
        response = JSONResponse(
            content={
                "summary": existing,
                "write_ignored": True,
                "deprecated_since": "e-1040",
            }
        )
        response.headers["Deprecation"] = "true"
        response.headers["Sunset"] = "see e-1040; endpoint will be removed"
        response.headers["Link"] = (
            '<https://github.com/kurogin23mech-source/beacon/blob/main/CLAUDE.md>; '
            'rel="deprecation"; type="text/html"'
        )
        return response

    @router.get("/api/projects/{project_id}/documents")
    def list_documents(project_id: str,
                       user: dict = Depends(require_auth)):
        _load(project_id, user)
        return db.list_documents(project_id)

    @router.get("/api/projects/{project_id}/documents/{doc_id}")
    def get_document(project_id: str, doc_id: str,
                     user: dict = Depends(require_auth)):
        _load(project_id, user)
        doc = db.get_document(project_id, doc_id)
        if doc is None:
            raise HTTPException(status_code=404, detail=f"Document '{doc_id}' not found")
        return doc

    @router.post("/api/projects/{project_id}/documents")
    async def create_document(project_id: str, body: DocumentSave,
                              user: dict = Depends(require_auth)):
        data = _load(project_id, user)
        _require_write(data, user)
        doc_id = db.save_document(project_id, "", body.title, body.content, body.scope)
        await _broadcast_document_change(
            project_id,
            _build_document_change_payload(project_id, doc_id, op="add",
                                           fallback_title=body.title,
                                           fallback_scope=body.scope),
        )
        return {"doc_id": doc_id, "title": body.title}

    @router.put("/api/projects/{project_id}/documents/{doc_id}")
    async def update_document(project_id: str, doc_id: str, body: DocumentSave,
                              user: dict = Depends(require_auth)):
        data = _load(project_id, user)
        _require_write(data, user)
        db.save_document(project_id, doc_id, body.title, body.content, body.scope,
                         updated_by=user.get("email", "unknown"))
        await _broadcast_document_change(
            project_id,
            _build_document_change_payload(project_id, doc_id, op="update",
                                           fallback_title=body.title,
                                           fallback_scope=body.scope),
        )
        return {"doc_id": doc_id, "title": body.title}

    @router.get("/api/projects/{project_id}/documents/{doc_id}/revisions")
    def list_document_revisions(project_id: str, doc_id: str, user: dict = Depends(require_auth)):
        _load(project_id, user)
        return db.list_document_revisions(project_id, doc_id)

    @router.get("/api/projects/{project_id}/documents/{doc_id}/revisions/{rev}")
    def get_document_revision(project_id: str, doc_id: str, rev: int, user: dict = Depends(require_auth)):
        _load(project_id, user)
        result = db.get_document_revision(project_id, doc_id, rev)
        if result is None:
            raise HTTPException(status_code=404, detail=f"Revision {rev} not found for '{doc_id}'")
        return result

    @router.delete("/api/projects/{project_id}/documents/{doc_id}")
    async def delete_document_endpoint(project_id: str, doc_id: str,
                                       body: Optional[DeleteRequest] = None,
                                       user: dict = Depends(require_auth)):
        data = _load(project_id, user)
        _require_write(data, user)
        prior = db.get_document(project_id, doc_id) or {}
        reason = (body.reason if body else "") or ""
        if not db.delete_document(project_id, doc_id,
                                  deleted_by=user.get("email", "unknown"),
                                  reason=reason):
            raise HTTPException(status_code=404, detail=f"Document '{doc_id}' not found")
        payload = {
            "op": "delete",
            "doc_id": doc_id,
            "title": prior.get("title", ""),
            "scope": prior.get("scope", "memo"),
            "updated_at": "",
        }
        milestone = prior.get("milestone")
        if milestone:
            payload["milestone"] = milestone
        await _broadcast_document_change(project_id, payload)
        return {"doc_id": doc_id, "status": "cancelled"}

    @router.post("/api/projects/{project_id}/documents/images")
    async def upload_document_image(project_id: str,
                                    file: UploadFile = File(...),
                                    user: dict = Depends(require_auth)):
        data = _load(project_id, user)
        _require_write(data, user)

        contents = await file.read()
        try:
            import doc_images
            result = doc_images.upload_image(
                project_id=project_id,
                filename=file.filename or "image",
                data=contents,
                declared_content_type=file.content_type,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            logger.error("doc image upload failed: %s", e)
            raise HTTPException(status_code=500, detail="image upload failed")

        return {
            "url": result.url,
            "markdown": result.markdown,
            "size": result.size,
            "content_type": result.content_type,
        }

    @router.get("/api/projects/{project_id}/active_claims")
    def list_active_claims_endpoint(project_id: str,
                                    user: dict = Depends(require_auth)):
        _load(project_id, user)
        return db.list_active_claims(project_id)

    @router.get("/api/projects/{project_id}/active_claims/{claim_id}")
    def get_active_claim_endpoint(project_id: str, claim_id: str,
                                  user: dict = Depends(require_auth)):
        _load(project_id, user)
        claim = db.get_active_claim(project_id, claim_id)
        if claim is None:
            raise HTTPException(
                status_code=404, detail=f"Claim '{claim_id}' not found",
            )
        return claim

    @router.post("/api/projects/{project_id}/active_claims/{claim_id}")
    def save_active_claim_endpoint(project_id: str, claim_id: str,
                                   body: ActiveClaimSave,
                                   user: dict = Depends(require_auth)):
        data = _load(project_id, user)
        _require_write(data, user)
        db.save_active_claim(project_id, claim_id, body.payload)
        return {"claim_id": claim_id, "status": "saved"}

    @router.delete("/api/projects/{project_id}/active_claims/{claim_id}")
    def delete_active_claim_endpoint(project_id: str, claim_id: str,
                                     user: dict = Depends(require_auth)):
        data = _load(project_id, user)
        _require_write(data, user)
        deleted = db.delete_active_claim(project_id, claim_id)
        return {"claim_id": claim_id, "deleted": deleted}

    @router.get("/api/projects/{project_id}/changelog")
    def list_changelog_endpoint(project_id: str,
                                since: Optional[str] = None,
                                limit: int = 100,
                                user: dict = Depends(require_auth)):
        _load(project_id, user)
        entries = db.list_changelog(project_id, since=since, limit=limit)
        next_since = entries[-1]["ts"] if entries else None
        return {"entries": entries, "next_since": next_since, "limit": limit}

    @router.post("/api/projects/{project_id}/machine-keys")
    def issue_machine_key(project_id: str, body: "MachineKeyIssueBody",
                          user: dict = Depends(require_auth)):
        _require_project_role(project_id, user, allowed=("owner",))
        created_by = user.get("sub", "") or ""
        raw, record = machine_key_mod.issue(
            project_id, label=body.label or "",
            created_by=created_by, now=core._now_iso(),
        )
        db.save_machine_key(project_id, record)
        return {
            "key": raw,
            "machine_key": machine_key_mod.redacted(record),
        }

    @router.get("/api/projects/{project_id}/machine-keys")
    def list_project_machine_keys(project_id: str,
                                  user: dict = Depends(require_auth)):
        _require_project_role(project_id, user, allowed=("owner",))
        rows = db.list_machine_keys(project_id)
        return {"machine_keys": [machine_key_mod.redacted(r) for r in rows]}

    @router.delete("/api/projects/{project_id}/machine-keys/{key_id}")
    def revoke_project_machine_key(project_id: str, key_id: str,
                                   user: dict = Depends(require_auth)):
        _require_project_role(project_id, user, allowed=("owner",))
        updated = db.revoke_machine_key(
            project_id, key_id, revoked_at=core._now_iso())
        if updated is None:
            raise HTTPException(
                status_code=404,
                detail=f"machine key '{key_id}' not found in project "
                       f"'{project_id}'")
        return {"machine_key": machine_key_mod.redacted(updated)}

    def _require_machine_writer(request: Request, project_id: str) -> None:
        if not is_auth_enabled():
            return
        machine = getattr(request.state, "machine", None)
        if not machine:
            raise HTTPException(
                status_code=403,
                detail="machine key required for direct-write endpoints")
        if machine.get("project_id") != project_id:
            raise HTTPException(
                status_code=403,
                detail="machine key does not belong to this project")

    def _machine_op_write(project_id: str, op_name: str, actor: str, mutate):
        def op(data: dict):
            _operation, entry = mutate(data)
            return data, entry
        try:
            return _apply_op_and_broadcast(
                project_id, op, op_name=op_name, actor=actor)
        except ValueError as e:
            msg = str(e)
            if "not found" in msg.lower():
                raise HTTPException(status_code=404, detail=msg)
            raise HTTPException(status_code=400, detail=msg)

    @router.post("/api/projects/{project_id}/operations/{op_id}/run-records")
    def machine_add_run_record(project_id: str, op_id: str,
                               body: MachineRunRecordBody, request: Request,
                               user: dict = Depends(require_auth)):
        _require_machine_writer(request, project_id)
        return _machine_op_write(
            project_id, op_name="operation.run_record.machine",
            actor=user.get("sub", ""),
            mutate=lambda data: core.run_record_add(
                data, op_id, batch=body.batch, status=body.status,
                description=body.description, date=body.date or ""),
        )

    @router.post("/api/projects/{project_id}/operations/{op_id}/incidents")
    def machine_open_incident(project_id: str, op_id: str,
                              body: MachineIncidentBody, request: Request,
                              user: dict = Depends(require_auth)):
        _require_machine_writer(request, project_id)
        return _machine_op_write(
            project_id, op_name="operation.incident.machine",
            actor=user.get("sub", ""),
            mutate=lambda data: core.incident_open(
                data, op_id, title=body.title, description=body.description,
                priority=body.priority or "", opened_at=body.opened_at or ""),
        )

    return router

class RetroCreate(BaseModel):
    content: str

class NoteCreate(BaseModel):
    text: str
    context: str = ""
    ts: str = ""
    session_id: str = ""
    target_ids: Optional[list[str]] = None
    target_id: Optional[str] = None

class SessionUpsert(BaseModel):
    actor: Optional[dict] = None
    created_at: Optional[str] = None
    last_active: Optional[str] = None
    harness: Optional[str] = None
    last_poll_at: Optional[str] = None
    poll_interval_ms: Optional[int] = None
    shutdown: Optional[bool] = None

    agent: Optional[dict] = None
    runtime: Optional[dict] = None
    cwd: Optional[str] = None
    git: Optional[dict] = None
    focus: Optional[dict] = None
    channels: Optional[list[str]] = None
    budget: Optional[dict] = None
    transport: Optional[dict] = None

    declared_state: Optional[
        Literal["running", "idle", "awaiting_human", "blocked", "terminated"]
    ] = None
    declared_at: Optional[str] = None
    state_since: Optional[str] = None
    state_detail: Optional[str] = None

    context_pct: Optional[int] = None

class SessionIntentUpsert(BaseModel):
    text: Optional[str] = None
    attention_required: Optional[bool] = None
    working_target: Optional[dict] = None

class SessionLogUpsert(BaseModel):
    summary: Optional[str] = None
    note_ids: Optional[list[str]] = None
    commit_ids: Optional[list[str]] = None
    pr_ids: Optional[list[str]] = None
    target_ids: Optional[list[str]] = None
    target_id: Optional[str] = None
    target_source: Optional[str] = None
    created_at: Optional[str] = None
    last_aggregated_at: Optional[str] = None
    recovered: Optional[bool] = None

class MemberInvite(BaseModel):
    email: str
    role: str = "viewer"

class MemberRoleUpdate(BaseModel):
    role: str

class InvitationCreate(BaseModel):
    email: str
    role: str = "viewer"
    expiry_days: int = invitations_mod.DEFAULT_EXPIRY_DAYS

class InvitationAccept(BaseModel):
    display_name: str = ""

class ProjectRehome(BaseModel):
    org_id: str


def _invite_url(token: str) -> str:
    base = os.environ.get(
        "BEACON_PUBLIC_BASE_URL", "https://beacon-ai.dev"
    ).rstrip("/")
    return f"{base}/join/{token}"

def _resolve_invitation_project(token: str) -> tuple[str, dict, dict]:
    pid = invitations_mod.parse_token_project_id(token)
    if not pid:
        raise HTTPException(
            status_code=404,
            detail="Invitation token has no project context. Ask the inviter for a fresh link.",
        )
    data = db.get_project(pid)
    if not data:
        raise HTTPException(
            status_code=404,
            detail="Invitation not found or expired. Ask the inviter for a fresh link.",
        )
    inv = invitations_mod.invitation_find_by_token(data, token)
    if not inv:
        raise HTTPException(
            status_code=404,
            detail="Invitation not found or expired. Ask the inviter for a fresh link.",
        )
    return pid, data, inv


def make_collab_router(
    require_auth: Callable,
    *,
    _load: Callable,
    _load_meta_only: Callable,
    _require_project_role: Callable,
    _require_write: Callable,
    _save: Callable,
    _apply_op_and_broadcast: Callable,
    _load_org_for_member: Callable,
    _session_is_live: Callable,
    _stamp_session_liveness: Callable,
    is_auth_enabled: Callable[[], bool],
) -> APIRouter:
    for _name, _dep in (
        ("require_auth", require_auth), ("_load", _load),
        ("_load_meta_only", _load_meta_only),
        ("_require_project_role", _require_project_role),
        ("_require_write", _require_write), ("_save", _save),
        ("_apply_op_and_broadcast", _apply_op_and_broadcast),
        ("_load_org_for_member", _load_org_for_member),
        ("_session_is_live", _session_is_live),
        ("_stamp_session_liveness", _stamp_session_liveness),
        ("is_auth_enabled", is_auth_enabled),
    ):
        if not callable(_dep):
            raise TypeError(
                f"routers_projects.make_collab_router: {_name} must be callable, "
                f"got {type(_dep).__name__} — pass a function, not a value."
            )

    router = APIRouter()

    @router.post("/api/projects/{project_id}/members")
    def invite_member(project_id: str, body: MemberInvite,
                      user: dict = Depends(require_auth)):
        if body.role not in ("viewer", "editor"):
            raise HTTPException(status_code=400, detail="Role must be 'viewer' or 'editor'")
        found = db.find_user_by_email(body.email)
        if found is None:
            raise HTTPException(
                status_code=404,
                detail=f"User '{body.email}' not found. They must sign in to Beacon first.",
            )
        invited_id, _ = found

        def op(data: dict):
            if is_auth_enabled() and data.get("owner") != user.get("sub"):
                raise HTTPException(
                    status_code=403, detail="Only project owner can invite members"
                )
            members = data.get("members", [])
            if any(m.get("user_id") == invited_id for m in members):
                raise HTTPException(
                    status_code=409, detail=f"'{body.email}' is already a member"
                )
            if data.get("owner") == invited_id:
                raise HTTPException(
                    status_code=409, detail=f"'{body.email}' is the project owner"
                )
            members.append({"user_id": invited_id, "email": body.email, "role": body.role})
            data["members"] = members
            return data, {"status": "invited", "email": body.email, "role": body.role}

        return _apply_op_and_broadcast(
            project_id, op, op_name="member.invite", actor=user.get("sub", ""),
        )

    @router.delete("/api/projects/{project_id}/members/{member_email}")
    def remove_member(project_id: str, member_email: str,
                      user: dict = Depends(require_auth)):
        def op(data: dict):
            if is_auth_enabled() and data.get("owner") != user.get("sub"):
                raise HTTPException(
                    status_code=403, detail="Only project owner can remove members"
                )
            members = data.get("members", [])
            new_members = [m for m in members if m.get("email") != member_email]
            if len(new_members) == len(members):
                raise HTTPException(
                    status_code=404, detail=f"Member '{member_email}' not found"
                )
            data["members"] = new_members
            return data, {"status": "removed", "email": member_email}

        return _apply_op_and_broadcast(
            project_id, op, op_name="member.remove", actor=user.get("sub", ""),
        )

    @router.get("/api/projects/{project_id}/members")
    def list_members(project_id: str, user: dict = Depends(require_auth)):
        data = _load(project_id, user)
        owner_id = data.get("owner", "")
        owner_email = ""
        owner_display_name = ""
        if owner_id:
            owner_data = db.get_user(owner_id)
            if owner_data:
                owner_email = owner_data.get("email", "")
                owner_display_name = owner_data.get("display_name", "")
        members = data.get("members", []) or []
        enriched = []
        for m in members:
            if not isinstance(m, dict):
                continue
            m2 = dict(m)
            uid = m.get("user_id", "")
            if uid:
                udata = db.get_user(uid)
                if udata:
                    m2["display_name"] = udata.get("display_name", "") or m2.get(
                        "display_name", ""
                    )
            enriched.append(m2)
        return {
            "owner": owner_id,
            "owner_email": owner_email,
            "owner_display_name": owner_display_name,
            "members": enriched,
        }

    @router.patch("/api/projects/{project_id}/members/{member_email}")
    def update_member_role(project_id: str, member_email: str, body: MemberRoleUpdate,
                           user: dict = Depends(require_auth)):
        if body.role not in ("viewer", "editor"):
            raise HTTPException(status_code=400, detail="Role must be 'viewer' or 'editor'")

        def op(data: dict):
            if is_auth_enabled() and data.get("owner") != user.get("sub"):
                raise HTTPException(
                    status_code=403, detail="Only project owner can change roles"
                )
            members = data.get("members", [])
            for m in members:
                if m.get("email") == member_email:
                    m["role"] = body.role
                    data["members"] = members
                    return data, {"email": member_email, "role": body.role}
            raise HTTPException(
                status_code=404, detail=f"Member '{member_email}' not found"
            )

        return _apply_op_and_broadcast(
            project_id, op, op_name="member.update_role", actor=user.get("sub", ""),
        )

    @router.post("/api/projects/{project_id}/invitations")
    def create_invitation(project_id: str, body: InvitationCreate,
                          user: dict = Depends(require_auth)):
        issued: dict = {}

        def op(data: dict):
            if is_auth_enabled() and data.get("owner") != user.get("sub"):
                raise HTTPException(
                    status_code=403,
                    detail="Only project owner can issue invitations",
                )
            try:
                invitation, token = invitations_mod.invitation_create(
                    data,
                    email=body.email,
                    role=body.role,
                    invited_by_user_id=user.get("sub", ""),
                    invited_by_email=user.get("email", ""),
                    expiry_days=body.expiry_days,
                    project_id=project_id,
                )
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            issued["invitation"] = invitation
            issued["token"] = token
            return data, None

        _apply_op_and_broadcast(
            project_id, op,
            op_name="invitation.create", actor=user.get("sub", ""),
        )
        invitation = issued.get("invitation") or {}
        token = issued.get("token") or ""
        return {
            "invitation": invitations_mod.invitation_public_view(invitation),
            "token": token,
            "url": _invite_url(token),
            "expires_at": invitation.get("expires_at", ""),
            "note": (
                "Beacon project member への招待です。GitHub repo collaborator は別途 "
                "GitHub 側で `gh repo edit --add-collaborator <user>` 等で設定してください。"
            ),
        }

    @router.get("/api/projects/{project_id}/invitations")
    def list_invitations(project_id: str, user: dict = Depends(require_auth)):
        data = _load(project_id, user)
        if is_auth_enabled() and data.get("owner") != user.get("sub"):
            raise HTTPException(
                status_code=403,
                detail="Only project owner can view invitations",
            )
        return {
            "invitations": [
                invitations_mod.invitation_public_view(inv)
                for inv in invitations_mod.invitations_list(data)
                if not invitations_mod._is_expired(inv.get("expires_at", ""))
            ],
        }

    @router.delete("/api/projects/{project_id}/invitations/{invitation_id}")
    def cancel_invitation(project_id: str, invitation_id: str,
                          user: dict = Depends(require_auth)):
        def op(data: dict):
            if is_auth_enabled() and data.get("owner") != user.get("sub"):
                raise HTTPException(
                    status_code=403,
                    detail="Only project owner can cancel invitations",
                )
            try:
                removed = invitations_mod.invitation_cancel(data, invitation_id)
            except ValueError as e:
                raise HTTPException(status_code=404, detail=str(e))
            return data, {
                "status": "cancelled",
                "invitation": invitations_mod.invitation_public_view(removed),
            }

        return _apply_op_and_broadcast(
            project_id, op,
            op_name="invitation.cancel", actor=user.get("sub", ""),
        )

    @router.get("/api/invitations/{token}")
    def preview_invitation(token: str):
        pid, data, inv = _resolve_invitation_project(token)
        owner_id = data.get("owner") or ""
        owner_email = ""
        if owner_id:
            owner_data = db.get_user(owner_id)
            if owner_data:
                owner_email = owner_data.get("email", "")
        return {
            "project_id": pid,
            "project_name": data.get("name", ""),
            "role": inv.get("role", ""),
            "invited_email": inv.get("email", ""),
            "inviter_email": inv.get("invited_by_email", "") or owner_email,
            "expires_at": inv.get("expires_at", ""),
            "owner_email": owner_email,
        }

    @router.post("/api/invitations/{token}/accept")
    def accept_invitation(token: str, body: InvitationAccept,
                          user: dict = Depends(require_auth)):
        target_pid = invitations_mod.parse_token_project_id(token)
        if not target_pid:
            raise HTTPException(
                status_code=404,
                detail="Invitation token has no project context. Ask the inviter for a fresh link.",
            )
        caller_id = user.get("sub", "")
        caller_email = (user.get("email") or "").lower()
        display_name = (body.display_name or "").strip()

        accepted: dict = {}

        def op(data: dict):
            try:
                inv = invitations_mod.invitation_consume(data, token)
            except ValueError as e:
                raise HTTPException(status_code=404, detail=str(e))
            invitee_email = (inv.get("email") or "").lower()
            if caller_email and invitee_email and caller_email != invitee_email:
                data.setdefault("invitations", []).append(inv)
                raise HTTPException(
                    status_code=403,
                    detail=(
                        f"This invitation was issued to {invitee_email}, but you "
                        f"are signed in as {caller_email}. Sign in with the "
                        "invited account and try again."
                    ),
                )
            members = data.setdefault("members", [])
            if not isinstance(members, list):
                members = []
                data["members"] = members
            if data.get("owner") == caller_id:
                pass
            elif not any(m.get("user_id") == caller_id for m in members
                         if isinstance(m, dict)):
                members.append({
                    "user_id": caller_id,
                    "email": caller_email,
                    "role": inv.get("role", "viewer"),
                    "joined_at": invitations_mod._now_iso(),
                    "invited_by": inv.get("invited_by", ""),
                })
            accepted["invitation"] = inv
            return data, None

        _apply_op_and_broadcast(
            target_pid, op,
            op_name="invitation.accept", actor=caller_id,
        )

        if display_name:
            try:
                db.update_user(caller_id, {"display_name": display_name})
            except Exception:
                pass

        inv = accepted.get("invitation") or {}
        return {
            "status": "accepted",
            "project_id": target_pid,
            "role": inv.get("role", ""),
            "display_name": display_name,
            "next_step_url": f"/?project={target_pid}",
            "note": (
                "Beacon project に追加されました。GitHub repo の collaborator は "
                "別途 GitHub 側で設定が必要です (招待主に依頼してください)。"
            ),
        }

    @router.post("/api/projects/{project_id}/rehome")
    def rehome_project_endpoint(project_id: str, body: ProjectRehome,
                                user: dict = Depends(require_auth)):
        target_org_id = (body.org_id or "").strip()
        if not target_org_id:
            raise HTTPException(status_code=400, detail="org_id is required")
        _load_org_for_member(target_org_id, user)
        data, _role = _require_project_role(
            project_id, user, allowed=("owner",), hydrate_milestones=False)
        try:
            previous = org_mod.rehome_project(data, target_org_id)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        _save(project_id, data)
        return {
            "project_id": project_id,
            "org_id": target_org_id,
            "previous_org_id": previous,
        }

    @router.get("/api/projects/{project_id}/notes")
    def list_notes(project_id: str, user: dict = Depends(require_auth)):
        _load(project_id, user)
        return db.list_notes(project_id)

    @router.post("/api/projects/{project_id}/notes")
    def add_note(project_id: str, body: NoteCreate, user: dict = Depends(require_auth)):
        import datetime
        _load(project_id, user)
        note = {
            "ts": body.ts or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "text": body.text,
        }
        if body.context:
            note["context"] = body.context
        if body.session_id:
            note["session_id"] = body.session_id
        if body.target_ids:
            note["target_ids"] = body.target_ids
            note["target_id"] = body.target_id or body.target_ids[0]
        note_id = db.add_note(project_id, note)
        return {"note_id": note_id, **note}

    @router.delete("/api/projects/{project_id}/notes")
    def clear_notes(project_id: str, user: dict = Depends(require_auth)):
        data = _load(project_id, user)
        _require_write(data, user)
        db.clear_notes(project_id)
        return {"status": "cleared"}

    @router.put("/api/projects/{project_id}/sessions/{session_id}")
    def upsert_session(
        project_id: str,
        session_id: str,
        body: SessionUpsert,
        user: dict = Depends(require_auth),
    ):
        _load_meta_only(project_id, user)
        payload = {k: v for k, v in body.model_dump().items() if v is not None}
        _detail = bus_liveness.state_detail_for_declaration(
            payload.get("declared_state"), payload.get("state_detail"))
        if _detail is not None:
            payload["state_detail"] = _detail
        email = user.get("email", "")
        uid = user.get("sub", "")

        if uid:
            payload["user_id"] = uid

        if email and isinstance(payload.get("actor"), dict):
            payload["actor"] = {**payload["actor"], "email": email}

        if not payload and not email:
            return {"status": "noop"}
        if payload:
            db.upsert_session(project_id, session_id, payload)
        if email and not isinstance(payload.get("actor"), dict):
            db.stamp_session_actor_email(project_id, session_id, email)
        return {"status": "ok", "session_id": session_id}

    @router.get("/api/projects/{project_id}/sessions")
    def list_sessions(
        project_id: str,
        user_id: str = "",
        machine: str = "",
        agent: str = "",
        cwd: str = "",
        agent_kind: str = "",
        live_only: bool = False,
        since_minutes: int = 5,
        healthy_only: bool = False,
        user: dict = Depends(require_auth),
    ):
        _load(project_id, user)
        sessions = db.list_sessions(project_id)

        import datetime
        now_dt = datetime.datetime.now(datetime.timezone.utc)

        for s in sessions:
            _stamp_session_liveness(s, project_id, now_dt)

        if not (user_id or machine or agent or cwd or agent_kind or live_only or healthy_only):
            return sessions

        def _matches(s: dict) -> bool:
            actor = s.get("actor") or {}
            if user_id and actor.get("email", "") != user_id:
                return False
            if machine and actor.get("machine", "") != machine:
                return False
            if agent and actor.get("agent", "") != agent:
                return False
            if cwd and (s.get("cwd") or "") != cwd:
                return False
            if agent_kind and ((s.get("agent") or {}).get("kind") or "") != agent_kind:
                return False
            return True

        filtered = [s for s in sessions if _matches(s)]

        if live_only:
            cutoff = now_dt - datetime.timedelta(minutes=since_minutes)
            cutoff_iso = cutoff.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

            filtered = [s for s in filtered if _session_is_live(s, cutoff_iso)]

        if healthy_only:
            filtered = [s for s in filtered if s.get("live") is True]

        return filtered

    @router.put("/api/projects/{project_id}/session_logs/{session_id}")
    def upsert_session_log(
        project_id: str,
        session_id: str,
        body: SessionLogUpsert,
        user: dict = Depends(require_auth),
    ):
        _load(project_id, user)
        payload = {k: v for k, v in body.model_dump().items() if v is not None}
        if not payload:
            return {"status": "noop"}
        db.upsert_session_log(project_id, session_id, payload)
        return {"status": "ok", "session_id": session_id}

    @router.get("/api/projects/{project_id}/session_logs/{session_id}")
    def get_session_log(
        project_id: str,
        session_id: str,
        user: dict = Depends(require_auth),
    ):
        _load(project_id, user)
        doc = db.get_session_log(project_id, session_id)
        if doc is None:
            raise HTTPException(404, detail=f"session_log not found: {session_id}")
        return doc

    @router.get("/api/projects/{project_id}/session_logs")
    def list_session_logs(
        project_id: str,
        limit: int = 0,
        user: dict = Depends(require_auth),
    ):
        _load(project_id, user)
        return db.list_session_logs(project_id, limit=limit or None)

    @router.post("/api/projects/{project_id}/sessions/{session_id}/intent")
    def upsert_session_intent(
        project_id: str,
        session_id: str,
        body: SessionIntentUpsert,
        user: dict = Depends(require_auth),
    ):
        _load_meta_only(project_id, user)
        payload = body.model_dump(exclude_none=True)
        if not payload:
            return {"status": "noop"}
        db.upsert_session(project_id, session_id, {"intent": payload})
        return {"status": "ok", "session_id": session_id, "intent": payload}

    @router.get("/api/projects/{project_id}/retros")
    def list_retros(project_id: str, user: dict = Depends(require_auth)):
        return db.list_retros(project_id)

    @router.get("/api/projects/{project_id}/retros/{week}")
    def get_retro(project_id: str, week: str, user: dict = Depends(require_auth)):
        retro = db.get_retro(project_id, week)
        if retro is None:
            raise HTTPException(status_code=404, detail=f"Retro '{week}' not found")
        return retro

    @router.post("/api/projects/{project_id}/retros/{week}")
    def save_retro(project_id: str, week: str, body: RetroCreate,
                   user: dict = Depends(require_auth)):
        data = _load(project_id, user)
        _require_write(data, user)
        db.save_retro(project_id, week, body.content)
        return {"week": week, "status": "saved"}

    @router.get("/api/projects/{project_id}/search")
    def search_project(
        project_id: str,
        q: str = "",
        type: Optional[str] = None,
        status: Optional[str] = None,
        priority: Optional[str] = None,
        scope: str = "",
        ms: str = "",
        op: str = "",
        id: str = "",
        assignee: str = "",
        owner: str = "",
        from_: Optional[str] = Query(default=None, alias="from"),
        to: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
        user: dict = Depends(require_auth),
    ):
        import search as _search

        data = _load(project_id, user)
        documents = db.list_documents(project_id)

        def _split(s: Optional[str]) -> Optional[list[str]]:
            if not s:
                return None
            return [x.strip() for x in s.split(",") if x.strip()]

        return _search.search_project(
            data,
            documents,
            q=q,
            type=_split(type),
            status=_split(status),
            priority=_split(priority),
            scope=scope,
            ms=ms,
            op=op,
            id=id,
            assignee=assignee,
            owner=owner,
            from_date=from_ or "",
            to_date=to or "",
            limit=limit,
            offset=offset,
        )

    return router


def make_bus_gate_router(
    require_auth: Callable,
    *,
    _load: Callable,
    _load_meta_only: Callable,
    _require_project_role: Callable,
) -> APIRouter:
    for _name, _dep in (
        ("require_auth", require_auth), ("_load", _load),
        ("_load_meta_only", _load_meta_only),
        ("_require_project_role", _require_project_role),
    ):
        if not callable(_dep):
            raise TypeError(
                f"routers_projects.make_bus_gate_router: {_name} must be callable, "
                f"got {type(_dep).__name__} — pass a function, not a value."
            )

    router = APIRouter()

    @router.post("/api/projects/{project_id}/bus/envelope/check-task-add")
    def check_task_add_envelope(
        project_id: str,
        body: CheckTaskAddRequest,
        user: dict = Depends(require_auth),
    ):
        _require_project_role(project_id, user)
        if not body.target_ms:
            raise HTTPException(
                status_code=400,
                detail="target_ms required",
            )

        nonce_store = _get_envelope_nonce_store()
        parent_lookup = _get_envelope_parent_lookup()
        result = envelope_mod.verify(
            body.envelope,
            project_id=project_id,
            payload=body.payload or {},
            requested_action=envelope_mod.TASK_ADD_ACTION,
            nonce_store=nonce_store,
            parent_lookup=parent_lookup,
            sender_session_id="",
        )
        if not result.passed:
            return {
                "permit": "reject",
                "reason": result.rejection_reason or "envelope_verify_failed",
                "steps": result.steps,
            }

        tier = body.envelope.get("tier", "")
        if tier == envelope_mod.TIER_T1:
            return {"permit": "auto", "reason": "t1_unrestricted"}
        if tier == envelope_mod.TIER_T2:
            if envelope_mod.check_task_add_scope_match(
                body.envelope, body.target_ms,
            ):
                return {"permit": "auto", "reason": "t2_scope_match"}
            return {
                "permit": "propose",
                "reason": "t2_scope_mismatch_propose_to_ai",
            }
        return {"permit": "propose", "reason": "tier_not_eligible_for_auto"}


    @router.post("/api/projects/{project_id}/bus/envelope/issue")
    def issue_bus_envelope(
        project_id: str,
        body: EnvelopeIssueRequest,
        user: dict = Depends(require_auth),
    ):
        _require_project_role(project_id, user, allowed=("owner", "editor"))
        issuer = user.get("email") or user.get("sub") or "dev"
        try:
            env = envelope_mod.issue_envelope(
                tier=body.tier,
                issuer=issuer,
                project_id=project_id,
                actions_authorized=body.actions_authorized,
                data_class=body.data_class,
                scope=body.scope,
                conversation_id=body.conversation_id,
                in_reply_to=body.in_reply_to,
                chain_depth=body.chain_depth,
                ttl_seconds=body.ttl_seconds,
                consent_claim=body.recipient_confirmed,
            )
        except ValueError as e:
            raise HTTPException(status_code=400,
                                detail=f"envelope issuance rejected: {e}")
        return env


    @router.get("/api/projects/{project_id}/bus/audit")
    def list_bus_audit(
        project_id: str,
        since: str = "",
        limit: int = 100,
        user: dict = Depends(require_auth),
    ):
        _require_project_role(project_id, user)
        return db.list_bus_audit(project_id, since=since, limit=limit)


    @router.get("/api/projects/{project_id}/dm/pending")
    def list_pending_dm_actions(
        project_id: str,
        receiver_user_id: str = "",
        limit: int = 100,
        user: dict = Depends(require_auth),
    ):
        _load_meta_only(project_id, user)
        return db.list_pending_approvals(
            project_id,
            receiver_user_id=(receiver_user_id or None),
            limit=limit,
        )


    @router.get("/api/projects/{project_id}/dm/approval/history")
    def list_dm_approval_history(
        project_id: str,
        limit: int = 50,
        user: dict = Depends(require_auth),
    ):
        _load(project_id, user)
        capped = max(1, min(int(limit or 50), 500))
        return db.list_decided_approvals(project_id, limit=capped)


    @router.post("/api/projects/{project_id}/dm/approval/{event_id}")
    def respond_dm_approval(
        project_id: str,
        event_id: str,
        body: DMRespondBody,
        user: dict = Depends(require_auth),
    ):
        _load(project_id, user)
        decision = (body.decision or "").strip().lower()
        if decision not in ("approve", "deny"):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"invalid decision {body.decision!r}; "
                    "expected 'approve' or 'deny'"
                ),
            )
        target_status = "approved" if decision == "approve" else "denied"

        caller_uid = user.get("sub") or ""

        existing = db.get_bus_event_approval(project_id, event_id)
        if existing is None:
            raise HTTPException(
                status_code=404,
                detail=(
                    f"no pending approval found for event_id={event_id!r} "
                    f"in project={project_id!r} (the envelope may be legacy / "
                    "auto-allowed, or the event_id is wrong)"
                ),
            )

        receiver_uid = existing.get("receiver_user_id") or ""
        sender_uid = existing.get("sender_user_id") or ""

        if caller_uid and receiver_uid and caller_uid != receiver_uid:
            raise HTTPException(
                status_code=403,
                detail=(
                    f"event_id={event_id!r} is addressed to a different user; "
                    "only the intended receiver can approve or deny"
                ),
            )

        current_status = existing.get("approval_status") or ""

        if current_status in ("approved", "denied"):
            if (existing.get("decision_by") == caller_uid
                    and current_status == target_status):
                return existing
            raise HTTPException(
                status_code=409,
                detail=(
                    f"event_id={event_id!r} already decided as "
                    f"{current_status!r} by {existing.get('decision_by')!r} "
                    f"at {existing.get('decision_at')!r}; cannot change to "
                    f"{target_status!r}"
                ),
            )

        if current_status == "auto":
            raise HTTPException(
                status_code=409,
                detail=(
                    f"event_id={event_id!r} is in auto-allowed state and does "
                    "not require an explicit decision"
                ),
            )

        now = datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        )
        row = db.put_bus_event_approval(
            project_id,
            event_id,
            approval_status=target_status,
            sender_user_id=sender_uid,
            receiver_user_id=receiver_uid,
            decision_by=caller_uid,
            decision_at=now,
        )

        try:
            db.append_decision_event(
                project_id,
                decision_event_mod.decision_event_from_scope_approval(
                    decision=decision,
                    decider_user_id=caller_uid,
                    event_id=event_id,
                    context=body.context or "",
                    rationale=body.rationale or None,
                    agent=decision_event_mod.agent_from_claims(user),
                ),
            )
        except Exception as _dec_exc:
            logging.getLogger(__name__).warning(
                "append_decision_event (scope-approval) failed for event_id=%s: %s",
                event_id, _dec_exc,
            )

        if decision == "deny":
            try:
                original_event = db.get_bus_event(project_id, event_id)
                if original_event is None:
                    logging.warning(
                        "e-1717: original bus_event %s not found in project %s "
                        "for denied-reply chain; skipping reply append",
                        event_id, project_id,
                    )
                else:
                    sender_session_id = (
                        original_event.get("sender_session_id") or ""
                    )
                    if not sender_session_id:
                        logging.warning(
                            "e-1717: original bus_event %s has no "
                            "sender_session_id; skipping denied-reply chain",
                            event_id,
                        )
                    else:
                        receiver_ident = (
                            user.get("email") or user.get("sub") or ""
                        )
                        if len(receiver_ident) > 32:
                            receiver_ident = receiver_ident[:32]

                        original_envelope = (
                            original_event.get("envelope") or {}
                        )
                        parent_chain_depth = (
                            original_envelope.get("chain_depth") or 0
                        )
                        parent_conversation = (
                            original_envelope.get("conversation_id") or None
                        )

                        reply_issuer = (
                            user.get("email") or user.get("sub") or "server"
                        )
                        reply_envelope = envelope_mod.issue_envelope(
                            tier=envelope_mod.TIER_T5,
                            issuer=reply_issuer,
                            project_id=project_id,
                            actions_authorized=[],
                            scope=None,
                            conversation_id=parent_conversation,
                            in_reply_to=event_id,
                            chain_depth=int(parent_chain_depth) + 1,
                        )
                        reply_payload = {
                            "kind": "deny",
                            "status": "denied_by_receiver",
                            "ack": receiver_ident,
                        }
                        reply_data = {
                            "channel": "dm",
                            "sender_session_id": "",
                            "payload": {
                                **reply_payload,
                                "recipient_session_id": sender_session_id,
                                "in_reply_to": event_id,
                            },
                            "delivery": "notify-user-only",
                            "envelope": reply_envelope,
                            "created_at": datetime.datetime.now(
                                datetime.timezone.utc
                            ).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                        }
                        db.append_bus_event(project_id, reply_data)
            except Exception as exc:
                logging.warning(
                    "e-1717: denied-reply chain append failed for event_id=%s "
                    "in project=%s: %s (deny decision is recorded; sender AI "
                    "will not receive auto-notification this round)",
                    event_id, project_id, exc,
                )

        return row

    return router


def make_bus_delivery_router(
    require_auth: Callable,
    *,
    _load: Callable,
    _load_meta_only: Callable,
    _apply_dm_payload_visibility: Callable,
    _caller_uid: Callable,
    _bus_event_addressed_to: Callable,
) -> APIRouter:
    for _name, _dep in (
        ("require_auth", require_auth),
        ("_load", _load),
        ("_load_meta_only", _load_meta_only),
        ("_apply_dm_payload_visibility", _apply_dm_payload_visibility),
        ("_caller_uid", _caller_uid),
        ("_bus_event_addressed_to", _bus_event_addressed_to),
    ):
        if not callable(_dep):
            raise TypeError(
                f"routers_projects.make_bus_delivery_router: {_name} must be callable, "
                f"got {type(_dep).__name__} — pass a function, not a value."
            )

    router = APIRouter()

    @router.get("/api/projects/{project_id}/bus")
    def list_bus_events(
        project_id: str,
        since: str = "",
        channel: str = "",
        limit: int = 100,
        user: dict = Depends(require_auth),
    ):
        _load_meta_only(project_id, user)
        events = db.list_bus_events(
            project_id, since=since, channel=channel, limit=limit,
        )
        return _apply_dm_payload_visibility(project_id, events, _caller_uid(user))

    @router.get("/api/projects/{project_id}/bus/unread")
    def list_unread_bus_events(
        project_id: str,
        recipient_id: str,
        channel: str = "",
        limit: int = 100,
        since: str = "",
        user: dict = Depends(require_auth),
    ):
        _load_meta_only(project_id, user)
        if not since:
            cursor = db.get_bus_cursor(project_id, recipient_id)
            since = cursor.get("last_seen_at", "")
        raw_limit = min(max(limit * 4, limit), 400) if limit else 400
        caller_uid = _caller_uid(user)
        filtered, frontier = _walk_unread_events(
            db.list_bus_events,
            lambda e: _bus_event_addressed_to(e, recipient_id, caller_uid),
            project_id=project_id, since=since, channel=channel,
            raw_limit=raw_limit, limit=limit,
        )
        visible = _apply_dm_payload_visibility(project_id, filtered, caller_uid)
        headers = {_UNREAD_FRONTIER_HEADER: frontier} if frontier else None
        return JSONResponse(content=visible, headers=headers)

    @router.post("/api/projects/{project_id}/bus/cursors/{recipient_id}")
    def advance_bus_cursor(
        project_id: str,
        recipient_id: str,
        body: BusCursorAdvance,
        user: dict = Depends(require_auth),
    ):
        _load_meta_only(project_id, user)
        return db.advance_bus_cursor(project_id, recipient_id, body.last_seen_at)

    @router.get("/api/projects/{project_id}/bus/cursors/{recipient_id}")
    def get_bus_cursor(
        project_id: str,
        recipient_id: str,
        user: dict = Depends(require_auth),
    ):
        _load_meta_only(project_id, user)
        return db.get_bus_cursor(project_id, recipient_id)

    @router.post("/api/projects/{project_id}/bus/{event_id}/ack")
    def ack_bus_event_receipt(
        project_id: str,
        event_id: str,
        body: BusEventReceiptAck,
        user: dict = Depends(require_auth),
    ):
        _load_meta_only(project_id, user)
        stage = body.stage
        if stage not in _RECEIPT_STAGES:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"invalid stage {stage!r}; expected one of "
                    f"{_RECEIPT_STAGES}"
                ),
            )
        result = db.set_bus_event_receipt(
            project_id, event_id, stage, body.recipient_session_id,
        )
        if result is None:
            raise HTTPException(
                status_code=404,
                detail=f"bus event {event_id!r} not found",
            )
        return result

    @router.get("/api/projects/{project_id}/bus/{event_id}")
    def get_bus_event(
        project_id: str,
        event_id: str,
        user: dict = Depends(require_auth),
    ):
        _load(project_id, user)
        event = db.find_bus_event(project_id, event_id)
        if event is None:
            raise HTTPException(
                status_code=404,
                detail=f"bus event {event_id!r} not found",
            )
        redacted = _apply_dm_payload_visibility(project_id, [event], _caller_uid(user))
        return redacted[0]

    return router
