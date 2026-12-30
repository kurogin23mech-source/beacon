from __future__ import annotations

import inspect
import json
import os
import sys

import pytest

_SERVER = os.path.join(os.path.dirname(__file__), "..", "server")
sys.path.insert(0, _SERVER)

import decision_event as de
import decision_derive as dd
from scale_contract import fake_rows, measure_rows_into_python


def _decision_rows(n: int) -> list:
    return fake_rows(
        n, sk_prefix="dec",
        kind=lambda i: "dm-send" if i % 2 else "log-backstop",
        created_at=lambda i: f"2026-09-01T00:00:{i % 60:02d}.{i:06d}Z",
        decision_id=lambda i: f"dec-{i:08d}",
        decision="x",
    )


def test_表が10万行でもlimit件しか読まない(monkeypatch):
    import mysql_client
    _, stat = measure_rows_into_python(
        monkeypatch, mysql_client,
        lambda: mysql_client.list_decision_events("p1", limit=100),
        table_rows=_decision_rows(100_000))
    assert stat["rows_into_python"] <= 100, (
        f"全件読みに戻っている (読んだ行数 {stat['rows_into_python']})")


def test_絞り込み付きでもlimit件しか読まない(monkeypatch):
    import mysql_client
    for kw in ({"kind": "log-backstop"}, {"session": "sv-1"},
               {"target": "ms-9"}, {"since": "2026-09-01T00:00:00Z"},
               {"exclude_kinds": de.NON_DECISION_KINDS}):
        _, stat = measure_rows_into_python(
            monkeypatch, mysql_client,
            lambda kw=kw: mysql_client.list_decision_events("p1", limit=50, **kw),
            table_rows=_decision_rows(100_000))
        assert stat["rows_into_python"] <= 50, (kw, stat["rows_into_python"])


def test_絞り込みと並びと件数制限がSQLに出ている(monkeypatch):
    import mysql_client
    _, stat = measure_rows_into_python(
        monkeypatch, mysql_client,
        lambda: mysql_client.list_decision_events(
            "p1", kind="log-backstop", since="2026-09-01T00:00:00Z",
            session="sv-1", target="ms-9", limit=10),
        table_rows=_decision_rows(100))
    sql = " ".join(stat["queries"])
    assert "WHERE pk=%s" in sql
    for path in ("$.kind", "$.created_at", "$.who.session_id",
                 "$.related.target_id", "$.target_id"):
        assert path in sql, f"{path} が SQL に出ていない (Python 側で絞っている)"
    assert "ORDER BY" in sql and "DESC" in sql, "並びを SQL に寄せていない"
    assert "LIMIT %s" in sql, "件数制限を SQL に寄せていない"


def test_仕様表が窓ヘルパーの絞り込みを漏れなく覆う():
    params = set(inspect.signature(de.window_decision_events).parameters)
    filters = params - {"rows", "limit"}
    spec = {name for name, _paths, _op in de.window_filter_spec()}
    assert filters == spec, (
        f"窓ヘルパーの絞り込み {sorted(filters)} と仕様表 {sorted(spec)} がズレている — "
        f"仕様表に無い項目は SQL で絞られず、LIMIT が効いた結果が足りなくなる")


def test_この仕様表ガードはズレで実際に赤くなる():
    filters = {"kind", "session", "target", "since", "exclude_kinds", "new_filter"}
    spec = {"kind", "session", "target", "since", "exclude_kinds"}
    assert filters != spec, "集合比較が差を検出できていない"


@pytest.mark.parametrize("row,expected", [
    ({"related": {"target_id": "ms-9"}}, "ms-9"),
    ({"target_id": "ms-7"}, "ms-7"),
    ({"related": {"target_id": None}, "target_id": "ms-7"}, "ms-7"),
    ({}, ""),
])
def test_対象の読み出しが既存アクセサと一致する(row, expected):
    paths = next(p for n, p, _ in de.window_filter_spec() if n == "target")
    assert de._row_value(row, paths) == expected
    assert de._row_target_id(row) == expected, (
        "仕様表の読み出しと _row_target_id がズレている — SQL 側の COALESCE 式も"
        "同じ値を返す契約なので、ここがズレると 3 者が食い違う")


@pytest.mark.parametrize("row,expected", [
    ({"who": {"session_id": "sv-1"}}, "sv-1"),
    ({"who": {}}, ""),
    ({}, ""),
])
def test_セッションの読み出しが既存アクセサと一致する(row, expected):
    paths = next(p for n, p, _ in de.window_filter_spec() if n == "session")
    assert de._row_value(row, paths) == expected
    assert de._row_session_id(row) == expected


def test_既定readのSQLを固定する():
    tail, params = de.mysql_window_sql(limit=5,
                                       exclude_kinds=de.NON_DECISION_KINDS)
    assert tail == (
        " AND COALESCE(NULLIF(JSON_UNQUOTE(JSON_EXTRACT(data, '$.kind')), 'null'), '')"
        " NOT IN (%s)"
        " ORDER BY COALESCE(NULLIF(JSON_UNQUOTE(JSON_EXTRACT(data, '$.created_at')),"
        " 'null'), '') DESC, sk DESC LIMIT %s")
    assert params == ["dm-send", 5]


