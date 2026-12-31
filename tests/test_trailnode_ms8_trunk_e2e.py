from __future__ import annotations

import io
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import firestore_client as db
import trailnode
import trailnode_orgs as orgs

from fastapi import FastAPI
from fastapi.testclient import TestClient


class _Snapshot:
    def __init__(self, doc_id: str, data: Optional[dict]):
        self.id = doc_id
        self._data = data

    @property
    def exists(self) -> bool:
        return self._data is not None

    def to_dict(self) -> Optional[dict]:
        if self._data is None:
            return None
        return dict(self._data)


class _Document:
    def __init__(self, collection: "_Collection", doc_id: str):
        self._collection = collection
        self.id = doc_id

    def get(self, transaction: Optional[Any] = None) -> _Snapshot:
        return _Snapshot(self.id, self._collection._docs.get(self.id))

    def set(self, data: dict) -> None:
        materialized = _materialize_sentinels(data)
        self._collection._docs[self.id] = materialized


class _Query:
    def __init__(self, collection: "_Collection", filters: Optional[list] = None,
                 order: Optional[tuple] = None, limit: Optional[int] = None):
        self._collection = collection
        self._filters = list(filters or [])
        self._order = order
        self._limit = limit

    def where(self, field: str, op: str, value: Any) -> "_Query":
        return _Query(
            self._collection,
            self._filters + [(field, op, value)],
            self._order,
            self._limit,
        )

    def order_by(self, field: str, direction: Any = None) -> "_Query":
        from google.cloud import firestore as fs

        is_desc = direction == fs.Query.DESCENDING
        return _Query(self._collection, self._filters, (field, is_desc), self._limit)

    def limit(self, n: int) -> "_Query":
        return _Query(self._collection, self._filters, self._order, n)

    def stream(self):
        rows: list[_Snapshot] = []
        for doc_id, data in self._collection._docs.items():
            if all(_match(data, f, op, v) for f, op, v in self._filters):
                rows.append(_Snapshot(doc_id, data))
        if self._order:
            field, is_desc = self._order
            rows.sort(
                key=lambda s: (s.to_dict() or {}).get(field) or "",
                reverse=is_desc,
            )
        if self._limit is not None:
            rows = rows[: self._limit]
        return iter(rows)


def _match(data: Optional[dict], field: str, op: str, value: Any) -> bool:
    if data is None:
        return False
    actual = data.get(field)
    if op == "==":
        return actual == value
    if op == ">=":
        if actual is None or value is None:
            return False
        try:
            return actual >= value
        except TypeError:
            return False
    raise NotImplementedError(f"_match: unsupported op {op!r}")


class _Collection:
    def __init__(self):
        self._docs: dict[str, dict] = {}

    def document(self, doc_id: str) -> _Document:
        return _Document(self, doc_id)

    def where(self, field: str, op: str, value: Any) -> _Query:
        return _Query(self).where(field, op, value)


class _FakeTxn:
    def set(self, ref: "_Document", data: dict) -> None:
        ref.set(data)


class _FakeDB:
    def __init__(self):
        self._collections: dict[str, _Collection] = {}

    def collection(self, name: str) -> _Collection:
        return self._collections.setdefault(name, _Collection())

    def transaction(self) -> _FakeTxn:
        return _FakeTxn()


def _materialize_sentinels(data: dict) -> dict:
    from google.cloud import firestore as fs

    now = datetime.now(timezone.utc)
    out: dict = {}
    for k, v in data.items():
        out[k] = now if v is fs.SERVER_TIMESTAMP else v
    return out


class _FakeBlob:
    def __init__(self, name: str, store: dict):
        self._name = name
        self._store = store

    def upload_from_string(self, data: bytes, content_type: str = "") -> None:
        self._store[self._name] = bytes(data)

    def exists(self) -> bool:
        return self._name in self._store

    def open(self, mode: str = "rb"):
        return io.BytesIO(self._store.get(self._name, b""))


class _FakeBucket:
    def __init__(self, store: dict):
        self._store = store

    def blob(self, name: str) -> _FakeBlob:
        return _FakeBlob(name, self._store)


