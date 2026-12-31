from __future__ import annotations

import _libpath
import idempotency as _idem

import logging
import os

from google.cloud import firestore

logger = logging.getLogger(__name__)

_db: firestore.Client | None = None

PROJECT_ID = os.environ.get("BEACON_GCP_PROJECT_ID") or None

_ENV = os.environ.get("BEACON_ENV", "dev")
COLLECTION = "projects" if _ENV == "prod" else "projects-dev"
USERS_COLLECTION = "users" if _ENV == "prod" else "users-dev"
ORGS_COLLECTION = "organizations" if _ENV == "prod" else "organizations-dev"


def get_db() -> firestore.Client:
    global _db
    if _db is None:
        _db = firestore.Client(project=PROJECT_ID) if PROJECT_ID else firestore.Client()
    return _db


def get_project(project_id: str) -> dict | None:
    doc = get_db().collection(COLLECTION).document(project_id).get()
    if not doc.exists:
        return None
    return doc.to_dict()


def save_project(project_id: str, data: dict) -> None:
    get_db().collection(COLLECTION).document(project_id).set(data)


def get_project_deadline_scope(project_id: str) -> dict | None:
    return get_project(project_id)


def save_deadline_reminder_marks(project_id: str, marks: list,
                                 now_iso: str) -> int:
    import deadline_marks
    return deadline_marks.save_marks_whole_doc(
        get_project(project_id), marks, now_iso,
        lambda doc: save_project(project_id, doc))


def list_projects(user_id: str | None = None, include_archived: bool = False) -> list[dict]:
    query = get_db().collection(COLLECTION)
    docs = query.stream()
    _email_cache: dict[str, str] = {}

    def _resolve_owner_email(owner_uid: str) -> str:
        if not owner_uid:
            return ""
        if owner_uid in _email_cache:
            return _email_cache[owner_uid]
        try:
            owner_doc = get_user(owner_uid) or {}
            email = owner_doc.get("email") or ""
        except Exception:
            email = ""
        _email_cache[owner_uid] = email
        return email

    result = []
    for doc in docs:
        data = doc.to_dict()
        if not include_archived and data.get("archived"):
            continue
        if user_id:
            owner = data.get("owner")
            if not owner:
                logger.warning(
                    "list_projects: skipping ownerless project %s "
                    "(user %s asked, deny-by-default)",
                    doc.id, user_id,
                )
                continue
            members = [m.get("user_id") for m in data.get("members", [])]
            if owner != user_id and user_id not in members:
                continue
        owner_uid = data.get("owner") or ""
        row = {
            "project_id": doc.id,
            "name": data.get("name", ""),
            "objective": data.get("objective", ""),
            "archived": data.get("archived", False),
            "owner": owner_uid,
            "owner_email": _resolve_owner_email(owner_uid),
        }
        result.append(row)
    return result


def get_user(user_id: str) -> dict | None:
    doc = get_db().collection(USERS_COLLECTION).document(user_id).get()
    return doc.to_dict() if doc.exists else None


def get_or_create_user(user_id: str, email: str) -> dict:
    import datetime

    doc_ref = get_db().collection(USERS_COLLECTION).document(user_id)
    doc = doc_ref.get()
    if doc.exists:
        user_data = doc.to_dict()
        if user_data.get("email") != email:
            doc_ref.update({"email": email})
            user_data["email"] = email
        return user_data

    user_data = {
        "email": email,
        "role": "user",
        "created_at": datetime.datetime.now().isoformat(),
    }
    doc_ref.set(user_data)
    return user_data


def list_users() -> list[dict]:
    docs = get_db().collection(USERS_COLLECTION).stream()
    return [{"user_id": doc.id, **doc.to_dict()} for doc in docs]


def update_user(user_id: str, updates: dict) -> bool:
    doc_ref = get_db().collection(USERS_COLLECTION).document(user_id)
    if not doc_ref.get().exists:
        return False
    doc_ref.update(updates)
    return True


def delete_user(user_id: str) -> bool:
    doc_ref = get_db().collection(USERS_COLLECTION).document(user_id)
    if not doc_ref.get().exists:
        return False
    doc_ref.delete()
    return True


def list_all_projects() -> list[dict]:
    import datetime
    import occupation
    docs = get_db().collection(COLLECTION).stream()
    result = []
    for doc in docs:
        data = doc.to_dict()
        result.append({
            "project_id": doc.id,
            "name": data.get("name", ""),
            "owner": data.get("owner", ""),
            "member_count": len(data.get("members", [])),
            "milestone_count": len(data.get("milestones", [])),
            "target_count": occupation.project_target_count(data),
            "updated_at": data.get("updated_at", ""),
        })
    return result


def _delete_subcollection(col_ref) -> None:
    for doc in col_ref.stream():
        doc.reference.delete()


def delete_project(project_id: str) -> bool:
    doc_ref = get_db().collection(COLLECTION).document(project_id)
    if not doc_ref.get().exists:
        return False
    for subcol_name in ("documents", "retros", "members", "triggers", "notes",
                        "changelog", "operation_envelopes", "machine_keys"):
        _delete_subcollection(doc_ref.collection(subcol_name))
    doc_ref.delete()
    return True


