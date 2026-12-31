from __future__ import annotations

import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))


class _FakeFirestoreClient:
    def __init__(self):
        self.docs: dict[tuple, dict] = {}
        self.subdocs: dict[tuple, dict] = {}

    def collection(self, name):
        return _FakeCollectionRef(self, name)

    def transaction(self):
        return _FakeTransaction(self)


class _FakeCollectionRef:
    def __init__(self, client, name, parent=None, filters=None, order=None,
                 limit_n=None):
        self.client = client
        self.name = name
        self.parent = parent
        self.filters = list(filters or [])
        self.order = order
        self.limit_n = limit_n

    def document(self, doc_id):
        return _FakeDocumentRef(self.client, self.name, doc_id, self.parent)

    def where(self, field, op, value):
        new_filters = self.filters + [(field, op, value)]
        return _FakeCollectionRef(
            self.client, self.name, self.parent,
            new_filters, self.order, self.limit_n,
        )

    def order_by(self, field):
        return _FakeCollectionRef(
            self.client, self.name, self.parent,
            self.filters, field, self.limit_n,
        )

    def limit(self, n):
        return _FakeCollectionRef(
            self.client, self.name, self.parent,
            self.filters, self.order, n,
        )

    def _iter_docs(self):
        if self.parent is None:
            keys = [k for k in self.client.docs if k[0] == self.name]
            for col, did in keys:
                yield did, self.client.docs[(col, did)]
        else:
            pcol, pdid = self.parent
            keys = [
                k for k in self.client.subdocs
                if k[0] == pcol and k[1] == pdid and k[2] == self.name
            ]
            for _col, _did, _sub, sdid in keys:
                yield sdid, self.client.subdocs[(_col, _did, _sub, sdid)]

    def stream(self, transaction=None):
        rows = list(self._iter_docs())
        for field, op, value in self.filters:
            if op == "==":
                rows = [(d, data) for d, data in rows if data.get(field) == value]
            elif op == ">":
                rows = [(d, data) for d, data in rows if data.get(field, "") > value]
            else:
                raise NotImplementedError(f"_FakeCollectionRef.where op={op}")
        if self.order:
            rows.sort(key=lambda pair: pair[1].get(self.order, ""))
        if self.limit_n:
            rows = rows[: self.limit_n]
        for did, data in rows:
            yield _FakeDocSnap(did, data)


class _FakeDocumentRef:
    def __init__(self, client, collection, doc_id, parent=None):
        self.client = client
        self.collection_name = collection
        self.doc_id = doc_id
        self.parent = parent

    @property
    def id(self):
        return self.doc_id

    def collection(self, name):
        return _FakeCollectionRef(
            self.client, name,
            parent=(self.collection_name, self.doc_id),
        )

    def get(self, transaction=None):
        if self.parent is None:
            data = self.client.docs.get((self.collection_name, self.doc_id))
        else:
            pcol, pdid = self.parent
            data = self.client.subdocs.get(
                (pcol, pdid, self.collection_name, self.doc_id)
            )
        return _FakeDocSnap(self.doc_id, data)

    def set(self, data, merge=False):
        if self.parent is None:
            existing = self.client.docs.get((self.collection_name, self.doc_id), {})
            new_data = {**existing, **data} if merge else dict(data)
            self.client.docs[(self.collection_name, self.doc_id)] = new_data
        else:
            pcol, pdid = self.parent
            key = (pcol, pdid, self.collection_name, self.doc_id)
            existing = self.client.subdocs.get(key, {})
            new_data = {**existing, **data} if merge else dict(data)
            self.client.subdocs[key] = new_data


class _FakeDocSnap:
    def __init__(self, doc_id, data):
        self.id = doc_id
        self._data = data

    @property
    def exists(self):
        return self._data is not None

    def to_dict(self):
        return None if self._data is None else dict(self._data)


class _FakeTransaction:
    def __init__(self, client):
        self.client = client

    def set(self, ref, data):
        if ref.parent is None:
            self.client.docs[(ref.collection_name, ref.doc_id)] = dict(data)
        else:
            pcol, pdid = ref.parent
            self.client.subdocs[(pcol, pdid, ref.collection_name, ref.doc_id)] = dict(data)


