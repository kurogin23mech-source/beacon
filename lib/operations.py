from __future__ import annotations

import contextvars
import json
import logging
import os
import time
from typing import Any, Callable, Optional, Tuple


_current_ip: contextvars.ContextVar[str] = contextvars.ContextVar(
    "beacon_audit_ip", default=""
)
_current_user_agent: contextvars.ContextVar[str] = contextvars.ContextVar(
    "beacon_audit_user_agent", default=""
)
_current_email: contextvars.ContextVar[str] = contextvars.ContextVar(
    "beacon_audit_email", default=""
)


def set_audit_context(*, ip: str = "", user_agent: str = "", email: str = "") -> None:
    if ip:
        _current_ip.set(ip)
    if user_agent:
        _current_user_agent.set(user_agent)
    if email:
        _current_email.set(email)

Op = Callable[[dict], Tuple[dict, Any]]


SCHEMA_V1_LEGACY = 1
SCHEMA_V2_BETA = 2
SCHEMA_V3_ENTRY = 3


def get_schema_version(data: dict) -> int:
    v = data.get("schema_version")
    if isinstance(v, int) and v in (SCHEMA_V1_LEGACY, SCHEMA_V2_BETA,
                                    SCHEMA_V3_ENTRY):
        return v
    return SCHEMA_V1_LEGACY


_op_logger = logging.getLogger("beacon.operations")


def _changelog_path(project_id: str) -> Optional[str]:
    project_file = os.environ.get("BEACON_PROJECT_FILE")
    if project_file and os.path.exists(os.path.dirname(project_file) or "."):
        beacon_dir = os.path.dirname(project_file) or ".beacon"
        return os.path.join(beacon_dir, "changelog.jsonl")
    return None


def _append_changelog(project_id: str, op_name: str, actor: str,
                      reason: str = "", extra: Optional[dict] = None) -> None:
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    entry: dict = {
        "ts": ts,
        "op": op_name,
        "actor": actor,
        "project_id": project_id,
    }
    if reason:
        entry["reason"] = reason
    if extra:
        entry.update(extra)

    path = _changelog_path(project_id)
    if path is not None:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError as e:
            _op_logger.warning("Failed to append changelog: %s", e)

    sys_mod = __import__("sys").modules
    if "store_router" in sys_mod:
        import store_router as db
    elif "firestore_client" in sys_mod:
        try:
            import firestore_client as db
        except ImportError:
            return
    else:
        return
    cloud_entry = dict(entry)
    email = _current_email.get()
    if email:
        cloud_entry["email"] = email
    ip = _current_ip.get()
    if ip:
        cloud_entry["ip"] = ip
    ua = _current_user_agent.get()
    if ua:
        cloud_entry["user_agent"] = ua
    try:
        db.append_changelog(project_id, cloud_entry)
    except Exception as e:
        _op_logger.warning("Failed to persist cloud changelog: %s", e)


def _local_apply(path: str, op: Op, *, validate: bool = True) -> Any:
    from store import get_store
    return get_store(project_file=path).apply(op, validate=validate)


def _apply_cloud_v1(project_id: str, op: Op) -> Any:
    import firestore_client as db
    from google.cloud import firestore

    client = db.get_db()
    doc_ref = client.collection(db.COLLECTION).document(project_id)

    result_holder: dict[str, Any] = {"result": None}

    @firestore.transactional
    def _txn(transaction):
        snap = doc_ref.get(transaction=transaction)
        if not snap.exists:
            raise LookupError(f"Project '{project_id}' not found")
        data = snap.to_dict() or {}

        new_data, result = op(data)

        import core
        core.validate_project(new_data)

        transaction.set(doc_ref, new_data)
        result_holder["result"] = result

    transaction = client.transaction()
    _txn(transaction)
    return result_holder["result"]


