from __future__ import annotations

import json
import os
import re
import sys

import pytest

THIS = os.path.dirname(__file__)
sys.path.insert(0, os.path.normpath(os.path.join(THIS, "..", "server")))
sys.path.insert(0, os.path.normpath(os.path.join(THIS, "..", "lib")))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")
os.environ.setdefault("BEACON_SCHEDULER_INTERNAL_KEY", "test-scheduler-key")

import app as app_module
import deadline as deadline_mod
import mysql_client as mc

PID = "p-split-e7066"
CLAIMER = "sv-claimer-split"
PAST = "2000-01-01"


def _rows() -> dict:
    meta = {"project_id": PID, "name": "split", "schema_version": 3,
            "operations": []}
    ms = {"id": "ms-1", "title": "期日を過ぎたターゲット", "status": "in_progress",
          "target_date": PAST, "occupation": {"session_id": CLAIMER}}
    plain = {"id": "e-1", "type": "task", "status": "todo",
             "description": "締切なし", "bulk": "x" * 64}
    dated = {"id": "e-2", "type": "task", "status": "todo",
             "description": "締切あり", "deadline": PAST}
    return {
        ("beacon_projects", PID, ""): json.dumps(meta),
        ("beacon_milestones", PID, "ms-1"): json.dumps(ms),
        ("beacon_entries", PID, "ms-1#e-1"): json.dumps(plain),
        ("beacon_entries", PID, "ms-1#e-2"): json.dumps(dated),
    }


class _FakeCursor:
    def __init__(self, store, reads):
        self.store = store
        self.reads = reads
        self._result = []

    def execute(self, sql, params=()):
        s = " ".join(sql.split())
        if s.startswith("SHOW TABLES LIKE"):
            like = params[0] if params else ""
            self._result = ([{"t": like}]
                            if any(k[0] == like for k in self.store) else [])
            return len(self._result)
        table = re.search(r"`([^`]+)`", s).group(1)
        if s.startswith("SELECT data FROM"):
            pk = params[0]
            sk = params[1] if "sk=%s" in s else ""
            v = self.store.get((table, pk, sk))
            if v is not None:
                self.reads.append((table, sk))
            self._result = [{"data": v}] if v is not None else []
        elif s.startswith("SELECT sk, data FROM"):
            pk = params[0]
            paths = [p for p in params[1:]] if "JSON_CONTAINS_PATH" in s else None
            out = []
            for (t, p, sk), v in self.store.items():
                if t != table or p != pk:
                    continue
                if paths is not None:
                    doc = json.loads(v)
                    if not any(p_.startswith("$.") and p_[2:] in doc
                               for p_ in paths):
                        continue
                self.reads.append((table, sk))
                out.append({"sk": sk, "data": v})
            self._result = out
        elif s.startswith("SELECT sk FROM"):
            pk = params[0]
            self._result = [{"sk": k[2]} for k in self.store
                            if k[0] == table and k[1] == pk]
        elif s.startswith("INSERT INTO"):
            pk, sk, data = params
            self.store[(table, pk, sk)] = data
            self._result = []
        elif s.startswith("DELETE FROM"):
            self._result = []
        else:
            raise AssertionError(f"unexpected SQL: {s}")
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
    def __init__(self, store, reads):
        self.store, self.reads = store, reads

    def cursor(self):
        return _FakeCursor(self.store, self.reads)

    def autocommit(self, _v):
        pass

    def commit(self):
        pass

    def rollback(self):
        pass


@pytest.fixture
def split_store(monkeypatch):
    store, reads = _rows(), []
    monkeypatch.setattr(mc, "TABLE_PREFIX", "beacon", raising=False)
    monkeypatch.setattr(mc, "TABLES",
                        {e: f"beacon_{e}" for e in mc.ENTITIES}, raising=False)
    monkeypatch.setattr(mc, "_conn", lambda: _FakeConn(store, reads))
    return {"store": store, "reads": reads}