@pytest.fixture
def firestore_client(monkeypatch):
    monkeypatch.setenv("BEACON_ENV", "dev")
    fake_db = _FakeFirestoreClient()

    fake_firestore_module = type("FakeFirestoreModule", (), {})()

    def transactional(fn):
        def run(transaction):
            return fn(transaction)
        return run

    fake_firestore_module.transactional = transactional

    class _FakeFirestoreClientCls:
        def __init__(self, *_a, **_kw):
            pass

    fake_firestore_module.Client = _FakeFirestoreClientCls

    fake_google = type("FakeGoogleNS", (), {})()
    fake_google_cloud = type("FakeGoogleCloud", (), {})()
    fake_google_cloud.firestore = fake_firestore_module
    fake_google.cloud = fake_google_cloud
    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setitem(sys.modules, "google.cloud", fake_google_cloud)
    monkeypatch.setitem(sys.modules, "google.cloud.firestore", fake_firestore_module)

    if "firestore_client" in sys.modules:
        monkeypatch.delitem(sys.modules, "firestore_client")
    import firestore_client as fc

    monkeypatch.setattr(fc, "get_db", lambda: fake_db)
    yield fc


_REQUIRED_TABLES = [
    ("beacon-dev-bus_event_approvals", "project_id", "event_id"),
]


@pytest.fixture
def ddb_client(monkeypatch):
    monkeypatch.setenv("BEACON_STORE_BACKEND", "dynamodb")
    monkeypatch.setenv("BEACON_ENV", "dev")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")

    moto = pytest.importorskip("moto")
    import boto3

    mock_ctx = moto.mock_aws()
    mock_ctx.start()
    try:
        ddb = boto3.resource("dynamodb", region_name="us-east-1")
        for name, pk, sk in _REQUIRED_TABLES:
            ddb.create_table(
                TableName=name,
                KeySchema=[
                    {"AttributeName": pk, "KeyType": "HASH"},
                    {"AttributeName": sk, "KeyType": "RANGE"},
                ],
                AttributeDefinitions=[
                    {"AttributeName": pk, "AttributeType": "S"},
                    {"AttributeName": sk, "AttributeType": "S"},
                ],
                BillingMode="PAY_PER_REQUEST",
            )
        sys.modules.pop("dynamodb_client", None)
        import dynamodb_client as db
        yield db
    finally:
        mock_ctx.stop()
        sys.modules.pop("dynamodb_client", None)


PID_A = "proj-aaa"
PID_B = "proj-bbb"
USER_S = "user-sender"
USER_R = "user-receiver"


def _seed_mixed_rows(client, project_id):
    client.put_bus_event_approval(
        project_id, "evt-approved-old",
        approval_status="approved",
        sender_user_id=USER_S, receiver_user_id=USER_R,
        decision_by=USER_R,
        decision_at="2026-06-14T10:00:00.000000Z",
    )
    time.sleep(0.002)
    client.put_bus_event_approval(
        project_id, "evt-denied-new",
        approval_status="denied",
        sender_user_id=USER_S, receiver_user_id=USER_R,
        decision_by=USER_R,
        decision_at="2026-06-14T12:00:00.000000Z",
    )
    client.put_bus_event_approval(
        project_id, "evt-pending",
        approval_status="pending",
        sender_user_id=USER_S, receiver_user_id=USER_R,
    )
    client.put_bus_event_approval(
        project_id, "evt-auto",
        approval_status="auto",
        sender_user_id=USER_S, receiver_user_id=USER_R,
    )


def test_firestore_list_decided_excludes_pending_and_auto(firestore_client):
    _seed_mixed_rows(firestore_client, PID_A)
    out = firestore_client.list_decided_approvals(PID_A)
    ids = sorted(r["event_id"] for r in out)
    assert ids == ["evt-approved-old", "evt-denied-new"], (
        f"pending / auto must not leak into audit, got {ids!r}"
    )


def test_dynamodb_list_decided_excludes_pending_and_auto(ddb_client):
    _seed_mixed_rows(ddb_client, PID_A)
    out = ddb_client.list_decided_approvals(PID_A)
    ids = sorted(r["event_id"] for r in out)
    assert ids == ["evt-approved-old", "evt-denied-new"], (
        f"pending / auto must not leak into audit, got {ids!r}"
    )