def find_user_by_email(email: str) -> tuple[str, dict] | None:
    docs = (
        get_db()
        .collection(USERS_COLLECTION)
        .where("email", "==", email)
        .limit(1)
        .stream()
    )
    for doc in docs:
        return doc.id, doc.to_dict()
    return None


RETRO_SUBCOLLECTION = "retros"


def list_retros(project_id: str) -> list[dict]:
    docs = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(RETRO_SUBCOLLECTION)
        .order_by("week", direction=firestore.Query.DESCENDING)
        .stream()
    )
    return [{"week": doc.id, **doc.to_dict()} for doc in docs]


def get_retro(project_id: str, week: str) -> dict | None:
    doc = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(RETRO_SUBCOLLECTION)
        .document(week)
        .get()
    )
    if not doc.exists:
        return None
    return {"week": doc.id, **doc.to_dict()}


DOCS_SUBCOLLECTION = "documents"
DOC_REVISIONS_SUBCOLLECTION = "document_revisions"


def list_documents(project_id: str) -> list[dict]:
    docs = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(DOCS_SUBCOLLECTION)
        .order_by("updated_at", direction=firestore.Query.DESCENDING)
        .stream()
    )
    result = []
    for doc in docs:
        data = doc.to_dict()
        if data.get("deleted"):
            continue
        milestone = data.get("milestone") or _extract_frontmatter_field(
            data.get("content", ""), "milestone"
        )
        operation = data.get("operation") or _extract_frontmatter_field(
            data.get("content", ""), "operation"
        )
        target = data.get("target") or _extract_frontmatter_field(
            data.get("content", ""), "target"
        )
        trek_id = data.get("trek_id") or _extract_frontmatter_field(
            data.get("content", ""), "trek_id"
        )
        entry = {
            "doc_id": doc.id,
            "title": data.get("title", ""),
            "scope": data.get("scope", "memo"),
            "updated_at": data.get("updated_at", ""),
        }
        if milestone:
            entry["milestone"] = milestone
        if operation:
            entry["operation"] = operation
        if target:
            entry["target"] = target
        if trek_id:
            entry["trek_id"] = trek_id
        result.append(entry)
    return result


def get_document(project_id: str, doc_id: str) -> dict | None:
    doc = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(DOCS_SUBCOLLECTION)
        .document(doc_id)
        .get()
    )
    if not doc.exists:
        return None
    return {"doc_id": doc.id, **doc.to_dict()}


def _extract_frontmatter_field(content: str, field: str, default: str = "") -> str:
    if not content.startswith("---"):
        return default
    end = content.find("\n---", 3)
    if end == -1:
        return default
    for line in content[4:end].split("\n"):
        line = line.strip()
        if line.startswith(f"{field}:"):
            return line.split(":", 1)[1].strip()
    return default


def _extract_scope(content: str) -> str:
    val = _extract_frontmatter_field(content, "scope", "memo")
    return val if val in ("core", "spec", "memo") else "memo"


def save_document(project_id: str, doc_id: str, title: str, content: str,
                  scope: str | None = None, updated_by: str = "unknown") -> str:
    import datetime
    resolved_scope = scope if scope in ("core", "spec", "memo") else _extract_scope(content)
    milestone = _extract_frontmatter_field(content, "milestone")
    trek_id = _extract_frontmatter_field(content, "trek_id")

    operation = _extract_frontmatter_field(content, "operation")

    col = get_db().collection(COLLECTION).document(project_id).collection(DOCS_SUBCOLLECTION)
    data = {
        "title": title,
        "content": content,
        "scope": resolved_scope,
        "updated_at": datetime.datetime.now().isoformat(),
        "updated_by": updated_by,
    }
    if milestone:
        data["milestone"] = milestone
    if operation:
        data["operation"] = operation
    if trek_id:
        data["trek_id"] = trek_id

    if doc_id:
        doc_ref = col.document(doc_id)
        existing = doc_ref.get()
        if existing.exists:
            rev_col = doc_ref.collection(DOC_REVISIONS_SUBCOLLECTION)
            existing_data = existing.to_dict()
            rev_docs = rev_col.order_by("rev", direction="DESCENDING").limit(1).stream()
            last_rev = 0
            for r in rev_docs:
                last_rev = r.to_dict().get("rev", 0)
            rev_col.add({
                "rev": last_rev + 1,
                "content": existing_data.get("content", ""),
                "title": existing_data.get("title", ""),
                "ts": existing_data.get("updated_at", ""),
                "saved_by": existing_data.get("updated_by", "unknown"),
            })
        doc_ref.set(data)
        return doc_id
    else:
        ref = col.add(data)
        return ref[1].id


def list_document_revisions(project_id: str, doc_id: str) -> list:
    revs = (
        get_db()
        .collection(COLLECTION).document(project_id)
        .collection(DOCS_SUBCOLLECTION).document(doc_id)
        .collection(DOC_REVISIONS_SUBCOLLECTION)
        .order_by("rev", direction="DESCENDING")
        .stream()
    )
    return [{"rev": r.to_dict().get("rev"), "ts": r.to_dict().get("ts"), "saved_by": r.to_dict().get("saved_by")} for r in revs]