def _fire(monkeypatch, split_store, *, blind=False):
    sent, report = [], []
    db = app_module.db
    monkeypatch.setattr(db, "append_bus_event",
                        lambda pid, data: sent.append(data) or "ev", raising=False)
    if blind:
        monkeypatch.setattr(db, "get_project_deadline_scope",
                            lambda pid, *a, **k: mc._get("projects", pid),
                            raising=False)
        monkeypatch.setattr(db, "save_deadline_reminder_marks",
                            lambda *a, **k: 0, raising=False)
    else:
        monkeypatch.setattr(db, "get_project_deadline_scope",
                            mc.get_project_deadline_scope, raising=False)
        monkeypatch.setattr(db, "save_deadline_reminder_marks",
                            mc.save_deadline_reminder_marks, raising=False)
    app_module._fire_due_deadlines(PID, "2026-10-29T00:00:00.000000Z", report)
    return sent, report


def test_deadline_reminder_fires_on_a_row_split_project(monkeypatch, split_store):
    sent, report = _fire(monkeypatch, split_store)
    labels = sorted((d["payload"] or {}).get("label", "") for d in sent)
    assert labels == ["期日を過ぎたターゲット", "締切あり"], (
        f"分割された行の締切が発火していない (sent={sent}, report={report})")
    assert all((d["payload"] or {}).get("recipient_session_id") == CLAIMER
               for d in sent), "通知先 (Target の claim 者) が解決できていない"


def test_reminder_is_not_repeated_on_the_next_tick(monkeypatch, split_store):
    first, _ = _fire(monkeypatch, split_store)
    second, _ = _fire(monkeypatch, split_store)
    assert len(first) == 2 and second == [], (
        f"同じ締切で再送されている (2 回目={second})")
    ms = json.loads(split_store["store"][("beacon_milestones", PID, "ms-1")])
    assert ms[deadline_mod.REMINDED_FOR_KEY] == PAST, \
        "Target 行に dedup 印が刻まれていない"
    entry = json.loads(split_store["store"][("beacon_entries", PID, "ms-1#e-2")])
    assert entry[deadline_mod.REMINDED_FOR_KEY] == PAST, \
        "子行に dedup 印が刻まれていない"


def test_read_skips_child_rows_without_a_deadline(monkeypatch, split_store):
    _fire(monkeypatch, split_store)
    read_entries = {sk for table, sk in split_store["reads"]
                    if table == "beacon_entries"}
    assert "ms-1#e-2" in read_entries, "締切を持つ子行は読まれるべき"
    assert "ms-1#e-1" not in read_entries, (
        f"締切を持たない子行まで読んでいる (read={sorted(read_entries)})。"
        f"丸ごと hydrate に戻っていないか確認すること。")


def test_every_backend_exposes_the_deadline_pair():
    import ast
    import pathlib as _pl
    router = _pl.Path(__file__).resolve().parents[1] / "server" / "store_router.py"
    tree = ast.parse(router.read_text(encoding="utf-8"))
    per_backend = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and \
                node.module.endswith("_client"):
            per_backend.setdefault(node.module, set()).update(
                a.name for a in node.names)
    assert per_backend, "store_router から backend の import を読み取れなかった"
    for name in ("get_project_deadline_scope", "save_deadline_reminder_marks"):
        missing = sorted(b for b, names in per_backend.items() if name not in names)
        assert not missing, (
            f"{name} が {missing} に無い。呼び出し側 (server/app.py) は分岐せずに "
            f"db.{name} を呼ぶので、欠けている backend では AttributeError になる。")


def test_app_calls_the_pair_without_feature_detection():
    import ast
    import pathlib as _pl
    src = (_pl.Path(__file__).resolve().parents[1] / "server" / "app.py").read_text(
        encoding="utf-8")
    tree = ast.parse(src)
    for fname in ("_load_deadline_scope", "_persist_deadline_reminder_marks"):
        fn = next(n for n in ast.walk(tree)
                  if isinstance(n, ast.FunctionDef) and n.name == fname)
        bad = [n for n in ast.walk(fn)
               if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
               and n.func.id == "getattr"]
        assert not bad, (
            f"{fname} が getattr で保存層の口を探している。全 backend が口を持つので "
            f"分岐は不要 — 分岐があると別 backend で読み込み直された時に意図しない "
            f"実装が選ばれる。")