def test_dual_backend_parity(firestore_client, ddb_client):
    _seed_mixed_rows(firestore_client, PID_A)
    _seed_mixed_rows(ddb_client, PID_A)
    fs_out = firestore_client.list_decided_approvals(PID_A)
    dd_out = ddb_client.list_decided_approvals(PID_A)

    assert sorted(r["event_id"] for r in fs_out) == sorted(
        r["event_id"] for r in dd_out
    )
    assert fs_out[0]["event_id"] == "evt-denied-new"
    assert dd_out[0]["event_id"] == "evt-denied-new"
    for row in fs_out + dd_out:
        assert set(row.keys()) >= {
            "event_id", "approval_status", "decision_by", "decision_at",
            "created_at", "sender_user_id", "receiver_user_id",
        }
        assert "project_id" not in row, (
            "internal PK must not leak through audit surface"
        )


def _seed_n_decided(client, project_id, n):
    for i in range(n):
        client.put_bus_event_approval(
            project_id, f"evt-{i:03d}",
            approval_status="approved",
            sender_user_id=USER_S, receiver_user_id=USER_R,
            decision_by=USER_R,
            decision_at=f"2026-06-14T{i:02d}:00:00.000000Z",
        )


def test_firestore_limit_and_newest_first(firestore_client):
    _seed_n_decided(firestore_client, PID_A, n=10)
    out = firestore_client.list_decided_approvals(PID_A, limit=3)
    assert len(out) == 3
    assert [r["event_id"] for r in out] == ["evt-009", "evt-008", "evt-007"]


def test_dynamodb_limit_and_newest_first(ddb_client):
    _seed_n_decided(ddb_client, PID_A, n=10)
    out = ddb_client.list_decided_approvals(PID_A, limit=3)
    assert len(out) == 3
    assert [r["event_id"] for r in out] == ["evt-009", "evt-008", "evt-007"]


def test_firestore_cross_project_isolation(firestore_client):
    firestore_client.put_bus_event_approval(
        PID_A, "evt-shared-id",
        approval_status="approved",
        sender_user_id=USER_S, receiver_user_id=USER_R,
        decision_by=USER_R, decision_at="2026-06-14T10:00:00.000000Z",
    )
    firestore_client.put_bus_event_approval(
        PID_B, "evt-shared-id",
        approval_status="denied",
        sender_user_id=USER_S, receiver_user_id=USER_R,
        decision_by=USER_R, decision_at="2026-06-14T11:00:00.000000Z",
    )
    a = firestore_client.list_decided_approvals(PID_A)
    b = firestore_client.list_decided_approvals(PID_B)
    assert len(a) == 1 and a[0]["approval_status"] == "approved"
    assert len(b) == 1 and b[0]["approval_status"] == "denied"


def test_dynamodb_cross_project_isolation(ddb_client):
    ddb_client.put_bus_event_approval(
        PID_A, "evt-shared-id",
        approval_status="approved",
        sender_user_id=USER_S, receiver_user_id=USER_R,
        decision_by=USER_R, decision_at="2026-06-14T10:00:00.000000Z",
    )
    ddb_client.put_bus_event_approval(
        PID_B, "evt-shared-id",
        approval_status="denied",
        sender_user_id=USER_S, receiver_user_id=USER_R,
        decision_by=USER_R, decision_at="2026-06-14T11:00:00.000000Z",
    )
    a = ddb_client.list_decided_approvals(PID_A)
    b = ddb_client.list_decided_approvals(PID_B)
    assert len(a) == 1 and a[0]["approval_status"] == "approved"
    assert len(b) == 1 and b[0]["approval_status"] == "denied"


def test_firestore_empty_returns_empty_list(firestore_client):
    out = firestore_client.list_decided_approvals(PID_A)
    assert out == []


def test_dynamodb_empty_returns_empty_list(ddb_client):
    out = ddb_client.list_decided_approvals(PID_A)
    assert out == []


@pytest.mark.parametrize("backend", ["firestore", "dynamodb", "mysql"])
def test_store_router_reexports_list_decided_approvals(backend):
    import subprocess

    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; sys.path.insert(0, 'server'); "
            "import store_router as db; "
            "assert hasattr(db, 'list_decided_approvals'), "
            "'store_router must re-export list_decided_approvals'",
        ],
        cwd=repo_root,
        env={**os.environ, "BEACON_STORE_BACKEND": backend},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, (
        f"store_router({backend}) must re-export list_decided_approvals so "
        f"app.py's db.list_decided_approvals resolves; stderr:\n{result.stderr}"
    )
