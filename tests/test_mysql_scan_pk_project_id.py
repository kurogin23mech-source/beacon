from __future__ import annotations

import json
import os
import re
import sys

import pytest

THIS = os.path.dirname(__file__)
sys.path.insert(0, os.path.normpath(os.path.join(THIS, "..", "server")))
sys.path.insert(0, os.path.normpath(os.path.join(THIS, "..", "lib")))

import mysql_client as mc


class _FakeCursor:
    def __init__(self, store):
        self.store = store
        self._result = []

    def execute(self, sql, params=()):
        s = " ".join(sql.split())
        table = re.search(r"`([^`]+)`", s).group(1)
        if "WHERE" in s:
            pk = params[0]
            sk = params[1] if len(params) > 1 else ""
            v = self.store.get((table, pk, sk))
            self._result = [{"data": v}] if v is not None else []
        elif s.startswith("SELECT pk, data FROM"):
            self._result = [{"pk": k[1], "data": v}
                            for k, v in self.store.items() if k[0] == table]
        elif s.startswith("SELECT data FROM"):
            self._result = [{"data": v}
                            for k, v in self.store.items() if k[0] == table]
        return len(self._result)

    def fetchone(self):
        return self._result[0] if self._result else None

    def fetchall(self):
        return list(self._result)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _FakeConn:
    def __init__(self, store):
        self.store = store

    def cursor(self):
        return _FakeCursor(self.store)

    def autocommit(self, _v):
        pass

    def commit(self):
        pass

    def rollback(self):
        pass


OWNER = "100953901118675629504"


@pytest.fixture
def fake_db(monkeypatch):
    store: dict = {}
    ptable = mc._table_name("projects")
    store[(ptable, "trailnode-cd652b", "")] = json.dumps({
        "name": "TrailNode", "owner": OWNER,
        "members": [{"user_id": "113315684036322209061", "role": "editor"}],
    })
    store[(ptable, "beacon-b95643", "")] = json.dumps({
        "project_id": "beacon-b95643", "name": "Beacon", "owner": OWNER,
        "members": [],
    })
    monkeypatch.setattr(mc, "_conn", lambda: _FakeConn(store))
    return store


def test_migrated_project_gets_id_from_pk(fake_db):
    rows = mc.list_projects(user_id=OWNER, include_archived=True)
    by_id = {r["project_id"]: r for r in rows}
    assert "trailnode-cd652b" in by_id
    assert by_id["trailnode-cd652b"]["name"] == "TrailNode"
    assert all(r["project_id"] for r in rows)


def test_native_project_id_preserved(fake_db):
    rows = mc.list_projects(user_id=OWNER, include_archived=True)
    by_id = {r["project_id"]: r for r in rows}
    assert by_id["beacon-b95643"]["project_id"] == "beacon-b95643"


def test_list_all_projects_also_carries_pk(fake_db):
    rows = mc.list_all_projects()
    ids = {r["project_id"] for r in rows}
    assert ids == {"trailnode-cd652b", "beacon-b95643"}


def test_scan_without_id_field_is_unchanged(fake_db):
    rows = mc._scan("projects")
    migrated = [r for r in rows if r.get("name") == "TrailNode"]
    assert migrated and "project_id" not in migrated[0]


def test_scan_with_id_field_stamps_pk(fake_db):
    rows = mc._scan("projects", id_field="project_id")
    migrated = [r for r in rows if r.get("name") == "TrailNode"]
    assert migrated and migrated[0]["project_id"] == "trailnode-cd652b"