def get_document_revision(project_id: str, doc_id: str, rev: int) -> dict | None:
    revs = (
        get_db()
        .collection(COLLECTION).document(project_id)
        .collection(DOCS_SUBCOLLECTION).document(doc_id)
        .collection(DOC_REVISIONS_SUBCOLLECTION)
        .where("rev", "==", rev)
        .limit(1)
        .stream()
    )
    for r in revs:
        d = r.to_dict()
        return {"rev": d.get("rev"), "content": d.get("content", ""), "title": d.get("title", ""), "ts": d.get("ts"), "saved_by": d.get("saved_by")}
    return None


def delete_document(project_id: str, doc_id: str, deleted_by: str = "unknown",
                    reason: str = "") -> bool:
    import datetime
    doc_ref = (
        get_db()
        .collection(COLLECTION).document(project_id)
        .collection(DOCS_SUBCOLLECTION)
        .document(doc_id)
    )
    doc = doc_ref.get()
    if not doc.exists:
        return False
    update = {
        "deleted": True,
        "deleted_at": datetime.datetime.now().isoformat(),
        "deleted_by": deleted_by,
        "restored_at": firestore.DELETE_FIELD,
        "restored_by": firestore.DELETE_FIELD,
        "restore_reason": firestore.DELETE_FIELD,
    }
    if reason:
        update["trash_reason"] = reason
    else:
        update["trash_reason"] = firestore.DELETE_FIELD
    doc_ref.update(update)
    return True


def sweep_trashed_documents(project_id: str, *, days: int = 30,
                            dry_run: bool = False) -> list[str]:
    import datetime
    cutoff_iso = (datetime.datetime.now()
                  - datetime.timedelta(days=max(1, days))).isoformat()
    col = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(DOCS_SUBCOLLECTION)
    )
    snaps = col.where("deleted", "==", True).stream()
    purged: list[str] = []
    for snap in snaps:
        data = snap.to_dict() or {}
        deleted_at = data.get("deleted_at", "")
        if not deleted_at or deleted_at >= cutoff_iso:
            continue
        purged.append(snap.id)
        if not dry_run:
            _delete_subcollection(
                snap.reference.collection(DOC_REVISIONS_SUBCOLLECTION)
            )
            snap.reference.delete()
    return purged


ACTIVE_CLAIMS_SUBCOLLECTION = "active_claims"


def list_active_claims(project_id: str) -> list[dict]:
    docs = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(ACTIVE_CLAIMS_SUBCOLLECTION)
        .stream()
    )
    out = []
    for doc in docs:
        data = doc.to_dict() or {}
        data.setdefault("claim_id", doc.id)
        out.append(data)
    out.sort(key=lambda r: r.get("issued_at") or "")
    return out


def get_active_claim(project_id: str, claim_id: str) -> dict | None:
    doc = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(ACTIVE_CLAIMS_SUBCOLLECTION)
        .document(claim_id)
        .get()
    )
    if not doc.exists:
        return None
    data = doc.to_dict() or {}
    data.setdefault("claim_id", doc.id)
    return data


def save_active_claim(project_id: str, claim_id: str, payload: dict) -> str:
    if not claim_id:
        raise ValueError("claim_id is required")
    if not isinstance(payload, dict):
        raise TypeError("payload must be a dict")
    body = dict(payload)
    body["claim_id"] = claim_id
    (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(ACTIVE_CLAIMS_SUBCOLLECTION)
        .document(claim_id)
        .set(body)
    )
    return claim_id


def delete_active_claim(project_id: str, claim_id: str) -> bool:
    doc_ref = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(ACTIVE_CLAIMS_SUBCOLLECTION)
        .document(claim_id)
    )
    if not doc_ref.get().exists:
        return False
    doc_ref.delete()
    return True


CHANGELOG_SUBCOLLECTION = "changelog"


def append_changelog(project_id: str, entry: dict) -> str:
    import datetime
    import secrets

    now = datetime.datetime.now(datetime.timezone.utc)
    doc_id = now.strftime("%Y%m%dT%H%M%S.%f") + "-" + secrets.token_hex(2)

    payload = dict(entry)
    payload.setdefault("ts", now.strftime("%Y-%m-%dT%H:%M:%S.%fZ"))

    try:
        (
            get_db()
            .collection(COLLECTION)
            .document(project_id)
            .collection(CHANGELOG_SUBCOLLECTION)
            .document(doc_id)
            .set(payload)
        )
        return doc_id
    except Exception:
        return ""


def list_changelog(project_id: str, *, since: str | None = None,
                   limit: int = 100) -> list[dict]:
    limit = max(1, min(500, int(limit)))
    col = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(CHANGELOG_SUBCOLLECTION)
    )
    query = col.order_by("ts", direction=firestore.Query.DESCENDING).limit(limit)
    if since:
        query = (
            col.where("ts", ">", since)
            .order_by("ts", direction=firestore.Query.DESCENDING)
            .limit(limit)
        )
    out = []
    for doc in query.stream():
        data = doc.to_dict() or {}
        data["id"] = doc.id
        out.append(data)
    return out


NOTES_SUBCOLLECTION = "notes"


def add_note(project_id: str, note: dict) -> str:
    col = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(NOTES_SUBCOLLECTION)
    )
    ref = col.add(note)
    return ref[1].id


