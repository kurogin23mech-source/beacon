from __future__ import annotations

import os
import sys

import pytest

THIS = os.path.dirname(__file__)
sys.path.insert(0, os.path.normpath(os.path.join(THIS, "..", "server")))
sys.path.insert(0, os.path.normpath(os.path.join(THIS, "..", "lib")))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

from fastapi import FastAPI
from fastapi.testclient import TestClient

import cli_pairing
import routers_auth


class _SharedStore:
    def __init__(self):
        self.rows: dict[tuple[str, str], dict] = {}

    def master_get(self, entity, pk):
        row = self.rows.get((entity, pk))
        return dict(row) if row is not None else None

    def master_put(self, entity, pk, data):
        self.rows[(entity, pk)] = dict(data)


class _Clock:
    def __init__(self, t=1_800_000_000):
        self.t = t

    def __call__(self):
        return self.t


def _instance(store, *, user=None, clock=None, minted=None):
    user = user or {"sub": "u1", "email": "u1@example.com"}
    table = cli_pairing.PairingTable(
        cli_pairing.StorePersistence(store), clock=clock or _Clock()
    )

    def _mint(sub, email):
        if minted is not None:
            minted.append((sub, email))
        return (f"bcli.{sub}", 4102444800)

    app = FastAPI()
    app.include_router(routers_auth.make_router(
        require_auth=lambda: user,
        make_cli_token=_mint,
        get_local_dev_enabled=lambda: False,
        get_auth_provider=lambda: "firebase",
        pairing_table=table,
    ))
    return TestClient(app)


def test_login_completes_when_every_step_lands_on_a_different_instance():
    store = _SharedStore()
    minted: list = []
    a, b, c = (_instance(store, minted=minted) for _ in range(3))

    code = a.post("/api/auth/cli-start").json()["code"]
    assert b.get("/api/auth/cli-poll", params={"code": code}).json() == {"status": "pending"}
    assert c.get("/api/auth/cli-poll", params={"code": code}).json() == {"status": "pending"}

    r = b.post("/api/auth/cli-approve", json={"code": code})
    assert r.status_code == 200, r.text
    assert r.json() == {"status": "approved", "email": "u1@example.com"}

    got = c.get("/api/auth/cli-poll", params={"code": code})
    assert got.status_code == 200, got.text
    assert got.json()["status"] == "approved"
    assert got.json()["id_token"] == "bcli.u1"
    assert minted == [("u1", "u1@example.com")]


def test_code_is_matched_case_insensitively_across_instances():
    store = _SharedStore()
    a, b = _instance(store), _instance(store)
    code = a.post("/api/auth/cli-start").json()["code"]
    assert b.post("/api/auth/cli-approve", json={"code": code.lower()}).status_code == 200
    assert a.get("/api/auth/cli-poll", params={"code": code.lower()}).json()["status"] == "approved"


def test_poll_is_one_time_across_instances():
    store = _SharedStore()
    a, b = _instance(store), _instance(store)
    code = a.post("/api/auth/cli-start").json()["code"]
    a.post("/api/auth/cli-approve", json={"code": code})
    assert a.get("/api/auth/cli-poll", params={"code": code}).json()["status"] == "approved"
    replay = b.get("/api/auth/cli-poll", params={"code": code})
    assert replay.status_code == 409, replay.text
    assert "already used" in replay.json()["detail"]


def test_re_pressing_authorize_after_login_completed_still_reads_as_success():
    store = _SharedStore()
    owner = _instance(store, user={"sub": "u1", "email": "u1@example.com"})
    intruder = _instance(store, user={"sub": "u2", "email": "u2@example.com"})
    code = owner.post("/api/auth/cli-start").json()["code"]
    owner.post("/api/auth/cli-approve", json={"code": code})
    assert owner.get("/api/auth/cli-poll", params={"code": code}).json()["status"] == "approved"
    again = owner.post("/api/auth/cli-approve", json={"code": code})
    assert again.status_code == 200, again.text
    assert again.json()["status"] == "approved"
    assert intruder.post("/api/auth/cli-approve", json={"code": code}).status_code == 409
    assert store.rows[(cli_pairing.ENTITY, code)]["status"] == cli_pairing.STATUS_CONSUMED


