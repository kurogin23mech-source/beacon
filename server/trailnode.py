from __future__ import annotations

import json
import logging
import os
import re
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from google.cloud import storage as gcs_storage

import firestore_client as db
import trailnode_orgs as orgs

logger = logging.getLogger(__name__)


class _VersionRaceError(Exception):
    pass

_BUCKET_NAME = os.environ.get("TRAILNODE_BUCKET", "trailnode-artifacts")
_ENV = os.environ.get("BEACON_ENV", "dev")
_CAPABILITIES_COLLECTION = "capabilities" if _ENV == "prod" else "capabilities-dev"
_NAMESPACES_COLLECTION = (
    "capability-namespaces" if _ENV == "prod" else "capability-namespaces-dev"
)
_GCS_PREFIX = f"{_ENV}/"

_ORG_NAME_PATTERN = re.compile(r"^([a-z0-9-]+)/([a-z0-9-]+)$")
_BRANCH_NAME_PATTERN = re.compile(r"^[a-z0-9-]+$")
_VERSION_PATTERN_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}\.\d+$")
_VERSION_PATTERN_LEGACY = re.compile(r"^\d+\.\d+\.\d+(?:-[a-z0-9.-]+)?$")

_ID_PATTERN = re.compile(
    r"^([a-z0-9-]+)/([a-z0-9-]+)@(\d+\.\d+\.\d+(?:-[a-z0-9.-]+)?)$"
)

_REQUIRED_MANIFEST_FIELDS = (
    "schema_version", "id", "name", "type", "description", "author",
)
_SUPPORTED_TYPES = ("skill", "app", "program", "ai-workflow")

_gcs_client: gcs_storage.Client | None = None


def _get_gcs_client() -> gcs_storage.Client:
    global _gcs_client
    if _gcs_client is None:
        _gcs_client = gcs_storage.Client()
    return _gcs_client


def _parse_capability_id(capability_id: str) -> tuple[str, str, str]:
    m = _ID_PATTERN.match(capability_id)
    if not m:
        raise HTTPException(
            status_code=400,
            detail=(
                f"invalid capability_id '{capability_id}': "
                "expected <org>/<name>@<semver>"
            ),
        )
    return m.group(1), m.group(2), m.group(3)


def _parse_capability_ref(ref: str) -> dict:
    if "@" in ref:
        head, version = ref.rsplit("@", 1)
        if not (
            _VERSION_PATTERN_DATE.match(version)
            or _VERSION_PATTERN_LEGACY.match(version)
        ):
            raise HTTPException(
                400,
                detail=(
                    f"invalid version '{version}' in ref '{ref}': "
                    "expected YYYY-MM-DD.N (e.g. 2026-06-06.1) or legacy SemVer"
                ),
            )
    else:
        head, version = ref, None

    if ":" in head:
        org_name, branch = head.rsplit(":", 1)
        if not _BRANCH_NAME_PATTERN.match(branch):
            raise HTTPException(
                400,
                detail=(
                    f"invalid branch name ':{branch}' in ref '{ref}': "
                    "expected lowercase letters, digits, hyphens"
                ),
            )
    else:
        org_name, branch = head, None

    m = _ORG_NAME_PATTERN.match(org_name)
    if not m:
        raise HTTPException(
            400,
            detail=(
                f"invalid ref '{ref}': "
                "expected <org>/<name>[:<branch>][@<version>]"
            ),
        )
    return {
        "org_slug": m.group(1),
        "name": m.group(2),
        "branch": branch,
        "version": version,
    }


def _slug(capability_id: str) -> str:
    return capability_id.replace("/", "__").replace("@", "__")


def _slug_for(org_slug: str, name: str, branch: Optional[str], version: str) -> str:
    if branch is None:
        return f"{org_slug}__{name}__{version}"
    return f"{org_slug}__{name}__b__{branch}__{version}"


def _gcs_object_key(org_slug: str, name: str, version: str) -> str:
    return f"{_GCS_PREFIX}{org_slug}/{name}/{version}.tar.gz"


