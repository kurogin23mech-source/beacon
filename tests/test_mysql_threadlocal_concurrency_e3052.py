from __future__ import annotations

import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import mysql_client


class _FakeConn:
    def __init__(self, serial: int):
        self.serial = serial
        self.closed = False

    def ping(self, reconnect: bool = True):
        if self.closed:
            raise RuntimeError("connection is dead")

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def _fake_backend(monkeypatch):
    monkeypatch.setattr(mysql_client, "pymysql", object())

    counter = {"n": 0}
    lock = threading.Lock()

    def _fake_connect():
        with lock:
            counter["n"] += 1
            serial = counter["n"]
        return _FakeConn(serial)

    monkeypatch.setattr(mysql_client, "_connect", _fake_connect)

    with mysql_client._CONN_LOCK:
        mysql_client._LIVE_CONNS.clear()
        mysql_client._OPENED_TOTAL = 0
    if hasattr(mysql_client._LOCAL, "conn"):
        del mysql_client._LOCAL.conn
    yield
    with mysql_client._CONN_LOCK:
        mysql_client._LIVE_CONNS.clear()
        mysql_client._OPENED_TOTAL = 0
    if hasattr(mysql_client._LOCAL, "conn"):
        del mysql_client._LOCAL.conn


def test_each_thread_gets_a_distinct_connection():
    n = 16
    conns: dict[int, object] = {}
    conns_lock = threading.Lock()
    barrier = threading.Barrier(n)

    def worker(i: int):
        barrier.wait()
        c = mysql_client._conn()
        with conns_lock:
            conns[i] = c

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(conns) == n
    distinct = {id(c) for c in conns.values()}
    assert len(distinct) == n, (
        f"expected {n} distinct thread-local connections, got {len(distinct)} "
        "— 接続がスレッド間で共有されている (PR #349 の thread-local 化が壊れた疑い)"
    )

    stats = mysql_client.connection_stats()
    assert stats["backend"] == "mysql"
    assert stats["live_connections"] == n
    assert stats["opened_total"] >= n


def test_same_thread_reuses_its_connection():
    c1 = mysql_client._conn()
    c2 = mysql_client._conn()
    assert c1 is c2
    stats = mysql_client.connection_stats()
    assert stats["live_connections"] == 1
    assert stats["opened_total"] == 1


def test_dead_connection_is_reopened_and_counted():
    c1 = mysql_client._conn()
    c1.close()
    c2 = mysql_client._conn()
    assert c2 is not c1
    stats = mysql_client.connection_stats()
    assert stats["live_connections"] == 1
    assert stats["opened_total"] == 2


def test_connection_stats_shape_when_idle():
    stats = mysql_client.connection_stats()
    assert stats == {"backend": "mysql", "live_connections": 0, "opened_total": 0}