def test_code_expires_after_ttl_on_every_instance():
    store = _SharedStore()
    clock = _Clock()
    a, b = _instance(store, clock=clock), _instance(store, clock=clock)
    code = a.post("/api/auth/cli-start").json()["code"]
    clock.t += cli_pairing.TTL_SECONDS + 1
    assert b.post("/api/auth/cli-approve", json={"code": code}).status_code == 410
    assert b.get("/api/auth/cli-poll", params={"code": code}).status_code == 410


def test_unknown_code_is_404():
    store = _SharedStore()
    a = _instance(store)
    assert a.get("/api/auth/cli-poll", params={"code": "NOPE1234"}).status_code == 404
    assert a.get("/api/auth/cli-poll", params={"code": ""}).status_code == 404
    assert a.post("/api/auth/cli-approve", json={"code": "NOPE1234"}).status_code == 404


def test_another_account_cannot_take_over_an_approved_code():
    store = _SharedStore()
    owner = _instance(store, user={"sub": "u1", "email": "u1@example.com"})
    intruder = _instance(store, user={"sub": "u2", "email": "u2@example.com"})
    code = owner.post("/api/auth/cli-start").json()["code"]
    assert owner.post("/api/auth/cli-approve", json={"code": code}).status_code == 200
    r = intruder.post("/api/auth/cli-approve", json={"code": code})
    assert r.status_code == 409, r.text
    assert owner.post("/api/auth/cli-approve", json={"code": code}).status_code == 200
    assert owner.get("/api/auth/cli-poll", params={"code": code}).json()["id_token"] == "bcli.u1"


def test_approve_without_sub_is_rejected():
    store = _SharedStore()
    a = _instance(store, user={"email": "nosub@example.com"})
    code = a.post("/api/auth/cli-start").json()["code"]
    assert a.post("/api/auth/cli-approve", json={"code": code}).status_code == 400


def test_stored_record_keeps_no_browser_token_and_only_integer_numbers():
    store = _SharedStore()
    a = _instance(store)
    code = a.post("/api/auth/cli-start").json()["code"]
    a.post("/api/auth/cli-approve", json={"code": code},
           headers={"Authorization": "Bearer browser-id-token-must-not-be-stored"})
    row = store.rows[(cli_pairing.ENTITY, code)]
    assert "id_token" not in row
    assert "browser-id-token-must-not-be-stored" not in repr(row)
    assert row["status"] == "approved" and row["sub"] == "u1"
    for k, v in row.items():
        assert not isinstance(v, float), (k, v)


def test_code_is_consumed_before_the_token_is_minted():
    store = _SharedStore()
    table = cli_pairing.PairingTable(cli_pairing.StorePersistence(store))
    code = table.start()
    table.approve(code, sub="u1", email="u1@example.com")
    assert table.poll(code)["status"] == "approved"
    assert store.rows[(cli_pairing.ENTITY, code)]["status"] == cli_pairing.STATUS_CONSUMED


def test_start_does_not_reuse_a_live_code():
    store = _SharedStore()
    codes = iter(["SAME0000", "SAME0000", "OTHER000"])
    table = cli_pairing.PairingTable(cli_pairing.StorePersistence(store),
                                     new_code=lambda: next(codes))
    assert table.start() == "SAME0000"
    assert table.start() == "OTHER000"


def test_make_router_refuses_a_missing_or_wrong_pairing_table():
    with pytest.raises(TypeError):
        routers_auth.make_router(
            require_auth=lambda: {"sub": "x"},
            make_cli_token=lambda s, e: ("t", 0),
            get_local_dev_enabled=lambda: False,
            get_auth_provider=lambda: "firebase",
            pairing_table={},
        )
    with pytest.raises(TypeError):
        routers_auth.make_router(
            require_auth=lambda: {"sub": "x"},
            make_cli_token=lambda s, e: ("t", 0),
            get_local_dev_enabled=lambda: False,
            get_auth_provider=lambda: "firebase",
        )