def list_notes(project_id: str) -> list[dict]:
    docs = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(NOTES_SUBCOLLECTION)
        .order_by("ts")
        .stream()
    )
    return [doc.to_dict() for doc in docs]


def clear_notes(project_id: str) -> None:
    col = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(NOTES_SUBCOLLECTION)
    )
    _delete_subcollection(col)


BUS_EVENTS_SUBCOLLECTION = "bus_events"


def append_bus_event(project_id: str, data: dict) -> str:
    col = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(BUS_EVENTS_SUBCOLLECTION)
    )
    ref = col.add(data)
    return ref[1].id


def get_bus_event(project_id: str, event_id: str) -> dict | None:
    doc = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(BUS_EVENTS_SUBCOLLECTION)
        .document(event_id)
        .get()
    )
    if not doc.exists:
        return None
    return {"event_id": doc.id, **(doc.to_dict() or {})}


BUS_CURSORS_SUBCOLLECTION = "bus_cursors"


def get_bus_cursor(project_id: str, recipient_id: str) -> dict:
    doc = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(BUS_CURSORS_SUBCOLLECTION)
        .document(recipient_id)
        .get()
    )
    return doc.to_dict() or {} if doc.exists else {}


def advance_bus_cursor(project_id: str, recipient_id: str,
                       last_seen_at: str) -> dict:
    import datetime
    ref = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(BUS_CURSORS_SUBCOLLECTION)
        .document(recipient_id)
    )
    snap = ref.get()
    existing = snap.to_dict() if snap.exists else None
    existing_seen = (existing or {}).get("last_seen_at", "")
    if existing_seen and last_seen_at <= existing_seen:
        return dict(existing or {})
    now = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )
    data = {"last_seen_at": last_seen_at, "updated_at": now}
    ref.set(data, merge=True)
    return data


BUS_NONCES_SUBCOLLECTION = "bus_nonces"
BUS_AUDIT_SUBCOLLECTION = "bus_audit"


def check_and_record_bus_nonce(project_id: str, nonce: str,
                               expires_at: str) -> bool:
    import datetime
    db = get_db()
    ref = (
        db.collection(COLLECTION)
        .document(project_id)
        .collection(BUS_NONCES_SUBCOLLECTION)
        .document(nonce)
    )

    @firestore.transactional
    def _txn(tx):
        snap = ref.get(transaction=tx)
        if snap.exists:
            return False
        tx.set(ref, {
            "nonce": nonce,
            "expires_at": expires_at,
            "recorded_at": datetime.datetime.now(datetime.timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%S.%fZ"
            ),
        })
        return True

    return _txn(db.transaction())


def set_bus_event_receipt(project_id: str, event_id: str, stage: str,
                          recipient_session_id: str) -> dict | None:
    import datetime
    if stage not in ("delivered", "opened"):
        raise ValueError(f"set_bus_event_receipt: invalid stage {stage!r}")
    ts_field = f"{stage}_at"
    by_field = f"{stage}_by"
    db = get_db()
    ref = (
        db.collection(COLLECTION)
        .document(project_id)
        .collection(BUS_EVENTS_SUBCOLLECTION)
        .document(event_id)
    )

    @firestore.transactional
    def _txn(tx):
        snap = ref.get(transaction=tx)
        if not snap.exists:
            return None
        data = snap.to_dict() or {}
        existing_ts = data.get(ts_field)
        if existing_ts:
            return _idem.disclose({
                "event_id": event_id,
                "stage": stage,
                "timestamp": existing_ts,
                "by": data.get(by_field, ""),
            }, no_op=True, legacy="already_set")
        now = datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        )
        tx.update(ref, {ts_field: now, by_field: recipient_session_id})
        return _idem.disclose({
            "event_id": event_id,
            "stage": stage,
            "timestamp": now,
            "by": recipient_session_id,
        }, no_op=False, legacy="already_set")

    return _txn(db.transaction())


def find_bus_event(project_id: str, event_id: str) -> dict | None:
    doc = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(BUS_EVENTS_SUBCOLLECTION)
        .document(event_id)
        .get()
    )
    if not doc.exists:
        return None
    return {"event_id": doc.id, **doc.to_dict()}


def append_bus_audit(project_id: str, record: dict) -> str:
    col = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(BUS_AUDIT_SUBCOLLECTION)
    )
    ref = col.add(record)
    return ref[1].id


def list_bus_audit(project_id: str, *, since: str = "",
                   limit: int = 100) -> list[dict]:
    q = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(BUS_AUDIT_SUBCOLLECTION)
        .order_by("received_at")
    )
    if since:
        q = q.where("received_at", ">", since)
    if limit:
        q = q.limit(limit)
    return [{"audit_id": doc.id, **doc.to_dict()} for doc in q.stream()]


def list_bus_events(project_id: str, since: str = "", channel: str = "",
                    limit: int = 100) -> list[dict]:
    q = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(BUS_EVENTS_SUBCOLLECTION)
        .order_by("created_at")
    )
    if since:
        q = q.where("created_at", ">", since)
    fetch_cap = (limit * 5) if (limit and channel) else limit
    if fetch_cap:
        q = q.limit(fetch_cap)
    rows = [{"event_id": doc.id, **doc.to_dict()} for doc in q.stream()]
    if channel:
        rows = [r for r in rows if r.get("channel") == channel]
    if limit:
        rows = rows[:limit]
    return rows