class _FakeGCSClient:
    def __init__(self):
        self._store: dict[str, bytes] = {}

    def bucket(self, _name: str) -> _FakeBucket:
        return _FakeBucket(self._store)


OWNER_SUB = "owner-sub-aaaaa"
OWNER_EMAIL = "owner@example.test"
ORG_SLUG = "test-org"
ORG_MEMBERSHIPS = {OWNER_SUB: {ORG_SLUG}}


@pytest.fixture
def fake_app(monkeypatch):
    fake_db = _FakeDB()
    fake_gcs = _FakeGCSClient()

    real_fc_in_trailnode = trailnode.db
    monkeypatch.setattr(real_fc_in_trailnode, "_db", fake_db)
    monkeypatch.setattr(real_fc_in_trailnode, "get_db", lambda: fake_db)
    monkeypatch.setattr(db, "_db", fake_db)
    monkeypatch.setattr(db, "get_db", lambda: fake_db)
    monkeypatch.setattr(trailnode, "_gcs_client", fake_gcs)
    monkeypatch.setattr(trailnode, "_get_gcs_client", lambda: fake_gcs)

    from google.cloud import firestore as fs
    monkeypatch.setattr(fs, "transactional", lambda fn: fn)

    def fake_require_member(org_slug: str, user_sub: str) -> None:
        if user_sub not in ORG_MEMBERSHIPS or org_slug not in ORG_MEMBERSHIPS[user_sub]:
            from fastapi import HTTPException

            raise HTTPException(403, detail=f"not a member of {org_slug}")

    monkeypatch.setattr(orgs, "require_org_member", fake_require_member)
    monkeypatch.setattr(
        orgs, "list_org_slugs_for_user", lambda sub: ORG_MEMBERSHIPS.get(sub, set())
    )

    async def fake_require_auth():
        return {"sub": OWNER_SUB, "email": OWNER_EMAIL}

    app = FastAPI()
    app.include_router(trailnode.make_router(fake_require_auth))
    return app, fake_db, fake_gcs


def _push(client: TestClient, ref: str, manifest: dict, *, files_name: str = "x"):
    return client.put(
        f"/api/trailnode/capabilities/{ref}",
        data={"manifest": json.dumps(manifest)},
        files={"artifact": (f"{files_name}.tar.gz", b"tar-bytes-here", "application/gzip")},
    )


def _bare_manifest(org: str = ORG_SLUG, name: str = "foo") -> dict:
    return {
        "schema_version": "0.1",
        "id": f"{org}/{name}",
        "name": name,
        "type": "skill",
        "description": "test capability",
        "author": "alice",
    }


def test_bare_id_first_push_assigns_trunk_version(fake_app, monkeypatch):
    app, fake_db, _ = fake_app
    monkeypatch.setattr(trailnode, "_today_utc_str", lambda: "2026-06-07")
    client = TestClient(app)

    resp = _push(client, f"{ORG_SLUG}/foo", _bare_manifest())
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == f"{ORG_SLUG}/foo@2026-06-07.1"
    assert body["version"] == "2026-06-07.1"
    assert body["branch"] is None
    assert body["base_trunk"] is None

    ns = (
        fake_db.collection(trailnode._NAMESPACES_COLLECTION)
        .document(f"{ORG_SLUG}__foo")
        .get()
        .to_dict()
    )
    assert ns is not None
    assert ns["owner_sub"] == OWNER_SUB
    assert ns["owner_email"] == OWNER_EMAIL


def test_owner_second_push_increments_trunk_version(fake_app, monkeypatch):
    app, _, _ = fake_app
    monkeypatch.setattr(trailnode, "_today_utc_str", lambda: "2026-06-07")
    client = TestClient(app)

    r1 = _push(client, f"{ORG_SLUG}/foo", _bare_manifest())
    assert r1.status_code == 200
    assert r1.json()["version"] == "2026-06-07.1"

    r2 = _push(client, f"{ORG_SLUG}/foo", _bare_manifest())
    assert r2.status_code == 200
    assert r2.json()["version"] == "2026-06-07.2"
    assert r2.json()["branch"] is None