def _gcs_object_key_for(
    org_slug: str, name: str, branch: Optional[str], version: str
) -> str:
    if branch is None:
        return f"{_GCS_PREFIX}{org_slug}/{name}/{version}.tar.gz"
    return f"{_GCS_PREFIX}{org_slug}/{name}/branches/{branch}/{version}.tar.gz"


def _sanitize_branch_identity(email: str) -> str:
    if not email:
        return "anon"
    local = email.split("@", 1)[0].lower()
    out_chars: list[str] = []
    for ch in local:
        if ch.isalnum() or ch == "-":
            out_chars.append(ch)
        else:
            out_chars.append("-")
    collapsed = re.sub(r"-+", "-", "".join(out_chars)).strip("-")
    return collapsed or "anon"


def _compute_next_version_from_existing(
    today_str: str, existing_versions: list[str]
) -> str:
    max_n = 0
    prefix = today_str + "."
    for v in existing_versions:
        if not v.startswith(prefix):
            continue
        tail = v[len(prefix):]
        try:
            n = int(tail)
        except ValueError:
            continue
        if n > max_n:
            max_n = n
    return f"{today_str}.{max_n + 1}"


def _today_utc_str() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _validate_manifest_for_push(data: dict, org_slug: str, name: str) -> None:
    missing = [f for f in _REQUIRED_MANIFEST_FIELDS if f not in data]
    if missing:
        raise HTTPException(400, detail=f"manifest missing required fields: {missing}")
    if data["name"] != name:
        raise HTTPException(400, detail=f"manifest.name '{data['name']}' != URL name '{name}'")
    if data["type"] not in _SUPPORTED_TYPES:
        raise HTTPException(
            400,
            detail=(
                f"v0 only accepts type in {_SUPPORTED_TYPES}, got '{data['type']}'"
            ),
        )
    if data["type"] == "app":
        recipe = (data.get("install") or {}).get("recipe")
        if not isinstance(recipe, list) or not recipe:
            raise HTTPException(
                400,
                detail=(
                    "type='app' requires a non-empty install.recipe (ordered "
                    "list of shell commands run at `trailnode use` time)."
                ),
            )
    au = data.get("artifact_url")
    if au is not None and not isinstance(au, list):
        raise HTTPException(400, detail="artifact_url must be an array if provided")


def _validate_manifest(
    data: dict, capability_id: str, org_slug: str, name: str, version: str
) -> None:
    missing_legacy = [f for f in _REQUIRED_MANIFEST_FIELDS if f not in data]
    if "version" not in data:
        missing_legacy.append("version")
    if missing_legacy:
        raise HTTPException(400, detail=f"manifest missing required fields: {missing_legacy}")
    if data["id"] != capability_id:
        raise HTTPException(
            400, detail=f"manifest.id '{data['id']}' != URL capability_id '{capability_id}'"
        )
    if data["name"] != name:
        raise HTTPException(400, detail=f"manifest.name '{data['name']}' != id name '{name}'")
    if data["version"] != version:
        raise HTTPException(
            400, detail=f"manifest.version '{data['version']}' != id version '{version}'"
        )
    if data["type"] not in _SUPPORTED_TYPES:
        raise HTTPException(
            400,
            detail=(
                f"v0 only accepts type in {_SUPPORTED_TYPES}, got '{data['type']}'"
            ),
        )
    au = data.get("artifact_url")
    if au is not None and not isinstance(au, list):
        raise HTTPException(400, detail="artifact_url must be an array if provided")


def _filter_manifests_by_membership(
    manifests: list[dict], member_slugs: set
) -> list[dict]:
    return [m for m in manifests if m.get("org_slug") in member_slugs]


def _ns_slug(org_slug: str, name: str) -> str:
    return f"{org_slug}__{name}"