def _apply_cloud_v2(project_id: str, op: Op) -> Any:
    import hashlib
    import firestore_client as db
    from google.cloud import firestore

    client = db.get_db()
    doc_ref = client.collection(db.COLLECTION).document(project_id)
    ms_col = doc_ref.collection("milestones")

    def _ms_sig(ms: dict) -> str:
        return hashlib.md5(
            json.dumps(ms, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()

    result_holder: dict[str, Any] = {"result": None}

    @firestore.transactional
    def _txn(transaction):
        snap = doc_ref.get(transaction=transaction)
        if not snap.exists:
            raise LookupError(f"Project '{project_id}' not found")
        meta = snap.to_dict() or {}

        ms_snaps = list(ms_col.stream(transaction=transaction))
        milestones = [s.to_dict() for s in ms_snaps]

        data = {**meta, "milestones": milestones}

        before_sigs = {ms.get("id", ""): _ms_sig(ms) for ms in milestones}
        before_ids = set(before_sigs.keys())

        new_data, result = op(data)

        import core
        core.validate_project(new_data)

        new_milestones = new_data.get("milestones", [])
        new_ids = {ms.get("id", "") for ms in new_milestones if ms.get("id")}

        new_meta = {k: v for k, v in new_data.items() if k != "milestones"}
        new_meta["schema_version"] = SCHEMA_V2_BETA
        transaction.set(doc_ref, new_meta)

        for ms in new_milestones:
            ms_id = ms.get("id", "")
            if not ms_id:
                continue
            new_sig = _ms_sig(ms)
            if before_sigs.get(ms_id) != new_sig:
                transaction.set(ms_col.document(ms_id), ms)

        for ms_id in before_ids - new_ids:
            if ms_id:
                transaction.delete(ms_col.document(ms_id))

        result_holder["result"] = result

    transaction = client.transaction()
    _txn(transaction)
    return result_holder["result"]


def _replace_cloud_v2(project_id: str, new_data: dict) -> None:
    import hashlib
    import firestore_client as db
    from google.cloud import firestore

    client = db.get_db()
    doc_ref = client.collection(db.COLLECTION).document(project_id)
    ms_col = doc_ref.collection("milestones")

    @firestore.transactional
    def _txn(transaction):
        existing_snaps = list(ms_col.stream(transaction=transaction))
        existing_ids = {s.id for s in existing_snaps}

        new_meta = {k: v for k, v in new_data.items() if k != "milestones"}
        new_meta["schema_version"] = SCHEMA_V2_BETA

        new_milestones = new_data.get("milestones", []) or []
        new_ids: set[str] = set()
        for ms in new_milestones:
            ms_id = ms.get("id", "")
            if not ms_id:
                continue
            new_ids.add(ms_id)

        transaction.set(doc_ref, new_meta)

        for ms in new_milestones:
            ms_id = ms.get("id", "")
            if not ms_id:
                continue
            transaction.set(ms_col.document(ms_id), ms)

        for ms_id in existing_ids - new_ids:
            transaction.delete(ms_col.document(ms_id))

    _txn(client.transaction())


def migrate_v1_to_v2(project_id: str) -> dict:
    backend = _detect_backend()
    if backend != "cloud":
        raise RuntimeError(
            f"migrate_v1_to_v2 requires cloud backend, got '{backend}'. "
            "Local (file-backed) projects don't have the 1 MiB cap problem."
        )

    import firestore_client as db
    from google.cloud import firestore

    client = db.get_db()
    doc_ref = client.collection(db.COLLECTION).document(project_id)
    ms_col = doc_ref.collection("milestones")

    result_holder: dict[str, Any] = {}

    @firestore.transactional
    def _txn(transaction):
        snap = doc_ref.get(transaction=transaction)
        if not snap.exists:
            result_holder["error"] = "not_found"
            return
        data = snap.to_dict() or {}

        if data.get("schema_version") == SCHEMA_V2_BETA:
            result_holder["status"] = "already_v2"
            result_holder["milestone_count"] = len(data.get("milestones", []) or [])
            return

        milestones = data.get("milestones", []) or []

        new_meta = {k: v for k, v in data.items() if k != "milestones"}
        new_meta["schema_version"] = SCHEMA_V2_BETA

        transaction.set(doc_ref, new_meta)

        for ms in milestones:
            ms_id = ms.get("id", "")
            if not ms_id:
                result_holder.setdefault("skipped_no_id", 0)
                result_holder["skipped_no_id"] += 1
                continue
            transaction.set(ms_col.document(ms_id), ms)

        result_holder["status"] = "migrated"
        result_holder["milestone_count"] = len(milestones)
        result_holder["meta_keys"] = sorted(new_meta.keys())

    _txn(client.transaction())

    if result_holder.get("error") == "not_found":
        raise LookupError(f"Project '{project_id}' not found")

    return {k: v for k, v in result_holder.items() if k != "error"}


def _apply_cloud_dynamodb(project_id: str, op: Op) -> Any:
    import store_router as db

    data = db.get_project(project_id)
    if data is None:
        raise LookupError(f"Project '{project_id}' not found")

    new_data, result = op(data)

    import core
    core.validate_project(new_data)

    db.save_project(project_id, new_data)
    return result


_mock_lock = None


def _get_mock_lock():
    global _mock_lock
    if _mock_lock is None:
        import threading
        _mock_lock = threading.RLock()
    return _mock_lock


def _apply_mock(project_id: str, op: Op) -> Any:
    import firestore_client as db

    with _get_mock_lock():
        data = db.get_project(project_id)
        if data is None:
            raise LookupError(f"Project '{project_id}' not found")

        new_data, result = op(data)

        import core
        core.validate_project(new_data)

        db.save_project(project_id, new_data)
    return result


def _detect_backend() -> str:
    forced = os.environ.get("BEACON_OPERATIONS_BACKEND", "").strip().lower()
    if forced in ("local", "cloud", "mock"):
        return forced

    import sys
    if "store_router" in sys.modules or "firestore_client" in sys.modules:
        return "cloud"
    return "local"


def apply_operation(
    project_id: str,
    op: Op,
    *,
    op_name: str = "project.update",
    actor: str = "",
    reason: str = "",
    project_file: Optional[str] = None,
) -> Any:
    if not actor:
        import core
        actor = core._get_actor()

    backend = _detect_backend()

    if backend == "local":
        path = project_file or os.environ.get("BEACON_PROJECT_FILE", ".beacon/project.json")
        result = _local_apply(path, op)
    elif backend == "mock":
        result = _apply_mock(project_id, op)
    else:
        store_backend = os.environ.get("BEACON_STORE_BACKEND", "firestore").lower()
        if store_backend == "mysql":
            import store_router as db
            existing_meta = db.get_project(project_id)
            existing_schema = (
                get_schema_version(existing_meta) if existing_meta
                else SCHEMA_V1_LEGACY
            )
            if existing_schema == SCHEMA_V3_ENTRY:
                result = db.apply_project_op_v3(project_id, op)
            else:
                result = _apply_cloud_dynamodb(project_id, op)
        elif store_backend == "dynamodb":
            result = _apply_cloud_dynamodb(project_id, op)
        else:
            import firestore_client as db
            existing = db.get_project(project_id)
            if existing is None:
                raise LookupError(f"Project '{project_id}' not found")
            schema = get_schema_version(existing)
            if schema == SCHEMA_V2_BETA:
                result = _apply_cloud_v2(project_id, op)
            else:
                result = _apply_cloud_v1(project_id, op)

    _append_changelog(project_id, op_name, actor, reason=reason)

    return result


def replace_project(
    project_id: str,
    new_data: dict,
    *,
    actor: str = "",
    reason: str = "",
    project_file: Optional[str] = None,
) -> None:
    import core
    core.validate_project(new_data)

    if not actor:
        actor = core._get_actor()

    backend = _detect_backend()

    if backend == "local":
        path = project_file or os.environ.get("BEACON_PROJECT_FILE", ".beacon/project.json")
        from store import get_store
        try:
            get_store(project_file=path).apply(
                lambda _existing: (new_data, None), validate=False)
        except FileNotFoundError:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(new_data, f, indent=2, ensure_ascii=False)
                f.write("\n")
    elif backend == "mock":
        import firestore_client as db
        with _get_mock_lock():
            db.save_project(project_id, new_data)
    else:
        store_backend = os.environ.get("BEACON_STORE_BACKEND", "firestore").lower()

        if store_backend == "mysql":
            import store_router as db
            existing = db.get_project(project_id)
            existing_schema = (
                get_schema_version(existing) if existing else
                get_schema_version(new_data)
            )
            if existing_schema == SCHEMA_V3_ENTRY:
                db.replace_project_v3(project_id, new_data)
            else:
                db.save_project(project_id, new_data)
        elif store_backend == "dynamodb":
            import store_router as db
            db.save_project(project_id, new_data)
        else:
            import firestore_client as db
            from google.cloud import firestore

            client = db.get_db()
            doc_ref = client.collection(db.COLLECTION).document(project_id)

            existing_meta = db.get_project(project_id)
            existing_schema = (
                get_schema_version(existing_meta) if existing_meta else SCHEMA_V1_LEGACY
            )

            if existing_schema == SCHEMA_V2_BETA:
                _replace_cloud_v2(project_id, new_data)
            else:
                @firestore.transactional
                def _txn(transaction):
                    doc_ref.get(transaction=transaction)
                    transaction.set(doc_ref, new_data)

                _txn(client.transaction())

    _append_changelog(
        project_id, "project.replace", actor,
        reason=reason or "whole-document replace (cloud push or admin write)",
    )


def load_project_consistent(project_id: str) -> dict:
    backend = _detect_backend()
    if backend == "local":
        path = os.environ.get("BEACON_PROJECT_FILE", ".beacon/project.json")
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    import store_router as db
    meta = db.get_project(project_id)
    if meta is None:
        raise LookupError(f"Project '{project_id}' not found")

    store_backend = os.environ.get("BEACON_STORE_BACKEND", "firestore").lower()
    if store_backend == "mysql":
        if get_schema_version(meta) == SCHEMA_V3_ENTRY:
            hydrated = db.get_project_v3(project_id)
            return hydrated if hydrated is not None else meta
        return meta
    if store_backend == "dynamodb":
        return meta

    if get_schema_version(meta) == SCHEMA_V1_LEGACY:
        return meta

    import firestore_client as fsdb
    client = fsdb.get_db()
    ms_col = (
        client.collection(fsdb.COLLECTION)
        .document(project_id)
        .collection("milestones")
    )
    milestones = [s.to_dict() for s in ms_col.stream()]
    return {**meta, "milestones": milestones}


def load_project_meta_only(project_id: str) -> dict:
    backend = _detect_backend()
    if backend == "local":
        path = os.environ.get("BEACON_PROJECT_FILE", ".beacon/project.json")
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["milestones"] = []
        return data

    import store_router as db
    _meta_read = getattr(db, "get_project_meta", None)
    meta = _meta_read(project_id) if _meta_read is not None \
        else db.get_project(project_id)
    if meta is None:
        raise LookupError(f"Project '{project_id}' not found")
    return {**meta, "milestones": []}