def test_schema_blind_read_is_logged_not_silent(monkeypatch, split_store, caplog):
    with caplog.at_level("ERROR"):
        sent, _ = _fire(monkeypatch, split_store, blind=True)
    assert sent == [], "v1 読み取りでは締切が見えない (この試験の前提)"
    assert any("schema-blind" in r.getMessage() for r in caplog.records), (
        f"分割スキーマを盲目に読んだのに error が出ていない "
        f"(records={[r.getMessage() for r in caplog.records]})")


def test_sql_deadline_paths_are_derived_from_the_deadline_engine():
    assert mc._deadline_json_paths() == tuple(
        f"$.{k}" for k in deadline_mod.DEADLINE_KEYS)


def test_mark_is_not_stamped_when_the_deadline_moved_after_the_read(
        monkeypatch, split_store):
    marks = [{"target_id": "ms-1", "item_id": "ms-1", "deadline": PAST}]
    moved = json.loads(split_store["store"][("beacon_milestones", PID, "ms-1")])
    moved["target_date"] = "2001-02-03"
    split_store["store"][("beacon_milestones", PID, "ms-1")] = json.dumps(moved)

    stamped = mc.save_deadline_reminder_marks(PID, marks, "2026-10-29T00:00:00Z")

    row = json.loads(split_store["store"][("beacon_milestones", PID, "ms-1")])
    assert stamped == 0, "期日が動いた項目に刻んでしまっている"
    assert deadline_mod.REMINDED_FOR_KEY not in row, (
        f"新しい期日 2001-02-03 を『知らせ済み』にしてしまった (row={row})。"
        f"この印が残ると、その期日が過ぎても二度と知らせない。")


def test_stamp_marks_matches_on_the_deadline_value_not_just_the_key():
    item = {"id": "e-9", "deadline": "2030-01-01"}
    marks = [{"target_id": "ms-1", "item_id": "e-9", "deadline": "2020-01-01"}]
    n = deadline_mod.stamp_marks([(("ms-1", "e-9"), item)], marks, "now")
    assert n == 0 and deadline_mod.REMINDED_FOR_KEY not in item
    marks[0]["deadline"] = "2030-01-01"
    n = deadline_mod.stamp_marks([(("ms-1", "e-9"), item)], marks, "now")
    assert n == 1 and item[deadline_mod.REMINDED_FOR_KEY] == "2030-01-01"


def _whole_doc_project() -> dict:
    return {
        "project_id": PID, "name": "whole",
        "milestones": [{
            "id": "ms-1", "title": "期日を過ぎたターゲット", "status": "in_progress",
            "target_date": PAST, "occupation": {"session_id": CLAIMER},
            "entries": [{"id": "e-2", "type": "task", "status": "todo",
                         "description": "締切あり", "deadline": PAST}],
        }],
    }


def _load_backend_module(name: str):
    import importlib.util
    import pathlib as _pl
    path = _pl.Path(__file__).resolve().parents[1] / "server" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_isolated_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("backend", ["mysql", "firestore", "dynamodb"])
