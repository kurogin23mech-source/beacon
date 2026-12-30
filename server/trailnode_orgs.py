from __future__ import annotations

import logging
import os
import re

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import JSONResponse
from google.cloud import firestore as fs

import firestore_client as db

logger = logging.getLogger(__name__)

_ENV = os.environ.get("BEACON_ENV", "dev")
_ORGS_COLLECTION = "orgs" if _ENV == "prod" else "orgs-dev"
_MEMBERSHIPS_COLLECTION = "memberships" if _ENV == "prod" else "memberships-dev"

_SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}$")
_MAX_NAME_LEN = 64


def _membership_doc_id(slug: str, user_sub: str) -> str:
    return f"{slug}__{user_sub}"


def _validate_slug(slug: str) -> None:
    if not _SLUG_PATTERN.match(slug):
        raise HTTPException(
            status_code=400,
            detail=(
                f"invalid org slug '{slug}': must be lowercase letters, "
                "digits, or hyphens (2-32 chars, must start with letter or digit)"
            ),
        )


def _derive_slug_from_name(name: str) -> str:
    s = name.lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = re.sub(r"-+", "-", s).strip("-")
    return s[:32]


def _get_org_doc(slug: str) -> dict | None:
    doc = db.get_db().collection(_ORGS_COLLECTION).document(slug).get()
    return doc.to_dict() if doc.exists else None


def _get_membership(slug: str, user_sub: str) -> dict | None:
    doc = (
        db.get_db()
        .collection(_MEMBERSHIPS_COLLECTION)
        .document(_membership_doc_id(slug, user_sub))
        .get()
    )
    return doc.to_dict() if doc.exists else None


def _serialize_org(data: dict) -> dict:
    out = dict(data)
    if hasattr(out.get("created_at"), "isoformat"):
        out["created_at"] = out["created_at"].isoformat()
    return out


def _serialize_membership(data: dict) -> dict:
    out = dict(data)
    if hasattr(out.get("invited_at"), "isoformat"):
        out["invited_at"] = out["invited_at"].isoformat()
    return out


def is_member(slug: str, user_sub: str) -> bool:
    if not slug or not user_sub:
        return False
    return _get_membership(slug, user_sub) is not None


def get_role(slug: str, user_sub: str) -> str | None:
    m = _get_membership(slug, user_sub)
    return m.get("role") if m else None


def require_org_member(slug: str, user_sub: str) -> None:
    if not is_member(slug, user_sub):
        raise HTTPException(
            status_code=403,
            detail=f"user is not a member of org '{slug}'",
        )


def list_org_slugs_for_user(user_sub: str) -> set[str]:
    if not user_sub:
        return set()
    docs = (
        db.get_db()
        .collection(_MEMBERSHIPS_COLLECTION)
        .where("user_sub", "==", user_sub)
        .stream()
    )
    return {
        slug
        for slug in (m.to_dict().get("org_slug") for m in docs)
        if slug
    }


def list_orgs_for_user(user_sub: str) -> list[dict]:
    membership_docs = (
        db.get_db()
        .collection(_MEMBERSHIPS_COLLECTION)
        .where("user_sub", "==", user_sub)
        .stream()
    )
    org_slugs = [m.to_dict().get("org_slug") for m in membership_docs]
    org_slugs = [s for s in org_slugs if s]

    out: list[dict] = []
    for slug in org_slugs:
        data = _get_org_doc(slug)
        if data:
            out.append(_serialize_org(data))
    return out


def _count_owners(slug: str) -> int:
    docs = (
        db.get_db()
        .collection(_MEMBERSHIPS_COLLECTION)
        .where("org_slug", "==", slug)
        .where("role", "==", "owner")
        .stream()
    )
    return sum(1 for _ in docs)