BUS_EVENT_APPROVALS_SUBCOLLECTION = "bus_event_approvals"

_BUS_EVENT_APPROVAL_STATUSES = ("pending", "approved", "denied", "auto")


def get_bus_event_approval(project_id: str, event_id: str) -> dict | None:
    doc = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(BUS_EVENT_APPROVALS_SUBCOLLECTION)
        .document(event_id)
        .get()
    )
    if not doc.exists:
        return None
    return {"event_id": doc.id, **(doc.to_dict() or {})}


def put_bus_event_approval(project_id: str, event_id: str, *,
                           approval_status: str,
                           sender_user_id: str,
                           receiver_user_id: str,
                           decision_by: str | None = None,
                           decision_at: str | None = None) -> dict:
    import datetime
    if approval_status not in _BUS_EVENT_APPROVAL_STATUSES:
        raise ValueError(
            f"put_bus_event_approval: invalid approval_status "
            f"{approval_status!r} (allowed: {_BUS_EVENT_APPROVAL_STATUSES})"
        )
    now = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )
    ref = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(BUS_EVENT_APPROVALS_SUBCOLLECTION)
        .document(event_id)
    )
    snap = ref.get()
    existing = snap.to_dict() if snap.exists else None
    if existing:
        created_at = existing.get("created_at") or now
    else:
        created_at = now
    data = {
        "approval_status": approval_status,
        "decision_by": decision_by,
        "decision_at": decision_at,
        "created_at": created_at,
        "sender_user_id": sender_user_id,
        "receiver_user_id": receiver_user_id,
    }
    ref.set(data)
    return {"event_id": event_id, **data}


def list_pending_approvals(project_id: str, *,
                           receiver_user_id: str | None = None,
                           limit: int = 100) -> list[dict]:
    q = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(BUS_EVENT_APPROVALS_SUBCOLLECTION)
        .where("approval_status", "==", "pending")
        .order_by("created_at")
    )
    fetch_cap = (limit * 5) if (limit and receiver_user_id) else limit
    if fetch_cap:
        q = q.limit(fetch_cap)
    rows = [{"event_id": doc.id, **(doc.to_dict() or {})} for doc in q.stream()]
    if receiver_user_id:
        rows = [r for r in rows if r.get("receiver_user_id") == receiver_user_id]
    if limit:
        rows = rows[:limit]
    return rows


def list_decided_approvals(project_id: str, *, limit: int = 50) -> list[dict]:
    out: list[dict] = []
    for status in ("approved", "denied"):
        q = (
            get_db()
            .collection(COLLECTION)
            .document(project_id)
            .collection(BUS_EVENT_APPROVALS_SUBCOLLECTION)
            .where("approval_status", "==", status)
        )
        for doc in q.stream():
            out.append({"event_id": doc.id, **(doc.to_dict() or {})})
    def _sort_key(r: dict) -> str:
        return r.get("decision_at") or r.get("created_at") or ""
    out.sort(key=_sort_key, reverse=True)
    if limit:
        out = out[:limit]
    return out


MACHINE_KEYS_SUBCOLLECTION = "machine_keys"


def save_machine_key(project_id: str, record: dict) -> dict:
    (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(MACHINE_KEYS_SUBCOLLECTION)
        .document(record["key_id"])
        .set(record)
    )
    return record


def get_machine_key(project_id: str, key_id: str) -> dict | None:
    doc = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(MACHINE_KEYS_SUBCOLLECTION)
        .document(key_id)
        .get()
    )
    if not doc.exists:
        return None
    return doc.to_dict()


def list_machine_keys(project_id: str) -> list[dict]:
    docs = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(MACHINE_KEYS_SUBCOLLECTION)
        .stream()
    )
    rows = [doc.to_dict() for doc in docs]
    rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
    return rows


def revoke_machine_key(project_id: str, key_id: str,
                       revoked_at: str) -> dict | None:
    ref = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(MACHINE_KEYS_SUBCOLLECTION)
        .document(key_id)
    )
    snap = ref.get()
    if not snap.exists:
        return None
    existing = snap.to_dict() or {}
    if existing.get("revoked_at"):
        return existing
    ref.update({"revoked_at": revoked_at})
    return {**existing, "revoked_at": revoked_at}


SESSIONS_SUBCOLLECTION = "sessions"


def upsert_session(project_id: str, session_id: str, data: dict) -> None:
    (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(SESSIONS_SUBCOLLECTION)
        .document(session_id)
        .set(data, merge=True)
    )


def stamp_session_actor_email(project_id: str, session_id: str,
                              email: str) -> None:
    if not email:
        return
    ref = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(SESSIONS_SUBCOLLECTION)
        .document(session_id)
    )
    try:
        ref.update({"actor.email": email})
    except Exception:
        ref.set({"actor": {"email": email}}, merge=True)