def test_種別明示時は除外集合から自分を引く():
    tail, params = de.mysql_window_sql(kind="dm-send", limit=5,
                                       exclude_kinds=de.NON_DECISION_KINDS)
    assert "NOT IN" not in tail, "種別自身を引いていない — 明示しても引けなくなる"
    assert params == ["dm-send", 5]


def test_欠損とJSON_nullを空文字に落としている():
    tail, _ = de.mysql_window_sql(target="ms-9", limit=1)
    assert "COALESCE(" in tail and "NULLIF(" in tail and ", 'null')" in tail


def test_除外集合の算出が単一関数に集約されている():
    import ast
    src = open(os.path.join(_SERVER, "decision_event.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    for fname in ("window_decision_events", "mysql_window_sql"):
        fn = next(n for n in ast.walk(tree)
                  if isinstance(n, ast.FunctionDef) and n.name == fname)
        called = {s.func.id for s in ast.walk(fn)
                  if isinstance(s, ast.Call) and isinstance(s.func, ast.Name)}
        assert "effective_exclude_kinds" in called, (
            f"{fname} が除外集合の算出を共有関数に通していない")
    assert src.count("- ({kind} if kind else frozenset())") == 1, (
        "除外集合の式が複製されている — 共有関数 1 箇所に畳むこと")


_GOLDEN_KIND = ("COALESCE(NULLIF(JSON_UNQUOTE(JSON_EXTRACT(data, '$.kind')), 'null'), '')")
_GOLDEN_CREATED = ("COALESCE(NULLIF(JSON_UNQUOTE(JSON_EXTRACT(data, '$.created_at')),"
                   " 'null'), '')")
_GOLDEN_SESSION = ("COALESCE(NULLIF(JSON_UNQUOTE(JSON_EXTRACT(data, '$.who.session_id')),"
                   " 'null'), '')")
_GOLDEN_TARGET = ("COALESCE(NULLIF(JSON_UNQUOTE(JSON_EXTRACT(data, '$.related.target_id')),"
                  " 'null'), NULLIF(JSON_UNQUOTE(JSON_EXTRACT(data, '$.target_id')),"
                  " 'null'), '')")


def test_全項目を指定したSQLを手書きで固定する():
    tail, params = de.mysql_window_sql(
        kind="log-backstop", session="sv-1", target="ms-9",
        since="2026-09-01T00:00:00Z", limit=7)
    assert tail == (
        f" AND {_GOLDEN_KIND} = %s"
        f" AND {_GOLDEN_SESSION} = %s"
        f" AND {_GOLDEN_TARGET} = %s"
        f" AND {_GOLDEN_CREATED} > %s"
        f" ORDER BY {_GOLDEN_CREATED} DESC, sk DESC LIMIT %s")
    assert params == ["log-backstop", "sv-1", "ms-9", "2026-09-01T00:00:00Z", 7]


def test_対象のSQLが2つのパスをこの順で見る():
    tail, _ = de.mysql_window_sql(target="ms-9", limit=1)
    assert "$.related.target_id" in tail
    assert tail.index("$.related.target_id") < tail.index("$.target_id"), (
        "fallback の順序が逆 — Python 側の読み出しと食い違う")


def test_明示した対象が台帳の接頭辞で検証される():
    import work_model as wm
    for ok in [f"{p}9" for p in wm.known_target_prefixes()]:
        assert dd.is_known_target_id(ok), ok
    for bad in ("e-123", "garbage", "ms-", "", "   ", "ms-9 と ms-10"):
        assert not dd.is_known_target_id(bad), bad


def test_明示した対象が不正なら記録せず終了する():
    import importlib
    import cmd_decision
    importlib.reload(cmd_decision)
    posted = []

    class _Client:
        def record_decision(self, pid, payload):
            posted.append(payload)
            return {"decision_id": "dec-1"}

    env = {"BEACON_DECISION_WHAT": "決めた",
           "BEACON_DECISION_EVIDENCE": "commit:abc1234",
           "BEACON_DECISION_RELATED_TARGET": "e-123",
           "BEACON_DECISION_RATIONALE": "", "BEACON_DECISION_DECIDED_BY": "",
           "BEACON_DECISION_RELATED_TASK": "", "BEACON_DECISION_KIND": "",
           "BEACON_JSON": ""}
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        cmd_decision._is_cloud_mode = lambda: True
        cmd_decision._get_api_client = lambda: (_Client(), {"project_id": "p"})
        with pytest.raises(SystemExit) as exc:
            cmd_decision.cmd_decision_record()
        assert exc.value.code == 1
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    assert posted == [], "不正な対象のまま記録してしまっている"


def test_両CLIフロントのusageが固定の既定値を宣伝しない():
    root = os.path.join(os.path.dirname(__file__), "..")
    for rel in ("bin/beacon", "beacon_cli/dispatch.py"):
        body = open(os.path.join(root, rel), encoding="utf-8").read()
        assert "[--decided-by autonomous-AI]" not in body, (
            f"{rel} の usage が固定の既定値を宣伝している")
        assert "セッション種別から導出" in body, (
            f"{rel} の usage が導出である事実を示していない")