def _get_or_establish_owner(
    org_slug: str, name: str, user_sub: str, user_email: str
) -> tuple[str, bool]:
    from google.cloud import firestore as fs

    ns_doc = db.get_db().collection(_NAMESPACES_COLLECTION).document(
        _ns_slug(org_slug, name)
    )
    snapshot = ns_doc.get()
    if snapshot.exists:
        data = snapshot.to_dict() or {}
        existing_owner = data.get("owner_sub", "")
        return existing_owner, False
    ns_doc.set(
        {
            "org_slug": org_slug,
            "name": name,
            "owner_sub": user_sub,
            "owner_email": user_email,
            "established_at": fs.SERVER_TIMESTAMP,
        }
    )
    return user_sub, True


def _query_existing_versions(
    org_slug: str, name: str, branch: Optional[str]
) -> list[str]:
    collection = db.get_db().collection(_CAPABILITIES_COLLECTION)
    query = (
        collection.where("org_slug", "==", org_slug)
        .where("name", "==", name)
        .where("branch", "==", branch)
    )
    out: list[str] = []
    for doc in query.stream():
        v = (doc.to_dict() or {}).get("version")
        if isinstance(v, str):
            out.append(v)
    return out


def _query_latest_trunk_version(org_slug: str, name: str) -> Optional[str]:
    from google.cloud import firestore as fs

    collection = db.get_db().collection(_CAPABILITIES_COLLECTION)
    query = (
        collection.where("org_slug", "==", org_slug)
        .where("name", "==", name)
        .where("branch", "==", None)
        .where("deleted_at", "==", None)
        .order_by("updated_at", direction=fs.Query.DESCENDING)
        .limit(1)
    )
    for doc in query.stream():
        v = (doc.to_dict() or {}).get("version")
        if isinstance(v, str):
            return v
    return None


def _compute_route(
    org_slug: str, name: str, user_sub: str, user_email: str
) -> dict:
    owner_sub, is_first = _get_or_establish_owner(
        org_slug, name, user_sub, user_email
    )
    if user_sub == owner_sub:
        return {
            "is_trunk": True,
            "branch": None,
            "base_trunk": None,
            "is_first_push": is_first,
        }
    branch = _sanitize_branch_identity(user_email)
    base_trunk = _query_latest_trunk_version(org_slug, name)
    return {
        "is_trunk": False,
        "branch": branch,
        "base_trunk": base_trunk,
        "is_first_push": False,
    }