def list_sessions(project_id: str) -> list[dict]:
    docs = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(SESSIONS_SUBCOLLECTION)
        .order_by("last_active", direction=firestore.Query.DESCENDING)
        .stream()
    )
    return [{**doc.to_dict(), "session_id": doc.id} for doc in docs]


SESSION_LOGS_SUBCOLLECTION = "session_logs"


MACHINES_SUBCOLLECTION = "machines"
SESSION_LOOKUP_SUBCOLLECTION = "session_lookup"


def _now_iso() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )


def _safe_doc_id(s: str) -> str:
    import hashlib
    if not s:
        return "_empty"
    if "/" in s or len(s) > 200:
        return "h-" + hashlib.sha256(s.encode("utf-8")).hexdigest()[:32]
    return s


def get_or_mint_machine(
    user_id: str, fingerprint: str, *, hostname: str = "", agent: str = ""
) -> tuple[str, bool]:
    import secrets

    if not user_id or not fingerprint:
        raise ValueError("user_id and fingerprint are required")
    fingerprint_id = _safe_doc_id(fingerprint)
    ref = (
        get_db()
        .collection(USERS_COLLECTION)
        .document(user_id)
        .collection(MACHINES_SUBCOLLECTION)
        .document(fingerprint_id)
    )
    doc = ref.get()
    now = _now_iso()
    if doc.exists:
        data = doc.to_dict() or {}
        ref.update({"last_seen_at": now})
        return data.get("machine_id", ""), False
    machine_id = f"mc-{secrets.token_hex(8)}"
    ref.set({
        "machine_id": machine_id,
        "fingerprint": fingerprint,
        "hostname": hostname or fingerprint,
        "agent": agent,
        "created_at": now,
        "last_seen_at": now,
    })
    return machine_id, True


def get_or_mint_session_by_tuple(
    project_id: str,
    machine_id: str,
    parent_pid: int,
    *,
    user_id: str,
    cwd: str = "",
    metadata: dict | None = None,
) -> dict:
    import secrets

    if not project_id or not machine_id or not isinstance(parent_pid, int):
        raise ValueError("project_id, machine_id, parent_pid are required")

    db = get_db()
    project_ref = db.collection(COLLECTION).document(project_id)
    lookup_key = f"{machine_id}_{parent_pid}"
    lookup_ref = (
        project_ref
        .collection(SESSION_LOOKUP_SUBCOLLECTION)
        .document(_safe_doc_id(lookup_key))
    )
    lookup_doc = lookup_ref.get()
    now = _now_iso()

    if lookup_doc.exists:
        sid = (lookup_doc.to_dict() or {}).get("session_id", "")
        if sid:
            session_ref = (
                project_ref
                .collection(SESSIONS_SUBCOLLECTION)
                .document(sid)
            )
            session_ref.set({
                "last_heartbeat_at": now,
                "machine_id": machine_id,
                "parent_pid": parent_pid,
                "cwd": cwd,
                **(metadata or {}),
            }, merge=True)
            existing = session_ref.get().to_dict() or {}
            return {
                "session_id": sid,
                "minted": False,
                "last_heartbeat_at": now,
                "created_at": existing.get("created_at", ""),
            }

    epoch_ms = int(__import__("time").time() * 1000)
    new_sid = f"sv-{machine_id[3:11] if machine_id.startswith('mc-') else machine_id[:8]}-{epoch_ms}-{secrets.token_hex(4)}"

    session_ref = (
        project_ref
        .collection(SESSIONS_SUBCOLLECTION)
        .document(new_sid)
    )
    session_data = {
        "session_id": new_sid,
        "user_id": user_id,
        "machine_id": machine_id,
        "parent_pid": parent_pid,
        "cwd": cwd,
        "created_at": now,
        "last_heartbeat_at": now,
        "last_active": now,
        "source": "server_minted",
        **(metadata or {}),
    }
    session_ref.set(session_data, merge=True)
    lookup_ref.set({
        "session_id": new_sid,
        "machine_id": machine_id,
        "parent_pid": parent_pid,
        "created_at": now,
    })
    return {
        "session_id": new_sid,
        "minted": True,
        "last_heartbeat_at": now,
        "created_at": now,
    }


def list_user_machines(user_id: str) -> list[dict]:
    docs = (
        get_db()
        .collection(USERS_COLLECTION)
        .document(user_id)
        .collection(MACHINES_SUBCOLLECTION)
        .stream()
    )
    return [doc.to_dict() for doc in docs]


def upsert_session_log(project_id: str, session_id: str, data: dict) -> None:
    (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(SESSION_LOGS_SUBCOLLECTION)
        .document(session_id)
        .set(data, merge=True)
    )


def list_session_logs(project_id: str, limit: int | None = None) -> list[dict]:
    q = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(SESSION_LOGS_SUBCOLLECTION)
        .order_by("last_aggregated_at", direction=firestore.Query.DESCENDING)
    )
    if limit:
        q = q.limit(limit)
    return [doc.to_dict() for doc in q.stream()]


def get_session_log(project_id: str, session_id: str) -> dict | None:
    doc = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(SESSION_LOGS_SUBCOLLECTION)
        .document(session_id)
        .get()
    )
    return doc.to_dict() if doc.exists else None