def test_store_persistence_requires_master_primitives():
    with pytest.raises(TypeError):
        cli_pairing.StorePersistence(object())


def test_real_app_routes_go_through_the_shared_store(monkeypatch):
    import app as app_module
    import store_router

    store = _SharedStore()
    monkeypatch.setattr(store_router, "master_get", store.master_get, raising=False)
    monkeypatch.setattr(store_router, "master_put", store.master_put, raising=False)
    monkeypatch.setattr(app_module, "_auth_enabled", False)
    client = TestClient(app_module.app)

    code = client.post("/api/auth/cli-start").json()["code"]
    assert (cli_pairing.ENTITY, code) in store.rows, store.rows
    assert client.get("/api/auth/cli-poll", params={"code": code}).json() == {"status": "pending"}


def test_cli_pairing_is_registered_on_every_backend():
    import dynamodb_client as dc
    import mysql_client as mc

    assert cli_pairing.ENTITY in mc.ENTITIES
    assert mc.TABLES[cli_pairing.ENTITY].endswith("_cli_pairing")
    assert cli_pairing.ENTITY not in mc._SUBCOLLECTION_SK_NAMES

    assert cli_pairing.ENTITY in dc.TABLES
    assert dc.TABLE_KEY_SCHEMA[cli_pairing.ENTITY] == ("code", None)
    assert dc._MASTER_KEY_ATTR[cli_pairing.ENTITY] == "code"
    assert cli_pairing.ENTITY not in dc._SUBCOLLECTION_SK_NAMES


def _exchange_client(user, minted):
    def _mint(sub, email, *, auth_time=None):
        minted.append((sub, email, auth_time))
        return ("bcli.renewed", 4102444800)

    app = FastAPI()
    app.include_router(routers_auth.make_router(
        require_auth=lambda: user,
        make_cli_token=_mint,
        get_local_dev_enabled=lambda: False,
        get_auth_provider=lambda: "firebase",
        pairing_table=cli_pairing.PairingTable(cli_pairing.StorePersistence(_SharedStore())),
    ))
    return TestClient(app)


def test_renewal_carries_the_original_sign_in_time_forward():
    import time as _t
    signed_in = int(_t.time()) - 10 * 86400
    minted: list = []
    c = _exchange_client({"sub": "u1", "email": "u1@example.com", "auth_time": signed_in}, minted)
    r = c.post("/api/auth/exchange-cli-token")
    assert r.status_code == 200, r.text
    assert minted == [("u1", "u1@example.com", signed_in)]


def test_renewal_is_refused_once_the_sign_in_is_too_old():
    import time as _t
    too_old = int(_t.time()) - routers_auth.CLI_SESSION_MAX_AGE - 60
    minted: list = []
    c = _exchange_client({"sub": "u1", "email": "u1@example.com", "auth_time": too_old}, minted)
    r = c.post("/api/auth/exchange-cli-token")
    assert r.status_code == 401, r.text
    assert "beacon auth login" in r.json()["detail"]
    assert minted == []


def test_legacy_cli_token_without_auth_time_uses_its_issue_time():
    import time as _t
    exp = int(_t.time()) + 5 * 86400
    minted: list = []
    c = _exchange_client({"sub": "u1", "email": "u1@example.com", "exp": exp}, minted)
    assert c.post("/api/auth/exchange-cli-token").status_code == 200
    assert minted[0][2] == exp - 30 * 86400


def test_minted_cli_token_records_sign_in_time():
    import app as app_module

    tok, _exp = app_module._make_cli_token("u1", "u1@example.com", auth_time=1_700_000_000)
    assert app_module._verify_cli_token(tok)["auth_time"] == 1_700_000_000
    fresh, _ = app_module._make_cli_token("u1", "u1@example.com")
    import time as _t
    assert abs(app_module._verify_cli_token(fresh)["auth_time"] - int(_t.time())) < 5