def make_router(require_auth) -> APIRouter:
    router = APIRouter(prefix="/api/trailnode", tags=["trailnode"])

    @router.get("/capabilities/manifests")
    async def list_manifests(
        since: Optional[str] = None,
        user: dict = Depends(require_auth),
    ) -> JSONResponse:
        from datetime import datetime, timezone

        since_dt = None
        if since:
            try:
                since_dt = datetime.fromisoformat(since)
            except ValueError:
                raise HTTPException(
                    400, detail=f"invalid since (expected ISO8601): {since!r}"
                )
            if since_dt.tzinfo is None:
                since_dt = since_dt.replace(tzinfo=timezone.utc)

        member_slugs = orgs.list_org_slugs_for_user(user.get("sub", ""))

        collection = db.get_db().collection(_CAPABILITIES_COLLECTION)

        active_query = collection.where("deleted_at", "==", None)
        if since_dt is not None:
            active_query = active_query.where("updated_at", ">=", since_dt)

        active_raw: list[dict] = []
        for doc in active_query.stream():
            data = doc.to_dict()
            for ts_field in ("uploaded_at", "updated_at", "deleted_at"):
                val = data.get(ts_field)
                if val is not None and hasattr(val, "isoformat"):
                    data[ts_field] = val.isoformat()
            active_raw.append(data)

        manifests = _filter_manifests_by_membership(active_raw, member_slugs)

        deleted_ids: list[str] = []
        if since_dt is not None:
            deleted_raw = [
                doc.to_dict()
                for doc in collection.where("deleted_at", ">=", since_dt).stream()
            ]
            for data in _filter_manifests_by_membership(deleted_raw, member_slugs):
                cap_id = data.get("id")
                if cap_id:
                    deleted_ids.append(cap_id)

        return JSONResponse(
            {
                "manifests": manifests,
                "deleted_ids": deleted_ids,
                "synced_at": datetime.now(timezone.utc).isoformat(),
            }
        )

    @router.put("/capabilities/{capability_ref:path}")
    async def push_capability(
        capability_ref: str,
        manifest: str = Form(...),
        artifact: UploadFile = File(...),
        user: dict = Depends(require_auth),
    ) -> JSONResponse:
        parsed = _parse_capability_ref(capability_ref)
        org_slug = parsed["org_slug"]
        name = parsed["name"]
        client_branch = parsed["branch"]
        client_version = parsed["version"]

        if client_branch is not None:
            raise HTTPException(
                409,
                detail=(
                    f"push does not accept ':{client_branch}' in the URL — "
                    "branch routing is determined by the authenticated "
                    "user's identity. Re-push to "
                    f"/capabilities/{org_slug}/{name} (no :branch); the "
                    "server will route you to your own branch if you are "
                    "not the owner."
                ),
            )

        user_sub = user.get("sub", "")
        user_email = user.get("email", "")
        orgs.require_org_member(org_slug, user_sub)

        try:
            manifest_data = json.loads(manifest)
        except json.JSONDecodeError as e:
            raise HTTPException(400, detail=f"manifest is not valid JSON: {e}")

        _validate_manifest_for_push(manifest_data, org_slug, name)

        route = _compute_route(org_slug, name, user_sub, user_email)
        branch = route["branch"]
        base_trunk = route["base_trunk"]

        today_str = _today_utc_str()
        existing_versions = _query_existing_versions(org_slug, name, branch)
        version = _compute_next_version_from_existing(today_str, existing_versions)

        if branch is None:
            capability_id = f"{org_slug}/{name}@{version}"
        else:
            capability_id = f"{org_slug}/{name}:{branch}@{version}"
        object_key = _gcs_object_key_for(org_slug, name, branch, version)
        doc_slug = _slug_for(org_slug, name, branch, version)

        bucket = _get_gcs_client().bucket(_BUCKET_NAME)
        blob = bucket.blob(object_key)
        content = await artifact.read()
        blob.upload_from_string(content, content_type="application/gzip")

        artifact_url_canonical = f"gs://{_BUCKET_NAME}/{object_key}"
        manifest_data["id"] = capability_id
        manifest_data["version"] = version
        manifest_data["artifact_url"] = [artifact_url_canonical]
        manifest_data["org_slug"] = org_slug
        manifest_data["uploaded_by"] = user_sub
        manifest_data["uploaded_by_email"] = user_email
        manifest_data["branch"] = branch
        manifest_data["base_trunk"] = base_trunk
        manifest_data["branch_identity"] = branch

        from google.cloud import firestore as fs
        manifest_data["uploaded_at"] = fs.SERVER_TIMESTAMP
        manifest_data["updated_at"] = fs.SERVER_TIMESTAMP
        manifest_data["deleted_at"] = None

        client = db.get_db()
        doc_ref = client.collection(_CAPABILITIES_COLLECTION).document(doc_slug)

        @fs.transactional
        def _commit_doc(transaction):
            snap = doc_ref.get(transaction=transaction)
            if snap.exists:
                raise _VersionRaceError(
                    f"concurrent push committed '{capability_id}' first "
                    "while this push was in flight — please retry"
                )
            transaction.set(doc_ref, manifest_data)

        try:
            _commit_doc(client.transaction())
        except _VersionRaceError as e:
            raise HTTPException(status_code=409, detail=str(e))

        logger.info(
            "trailnode push: %s by %s (branch=%s, base_trunk=%s, size=%d)",
            capability_id,
            user.get("email", "?"),
            branch or "(trunk)",
            base_trunk or "-",
            len(content),
        )
        return JSONResponse(
            {
                "id": capability_id,
                "version": version,
                "branch": branch,
                "base_trunk": base_trunk,
                "artifact_url": [artifact_url_canonical],
            }
        )

    @router.get("/capabilities/{capability_ref:path}")
    async def pull_capability(
        capability_ref: str,
        user: dict = Depends(require_auth),
    ) -> JSONResponse:
        parsed = _parse_capability_ref(capability_ref)
        if parsed["version"] is None:
            raise HTTPException(
                400,
                detail=(
                    f"version is required when pulling '{capability_ref}' — "
                    "the latest resolver (no `@<version>`) lands in ms-8 e-86. "
                    "Pin the version explicitly for now."
                ),
            )

        org_slug = parsed["org_slug"]
        name = parsed["name"]
        branch = parsed["branch"]
        version = parsed["version"]

        orgs.require_org_member(org_slug, user.get("sub", ""))

        ms8_slug = _slug_for(org_slug, name, branch, version)
        doc = (
            db.get_db()
            .collection(_CAPABILITIES_COLLECTION)
            .document(ms8_slug)
            .get()
        )
        if not doc.exists and branch is None:
            legacy_id = f"{org_slug}/{name}@{version}"
            doc = (
                db.get_db()
                .collection(_CAPABILITIES_COLLECTION)
                .document(_slug(legacy_id))
                .get()
            )
        if not doc.exists:
            label = (
                f"{org_slug}/{name}:{branch}@{version}"
                if branch
                else f"{org_slug}/{name}@{version}"
            )
            raise HTTPException(404, detail=f"capability '{label}' not found")
        manifest_data = doc.to_dict()
        for ts_field in ("uploaded_at", "updated_at", "deleted_at"):
            val = manifest_data.get(ts_field)
            if val is not None and hasattr(val, "isoformat"):
                manifest_data[ts_field] = val.isoformat()
        return JSONResponse(manifest_data)

    @router.get("/artifacts/{capability_ref:path}")
    async def get_artifact(
        capability_ref: str,
        user: dict = Depends(require_auth),
    ) -> StreamingResponse:
        parsed = _parse_capability_ref(capability_ref)
        if parsed["version"] is None:
            raise HTTPException(
                400,
                detail=(
                    f"version is required for artifacts; got '{capability_ref}'. "
                    "Pin the version explicitly."
                ),
            )
        org_slug = parsed["org_slug"]
        name = parsed["name"]
        branch = parsed["branch"]
        version = parsed["version"]

        orgs.require_org_member(org_slug, user.get("sub", ""))

        ms8_slug = _slug_for(org_slug, name, branch, version)
        doc = (
            db.get_db()
            .collection(_CAPABILITIES_COLLECTION)
            .document(ms8_slug)
            .get()
        )
        if not doc.exists and branch is None:
            legacy_id = f"{org_slug}/{name}@{version}"
            doc = (
                db.get_db()
                .collection(_CAPABILITIES_COLLECTION)
                .document(_slug(legacy_id))
                .get()
            )
        if not doc.exists:
            label = (
                f"{org_slug}/{name}:{branch}@{version}"
                if branch
                else f"{org_slug}/{name}@{version}"
            )
            raise HTTPException(404, detail=f"capability '{label}' not found")

        object_key = _gcs_object_key_for(org_slug, name, branch, version)
        blob = _get_gcs_client().bucket(_BUCKET_NAME).blob(object_key)
        if not blob.exists() and branch is None:
            blob = _get_gcs_client().bucket(_BUCKET_NAME).blob(
                _gcs_object_key(org_slug, name, version)
            )
        if not blob.exists():
            label = (
                f"{org_slug}/{name}:{branch}@{version}"
                if branch
                else f"{org_slug}/{name}@{version}"
            )
            raise HTTPException(404, detail=f"artifact missing for '{label}'")

        filename_stem = f"{name}-{branch}" if branch else name

        def stream():
            with blob.open("rb") as f:
                while True:
                    chunk = f.read(64 * 1024)
                    if not chunk:
                        break
                    yield chunk

        return StreamingResponse(
            stream(),
            media_type="application/gzip",
            headers={
                "Content-Disposition": f'attachment; filename="{filename_stem}-{version}.tar.gz"'
            },
        )

    return router
