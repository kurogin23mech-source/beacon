from __future__ import annotations

import os
import sys

import pytest

pytest.importorskip("boto3")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))


@pytest.fixture
def ddb():
    import dynamodb_client
    return dynamodb_client


_ROWS = [
    {"project_id": "p-own", "name": "Owned by alice", "owner": "alice", "members": []},
    {"project_id": "p-mem", "name": "Alice is member", "owner": "bob",
     "members": [{"user_id": "alice", "role": "editor"}]},
    {"project_id": "p-other", "name": "Bob's private", "owner": "bob", "members": []},
    {"project_id": "p-orphan", "name": "Ownerless", "members": []},
    {"project_id": "p-orphan2", "name": "Ownerless blank", "owner": "", "members": []},
]


def test_list_projects_excludes_ownerless_for_user(ddb, monkeypatch):
    monkeypatch.setattr(ddb, "_scan_all", lambda *_a, **_k: list(_ROWS))
    ids = {p["project_id"] for p in ddb.list_projects(user_id="alice")}
    assert ids == {"p-own", "p-mem"}
    assert "p-orphan" not in ids
    assert "p-orphan2" not in ids
    assert "p-other" not in ids


def test_list_projects_no_user_returns_all(ddb, monkeypatch):
    monkeypatch.setattr(ddb, "_scan_all", lambda *_a, **_k: list(_ROWS))
    ids = {p["project_id"] for p in ddb.list_projects()}
    assert ids == {"p-own", "p-mem", "p-other", "p-orphan", "p-orphan2"}