def test_whole_doc_backends_stamp_marks_without_crashing(backend, monkeypatch,
                                                         split_store):
    doc = _whole_doc_project()
    marks = [{"target_id": "ms-1", "item_id": "ms-1", "deadline": PAST},
             {"target_id": "ms-1", "item_id": "e-2", "deadline": PAST}]

    if backend == "mysql":
        split_store["store"][("beacon_projects", PID, "")] = json.dumps(doc)
        saved = {}
        monkeypatch.setattr(mc, "_put",
                            lambda e, pk, data, sk="": saved.update({e: data}))
        n = mc.save_deadline_reminder_marks(PID, marks, "2026-10-29T00:00:00Z")
        assert "projects" in saved, "印を刻んだのに保存していない"
        written = saved["projects"]
    else:
        mod = _load_backend_module(f"{backend}_client")
        saved = {}
        monkeypatch.setattr(mod, "get_project", lambda pid: doc, raising=False)
        monkeypatch.setattr(mod, "save_project",
                            lambda pid, d: saved.update({"doc": d}), raising=False)
        n = mod.save_deadline_reminder_marks(PID, marks, "2026-10-29T00:00:00Z")
        assert saved, "印を刻んだのに保存していない"
        written = saved["doc"]

    assert n == 2, f"{backend}: 2 件刻めるはずが {n} 件"
    ms = written["milestones"][0]
    assert ms[deadline_mod.REMINDED_FOR_KEY] == PAST
    assert ms["entries"][0][deadline_mod.REMINDED_FOR_KEY] == PAST


@pytest.mark.parametrize("backend", ["mysql", "firestore", "dynamodb"])
def test_whole_doc_backends_expose_the_read_side_too(backend, monkeypatch,
                                                     split_store):
    if backend == "mysql":
        assert mc.get_project_deadline_scope(PID) is not None
    else:
        mod = _load_backend_module(f"{backend}_client")
        monkeypatch.setattr(mod, "get_project",
                            lambda pid: _whole_doc_project(), raising=False)
        assert mod.get_project_deadline_scope(PID)["milestones"]


def test_mark_key_is_defined_once_and_used_by_both_sides():
    import ast
    import pathlib as _pl
    import deadline_marks
    assert deadline_marks.mark_key("ms-1", {"id": "e-2"}) == ("ms-1", "e-2")
    assert deadline_marks.mark_key("ms-1", {}) == ("ms-1", "")

    src = (_pl.Path(__file__).resolve().parents[1]
           / "server" / "mysql_client.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.walk(ast.parse(src))
              if isinstance(n, ast.FunctionDef)
              and n.name == "save_deadline_reminder_marks")
    tuples = [n for n in ast.walk(fn)
              if isinstance(n, ast.Tuple) and len(n.elts) == 2
              and any(isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute)
                      and e.func.attr == "get" for e in n.elts)]
    assert not tuples, (
        "鍵を手で組み立てている箇所がある。deadline_marks.mark_key を使うこと "
        "(付ける側と刻む側でずれると印が 1 つも刻まれず、毎分再送になる)。")


def test_blind_read_is_reported_to_the_tick_report_not_only_the_log(
        monkeypatch, split_store):
    import tick_health
    _sent, report = _fire(monkeypatch, split_store, blind=True)
    assert any(e.get("error") for e in report), (
        f"盲目読みが tick の応答に出ていない (report={report})")
    for e in report:
        e.setdefault("source", "deadline")
    summary = tick_health.summarize_scheduled_fires(report, ("deadline",))
    assert summary["deadline"]["error"] >= 1, summary
    assert tick_health.failing_scheduled_sources(summary, ("deadline",)) \
        == ["deadline"], "見張りが異常として拾えていない"


def test_unstamped_marks_are_reported_as_error_so_the_watchdog_sees_them(
        monkeypatch, split_store):
    import tick_health
    db = app_module.db
    monkeypatch.setattr(db, "append_bus_event",
                        lambda pid, data: "ev", raising=False)
    monkeypatch.setattr(db, "get_project_deadline_scope",
                        mc.get_project_deadline_scope, raising=False)
    monkeypatch.setattr(db, "save_deadline_reminder_marks",
                        lambda *a, **k: 0, raising=False)
    report = []
    app_module._fire_due_deadlines(PID, "2026-10-29T00:00:00.000000Z", report)
    for e in report:
        e.setdefault("source", "deadline")
    summary = tick_health.summarize_scheduled_fires(report, ("deadline",))
    assert summary["deadline"]["error"] >= 1, (
        f"刻み漏れが見張りの集計に出ていない (report={report}, summary={summary})")