def save_retro(project_id: str, week: str, content: str) -> None:
    import datetime

    get_db().collection(COLLECTION).document(project_id).collection(
        RETRO_SUBCOLLECTION
    ).document(week).set(
        {
            "week": week,
            "content": content,
            "updated_at": datetime.datetime.now().isoformat(),
        }
    )


OPERATION_ENVELOPES_SUBCOLLECTION = "operation_envelopes"


def _operation_envelopes_col(project_id: str):
    return (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(OPERATION_ENVELOPES_SUBCOLLECTION)
    )


def get_active_operation_envelope(
    project_id: str, op_id: str
) -> dict | None:
    q = (
        _operation_envelopes_col(project_id)
        .where("op_id", "==", op_id)
        .where("status", "==", "active")
    )
    docs = list(q.stream())
    if not docs:
        return None
    if len(docs) > 1:
        docs.sort(key=lambda d: (d.to_dict() or {}).get("created_at", ""),
                  reverse=True)
    return docs[0].to_dict()


def issue_operation_envelope(
    project_id: str,
    op_id: str,
    spec_doc_id: str,
    spec_revision_id: str,
    envelope_dict: dict,
    approved_actions: list[str],
    created_by: str,
) -> dict:
    import datetime

    nonce = envelope_dict.get("nonce")
    if not nonce:
        raise ValueError("envelope_dict missing nonce")
    now = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )
    new_doc = {
        "envelope_id": nonce,
        "op_id": op_id,
        "spec_doc_id": spec_doc_id,
        "spec_revision_id": spec_revision_id,
        "envelope": envelope_dict,
        "approved_actions": list(approved_actions),
        "status": "active",
        "created_at": now,
        "created_by": created_by,
        "revoked_at": None,
        "revoked_by": None,
        "revoke_reason": None,
    }
    col = _operation_envelopes_col(project_id)
    db = get_db()

    @firestore.transactional
    def _txn(tx):
        prior = (
            col.where("op_id", "==", op_id)
            .where("status", "==", "active")
        )
        for snap in prior.stream(transaction=tx):
            tx.update(snap.reference, {
                "status": "revoked",
                "revoked_at": now,
                "revoked_by": created_by,
                "revoke_reason": "superseded by new approve",
            })
        tx.set(col.document(nonce), new_doc)
        return new_doc

    return _txn(db.transaction())


def revoke_operation_envelope(
    project_id: str,
    envelope_id: str,
    revoked_by: str,
    reason: str,
) -> dict | None:
    import datetime

    now = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )
    ref = _operation_envelopes_col(project_id).document(envelope_id)
    db = get_db()

    @firestore.transactional
    def _txn(tx):
        snap = ref.get(transaction=tx)
        if not snap.exists:
            return None
        cur = snap.to_dict() or {}
        if cur.get("status") == "revoked":
            return cur
        update = {
            "status": "revoked",
            "revoked_at": now,
            "revoked_by": revoked_by,
            "revoke_reason": reason,
        }
        tx.update(ref, update)
        cur.update(update)
        return cur

    return _txn(db.transaction())


def list_operation_envelopes(
    project_id: str,
    op_id: str | None = None,
    status: str | None = None,
) -> list[dict]:
    q = _operation_envelopes_col(project_id)
    if op_id:
        q = q.where("op_id", "==", op_id)
    if status:
        q = q.where("status", "==", status)
    docs = [d.to_dict() for d in q.stream()]
    docs.sort(key=lambda d: (d or {}).get("created_at", ""), reverse=True)
    return docs


def get_operation_envelope(
    project_id: str, envelope_id: str
) -> dict | None:
    snap = _operation_envelopes_col(project_id).document(envelope_id).get()
    return snap.to_dict() if snap.exists else None


OPERATION_FIRES_SUBCOLLECTION = "operation_fires"


def claim_operation_fire_if_new(project_id: str, op_id: str, date: str,
                                session_id: str) -> dict:
    import datetime
    db = get_db()
    doc_id = f"{op_id}_{date}"
    ref = (
        db.collection(COLLECTION)
        .document(project_id)
        .collection(OPERATION_FIRES_SUBCOLLECTION)
        .document(doc_id)
    )

    @firestore.transactional
    def _txn(tx):
        snap = ref.get(transaction=tx)
        if snap.exists:
            data = snap.to_dict() or {}
            return {
                "claimed": False,
                "claimed_by": data.get("session_id", ""),
                "claimed_at": data.get("claimed_at", ""),
            }
        now = datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        )
        tx.set(ref, {
            "op_id": op_id,
            "date": date,
            "session_id": session_id,
            "claimed_at": now,
        })
        return {
            "claimed": True,
            "claimed_by": session_id,
            "claimed_at": now,
        }

    return _txn(db.transaction())


TREKS_COLLECTION = "treks" if _ENV == "prod" else "treks-dev"


def get_trek(trek_id: str) -> dict | None:
    doc = get_db().collection(TREKS_COLLECTION).document(trek_id).get()
    if not doc.exists:
        return None
    return {**(doc.to_dict() or {}), "trek_id": doc.id}
