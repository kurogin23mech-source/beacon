from __future__ import annotations

import os
import re
import sys

import pytest

THIS = os.path.dirname(__file__)
sys.path.insert(0, os.path.normpath(os.path.join(THIS, "..", "server")))
sys.path.insert(0, os.path.normpath(os.path.join(THIS, "..", "lib")))

import master_identity as mi
import master_store as ms
import mysql_client as mc
import dynamodb_client as dc

ORG = "org-p-u1"
T1 = "2026-07-27T01:00:00+00:00"


def test_master_entities_registered_top_level_mysql():
    assert "master_accounts" in mc.ENTITIES
    assert "master_contacts" in mc.ENTITIES
    assert "master_accounts" not in mc._SUBCOLLECTION_SK_NAMES
    assert "master_contacts" not in mc._SUBCOLLECTION_SK_NAMES
    assert mc.TABLES["master_accounts"].endswith("_master_accounts")


def test_master_entities_registered_top_level_dynamo():
    for ent, key in (("master_accounts", "master_account_id"),
                     ("master_contacts", "master_contact_id")):
        assert ent in dc.TABLES
        assert dc.TABLE_KEY_SCHEMA[ent] == (key, None)


def test_master_entities_not_in_project_cascade():
    assert "master_accounts" not in dc._SUBCOLLECTION_SK_NAMES
    assert "master_contacts" not in dc._SUBCOLLECTION_SK_NAMES


class _FakeCursor:
    def __init__(self, store, log):
        self.store = store
        self.log = log
        self._result = []

    def execute(self, sql, params=()):
        s = " ".join(sql.split())
        table = re.search(r"`([^`]+)`", s).group(1)
        if s.startswith("SELECT data FROM") and "WHERE" in s:
            pk = params[0]
            sk = params[1] if len(params) > 1 else ""
            v = self.store.get((table, pk, sk))
            self._result = [{"data": v}] if v is not None else []
        elif s.startswith("SELECT data FROM"):
            self._result = [{"data": v} for k, v in self.store.items()
                            if k[0] == table]
        elif s.startswith("INSERT INTO"):
            pk, sk, data = params
            self.store[(table, pk, sk)] = data
            self.log.append(("insert", table, pk))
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
    def __init__(self, store, log):
        self.store, self.log = store, log

    def cursor(self):
        return _FakeCursor(self.store, self.log)

    def autocommit(self, _v):
        pass

    def commit(self):
        pass


@pytest.fixture
def mysql_persistence(monkeypatch):
    store, log = {}, []
    monkeypatch.setattr(mc, "_conn", lambda: _FakeConn(store, log))

    class _P:
        def get(self, entity, pk):
            return mc.master_get(entity, pk)

        def put(self, entity, pk, data):
            mc.master_put(entity, pk, data)

        def scan(self, entity):
            return mc.master_scan(entity)

    return _P()


def test_beacon_default_over_mysql_roundtrip(mysql_persistence):
    adapter = ms.BeaconDefaultAdapter(mysql_persistence)
    acc = mi.new_master_account("Acme", org_id=ORG, now=T1, master_account_id="macc-1",
                                external_ref={"system": "salesforce", "ref_id": "SF-1"})
    adapter.put_account(acc, now=T1)
    assert adapter.get_account("macc-1")["name"] == "Acme"
    assert [r["master_account_id"] for r in adapter.list_accounts(ORG)] == ["macc-1"]
    assert adapter.resolve_by_external_ref(ORG, "salesforce", "SF-1")["master_account_id"] == "macc-1"
    assert adapter.list_accounts("org-other") == []


def test_master_primitives_use_correct_tables(mysql_persistence):
    adapter = ms.BeaconDefaultAdapter(mysql_persistence)
    adapter.put_contact(
        mi.new_master_contact("Taro", org_id=ORG, master_account_id="macc-1",
                              now=T1, master_contact_id="mcon-1"), now=T1)
    got = adapter.get_contact("mcon-1")
    assert got is not None and got["name"] == "Taro"
    assert adapter.get_account("mcon-1") is None