def test_owner_third_push_continues_sequence(fake_app, monkeypatch):
    app, _, _ = fake_app
    monkeypatch.setattr(trailnode, "_today_utc_str", lambda: "2026-06-07")
    client = TestClient(app)

    for expected_n in (1, 2, 3):
        resp = _push(client, f"{ORG_SLUG}/foo", _bare_manifest())
        assert resp.status_code == 200
        assert resp.json()["version"] == f"2026-06-07.{expected_n}"


def test_push_with_legacy_versioned_id_still_auto_assigns(fake_app, monkeypatch):
    app, _, _ = fake_app
    monkeypatch.setattr(trailnode, "_today_utc_str", lambda: "2026-06-07")
    client = TestClient(app)

    legacy_manifest = {
        "schema_version": "0.1",
        "id": f"{ORG_SLUG}/foo@9.9.9",
        "name": "foo",
        "type": "skill",
        "version": "9.9.9",
        "description": "legacy",
        "author": "alice",
    }
    resp = _push(client, f"{ORG_SLUG}/foo@9.9.9", legacy_manifest)
    assert resp.status_code == 200, resp.text
    assert resp.json()["version"] == "2026-06-07.1"
    assert resp.json()["id"] == f"{ORG_SLUG}/foo@2026-06-07.1"


def test_push_with_branch_in_url_rejected_409(fake_app):
    app, _, _ = fake_app
    client = TestClient(app)

    resp = _push(client, f"{ORG_SLUG}/foo:bob", _bare_manifest())
    assert resp.status_code == 409, resp.text
    assert "branch" in resp.json()["detail"].lower()


def test_pull_pinned_version_returns_stored_manifest(fake_app, monkeypatch):
    app, _, _ = fake_app
    monkeypatch.setattr(trailnode, "_today_utc_str", lambda: "2026-06-07")
    client = TestClient(app)

    pushed = _push(client, f"{ORG_SLUG}/foo", _bare_manifest()).json()
    cap_id = pushed["id"]

    resp = client.get(f"/api/trailnode/capabilities/{cap_id}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == cap_id
    assert body["version"] == "2026-06-07.1"
    assert body["branch"] is None
    assert body["uploaded_by"] == OWNER_SUB
    assert body["org_slug"] == ORG_SLUG
    assert isinstance(body["artifact_url"], list) and body["artifact_url"]


def test_pull_without_version_returns_400_pointing_at_e86(fake_app, monkeypatch):
    app, _, _ = fake_app
    monkeypatch.setattr(trailnode, "_today_utc_str", lambda: "2026-06-07")
    client = TestClient(app)
    _push(client, f"{ORG_SLUG}/foo", _bare_manifest())

    resp = client.get(f"/api/trailnode/capabilities/{ORG_SLUG}/foo")
    assert resp.status_code == 400
    assert "version is required" in resp.json()["detail"]
    assert "e-86" in resp.json()["detail"]


def test_push_returns_409_when_version_slot_already_taken(fake_app, monkeypatch):
    app, fake_db, _ = fake_app
    monkeypatch.setattr(trailnode, "_today_utc_str", lambda: "2026-06-07")
    client = TestClient(app)

    existing_slug = f"{ORG_SLUG}__foo__2026-06-07.1"
    fake_db.collection(trailnode._CAPABILITIES_COLLECTION).document(
        existing_slug
    ).set(
        {
            "id": f"{ORG_SLUG}/foo@2026-06-07.1",
            "name": "foo",
            "org_slug": ORG_SLUG,
            "version": "2026-06-07.1",
            "branch": None,
            "type": "skill",
            "deleted_at": None,
        }
    )

    monkeypatch.setattr(
        trailnode, "_query_existing_versions",
        lambda org, name, branch: [],
    )

    resp = _push(client, f"{ORG_SLUG}/foo", _bare_manifest())
    assert resp.status_code == 409, resp.text
    assert "concurrent push" in resp.json()["detail"].lower() or "retry" in resp.json()["detail"].lower()