def list_treks(actor_id: str | None = None, *,
               status: str | None = None,
               include_archived: bool = False) -> list[dict]:
    docs = get_db().collection(TREKS_COLLECTION).stream()
    result: list[dict] = []
    for doc in docs:
        data = doc.to_dict() or {}
        if not include_archived and data.get("status") == "archived":
            continue
        if status and data.get("status") != status:
            continue
        if actor_id:
            creator = (data.get("creator_actor") or {}).get("user_id")
            members = [
                m.get("user_id") for m in data.get("members", []) or []
            ]
            if creator != actor_id and actor_id not in members:
                continue
        result.append({**data, "trek_id": doc.id})
    result.sort(key=lambda t: (t.get("created_at", ""), t.get("trek_id", "")),
                reverse=True)
    return result
def get_org(org_id: str) -> dict | None:
    doc = get_db().collection(ORGS_COLLECTION).document(org_id).get()
    if not doc.exists:
        return None
    return {**(doc.to_dict() or {}), "org_id": doc.id}


def save_org(org_id: str, data: dict) -> None:
    payload = {k: v for k, v in data.items() if k != "org_id"}
    get_db().collection(ORGS_COLLECTION).document(org_id).set(payload)


def list_orgs_for_user(user_id: str | None = None) -> list[dict]:
    docs = get_db().collection(ORGS_COLLECTION).stream()
    result: list[dict] = []
    for doc in docs:
        data = doc.to_dict() or {}
        if user_id:
            members = [m.get("user_id") for m in data.get("members", []) or []]
            if user_id not in members:
                continue
        result.append({**data, "org_id": doc.id})
    result.sort(key=lambda o: (o.get("created_at", ""), o.get("org_id", "")),
                reverse=True)
    return result


def delete_org(org_id: str) -> bool:
    doc_ref = get_db().collection(ORGS_COLLECTION).document(org_id)
    if not doc_ref.get().exists:
        return False
    doc_ref.delete()
    return True


def _master_collection(entity: str) -> str:
    return entity if _ENV == "prod" else f"{entity}-dev"


def master_get(entity: str, pk: str) -> dict | None:
    doc = get_db().collection(_master_collection(entity)).document(pk).get()
    if not doc.exists:
        return None
    return dict(doc.to_dict() or {})


def master_put(entity: str, pk: str, data: dict) -> None:
    get_db().collection(_master_collection(entity)).document(pk).set(dict(data))


def master_scan(entity: str) -> list[dict]:
    return [dict(d.to_dict() or {})
            for d in get_db().collection(_master_collection(entity)).stream()]


TREK_LOGS_SUBCOLLECTION = "logs"


def _mint_trek_log_id() -> str:
    import secrets as _secrets
    return f"log-{_secrets.token_hex(8)}"
def list_trek_logs(trek_id: str, *, limit: int = 100,
                   since: str = "") -> list[dict]:
    col = (
        get_db()
        .collection(TREKS_COLLECTION)
        .document(trek_id)
        .collection(TREK_LOGS_SUBCOLLECTION)
    )
    docs = col.stream()
    out: list[dict] = []
    for d in docs:
        rec = d.to_dict() or {}
        if since and (rec.get("created_at") or "") <= since:
            continue
        rec["log_id"] = d.id
        out.append(rec)
    out.sort(key=lambda r: (r.get("created_at", ""), r.get("log_id", "")))
    if limit and limit > 0:
        out = out[:limit]
    return out


DECISION_EVENTS_SUBCOLLECTION = "decision_events"


def _mint_decision_event_id() -> str:
    import secrets as _secrets
    return f"dec-{_secrets.token_hex(8)}"


def _fetch_decision_rows(project_id: str) -> list[dict]:
    col = (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(DECISION_EVENTS_SUBCOLLECTION)
    )
    rows: list[dict] = []
    for d in col.stream():
        rec = d.to_dict() or {}
        rec["decision_id"] = d.id
        rows.append(rec)
    return rows


def append_decision_event(project_id: str, data: dict) -> str:
    try:
        from decision_event import assert_no_outcome
        assert_no_outcome(data or {})
    except ImportError:
        pass
    try:
        from decision_event import completion_dedup_key, find_duplicate_completion
    except ImportError:
        completion_dedup_key = find_duplicate_completion = None
    if completion_dedup_key is not None and \
            completion_dedup_key(data or {}) is not None:
        _dup = find_duplicate_completion(_fetch_decision_rows(project_id), data or {})
        if _dup:
            return str(_dup.get("decision_id") or "")
    payload = dict(data or {})
    decision_id = payload.get("decision_id") or _mint_decision_event_id()
    payload["decision_id"] = decision_id
    if not payload.get("created_at"):
        payload["created_at"] = _now_iso()
    (
        get_db()
        .collection(COLLECTION)
        .document(project_id)
        .collection(DECISION_EVENTS_SUBCOLLECTION)
        .document(decision_id)
        .set(payload)
    )
    return decision_id


def list_decision_events(project_id: str, *, kind: str = "", limit: int = 100,
                         since: str = "", session: str = "",
                         target: str = "", exclude_kinds=None) -> list[dict]:
    from decision_event import window_decision_events
    return window_decision_events(_fetch_decision_rows(project_id), kind=kind,
                                  limit=limit, since=since, session=session,
                                  target=target, exclude_kinds=exclude_kinds)