def make_router(require_auth) -> APIRouter:
    router = APIRouter(prefix="/api/trailnode/orgs", tags=["trailnode-orgs"])

    @router.post("")
    async def create_org(
        body: dict = Body(...),
        user: dict = Depends(require_auth),
    ) -> JSONResponse:
        name = (body.get("name") or "").strip()
        if not name or len(name) > _MAX_NAME_LEN:
            raise HTTPException(
                400, detail=f"name must be 1..{_MAX_NAME_LEN} chars"
            )
        slug = (body.get("slug") or _derive_slug_from_name(name)).strip()
        _validate_slug(slug)

        user_sub = user.get("sub", "")
        user_email = user.get("email", "")
        if not user_sub:
            raise HTTPException(401, detail="caller has no sub claim")

        db_client = db.get_db()
        org_ref = db_client.collection(_ORGS_COLLECTION).document(slug)
        if org_ref.get().exists:
            raise HTTPException(
                409, detail=f"org slug '{slug}' already exists"
            )

        org_data = {
            "slug": slug,
            "name": name,
            "owner_sub": user_sub,
            "created_at": fs.SERVER_TIMESTAMP,
        }
        org_ref.set(org_data)

        membership_data = {
            "org_slug": slug,
            "user_sub": user_sub,
            "user_email": user_email,
            "role": "owner",
            "invited_by_sub": user_sub,
            "invited_at": fs.SERVER_TIMESTAMP,
        }
        db_client.collection(_MEMBERSHIPS_COLLECTION).document(
            _membership_doc_id(slug, user_sub)
        ).set(membership_data)

        logger.info("trailnode orgs: created %s by %s", slug, user_email or user_sub)

        created = _get_org_doc(slug) or org_data
        return JSONResponse(_serialize_org(created))

    @router.get("")
    async def list_orgs(user: dict = Depends(require_auth)) -> JSONResponse:
        return JSONResponse(list_orgs_for_user(user.get("sub", "")))

    @router.get("/{slug}")
    async def get_org(
        slug: str, user: dict = Depends(require_auth)
    ) -> JSONResponse:
        _validate_slug(slug)
        if not is_member(slug, user.get("sub", "")):
            raise HTTPException(404, detail=f"org '{slug}' not found")
        data = _get_org_doc(slug)
        if data is None:
            raise HTTPException(404, detail=f"org '{slug}' not found")
        return JSONResponse(_serialize_org(data))

    @router.post("/{slug}/invite")
    async def invite_member(
        slug: str,
        body: dict = Body(...),
        user: dict = Depends(require_auth),
    ) -> JSONResponse:
        _validate_slug(slug)
        user_sub = user.get("sub", "")
        if get_role(slug, user_sub) != "owner":
            raise HTTPException(403, detail="only owners can invite members")

        email = (body.get("email") or "").strip().lower()
        if not email:
            raise HTTPException(400, detail="email is required")
        role = (body.get("role") or "member").strip()
        if role not in ("owner", "member"):
            raise HTTPException(400, detail="role must be 'owner' or 'member'")

        target = db.find_user_by_email(email)
        if target is None:
            raise HTTPException(
                404,
                detail=(
                    f"no user found with email '{email}'. "
                    "They need to `beacon auth login` once before being invited."
                ),
            )
        target_sub, target_data = target

        membership_id = _membership_doc_id(slug, target_sub)
        member_ref = (
            db.get_db().collection(_MEMBERSHIPS_COLLECTION).document(membership_id)
        )
        if member_ref.get().exists:
            raise HTTPException(
                409, detail=f"user '{email}' is already a member of '{slug}'"
            )

        membership_data = {
            "org_slug": slug,
            "user_sub": target_sub,
            "user_email": target_data.get("email", email),
            "role": role,
            "invited_by_sub": user_sub,
            "invited_at": fs.SERVER_TIMESTAMP,
        }
        member_ref.set(membership_data)
        logger.info(
            "trailnode orgs: invited %s into %s by %s",
            email, slug, user.get("email", user_sub),
        )

        saved = member_ref.get().to_dict() or membership_data
        return JSONResponse(_serialize_membership(saved))

    @router.get("/{slug}/members")
    async def list_members(
        slug: str, user: dict = Depends(require_auth)
    ) -> JSONResponse:
        _validate_slug(slug)
        require_org_member(slug, user.get("sub", ""))

        docs = (
            db.get_db()
            .collection(_MEMBERSHIPS_COLLECTION)
            .where("org_slug", "==", slug)
            .stream()
        )
        return JSONResponse([_serialize_membership(d.to_dict()) for d in docs])

    @router.delete("/{slug}/members/{target_sub}")
    async def remove_member(
        slug: str,
        target_sub: str,
        user: dict = Depends(require_auth),
    ) -> JSONResponse:
        _validate_slug(slug)
        caller_sub = user.get("sub", "")
        if get_role(slug, caller_sub) != "owner":
            raise HTTPException(403, detail="only owners can remove members")

        target = _get_membership(slug, target_sub)
        if target is None:
            raise HTTPException(
                404, detail=f"user '{target_sub}' is not a member of '{slug}'"
            )

        if target.get("role") == "owner" and _count_owners(slug) <= 1:
            raise HTTPException(
                400,
                detail=(
                    "cannot remove the last owner; promote another member to "
                    "owner first"
                ),
            )

        db.get_db().collection(_MEMBERSHIPS_COLLECTION).document(
            _membership_doc_id(slug, target_sub)
        ).delete()
        logger.info(
            "trailnode orgs: removed %s from %s by %s",
            target_sub, slug, user.get("email", caller_sub),
        )
        return JSONResponse({"removed": target_sub, "org_slug": slug})

    @router.post("/{slug}/leave")
    async def leave_org(
        slug: str, user: dict = Depends(require_auth)
    ) -> JSONResponse:
        _validate_slug(slug)
        caller_sub = user.get("sub", "")
        membership = _get_membership(slug, caller_sub)
        if membership is None:
            raise HTTPException(
                404, detail=f"you are not a member of '{slug}'"
            )
        if membership.get("role") == "owner" and _count_owners(slug) <= 1:
            raise HTTPException(
                400,
                detail=(
                    "you are the last owner; promote another member to owner "
                    "before leaving (or use `trailnode org` admin commands)"
                ),
            )
        db.get_db().collection(_MEMBERSHIPS_COLLECTION).document(
            _membership_doc_id(slug, caller_sub)
        ).delete()
        logger.info(
            "trailnode orgs: %s left %s", user.get("email", caller_sub), slug
        )
        return JSONResponse({"left": slug})

    return router
