import ast
import copy
import io
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import store_api as store_api_mod
from store_api import (MIRROR_ORIGIN_READ, MIRROR_ORIGIN_SAVE,
                       MIRROR_REASON_CREATED, MIRROR_REASON_FAILED,
                       MIRROR_REASON_REFRESHED, StoreApi)

LIB = os.path.join(os.path.dirname(__file__), "..", "lib")
STORE_API_PATH = os.path.join(LIB, "store_api.py")


class FakeClient:
    def __init__(self, doc):
        self._doc = copy.deepcopy(doc)
        self.get_calls = 0

    def get_project(self, project_id):
        self.get_calls += 1
        return copy.deepcopy(self._doc)

    def put_project(self, project_id, data):
        self._doc = copy.deepcopy(data)
        return {"status": "ok"}

    def remote_write(self, doc):
        self._doc = copy.deepcopy(doc)


def _make_store(doc, cache_path):
    s = StoreApi("http://test", "pid", "", mirror_path=str(cache_path))
    s._client = FakeClient(doc)
    StoreApi._load_baseline.pop("pid", None)
    return s


DOC = {"name": "p", "summary": "v1", "milestones": [{"id": "ms-1", "title": "t"}]}


def _stat(path):
    st = os.stat(str(path))
    return (st.st_mtime_ns, st.st_ino, st.st_size)


def test_the_first_read_still_writes_the_mirror(tmp_path):
    cache = tmp_path / ".beacon" / "project.json"
    s = _make_store(DOC, cache)

    s.load_project()

    assert cache.exists(), "初回読み取りでミラーが作られていない"
    assert json.loads(cache.read_text(encoding="utf-8"))["summary"] == "v1"


def test_creating_the_mirror_and_refreshing_it_are_said_differently(tmp_path, capsys):
    cache = tmp_path / ".beacon" / "project.json"
    s = _make_store(DOC, cache)

    s.load_project()
    created = capsys.readouterr().err
    assert MIRROR_REASON_CREATED in created
    assert MIRROR_REASON_REFRESHED not in created

    s._client.remote_write({"name": "p", "summary": "v2", "milestones": []})
    s.load_project()
    refreshed = capsys.readouterr().err
    assert MIRROR_REASON_REFRESHED in refreshed
    assert MIRROR_REASON_CREATED not in refreshed


def test_a_second_read_of_the_same_document_does_not_touch_the_mirror(tmp_path):
    cache = tmp_path / ".beacon" / "project.json"
    s = _make_store(DOC, cache)
    s.load_project()
    before = _stat(cache)

    for _ in range(3):
        s.load_project()

    assert _stat(cache) == before, (
        "クラウドの内容が同じなのに、読み取りがミラーを書き直している")


def test_a_second_read_does_not_reach_the_write_path_at_all(tmp_path, monkeypatch):
    import local_writer

    cache = tmp_path / ".beacon" / "project.json"
    s = _make_store(DOC, cache)
    s.load_project()

    calls = []
    real = local_writer._atomic_replace_bytes
    monkeypatch.setattr(local_writer, "_atomic_replace_bytes",
                        lambda path, out: calls.append(path) or real(path, out))

    s.load_project()

    assert calls == [], f"同じ内容なのに書き込み経路に入っている: {calls}"
    assert list(cache.parent.glob("*.tmp")) == []


def test_the_write_path_is_reached_when_the_content_differs(tmp_path, monkeypatch):
    import local_writer

    cache = tmp_path / ".beacon" / "project.json"
    s = _make_store(DOC, cache)
    s.load_project()

    calls = []
    real = local_writer._atomic_replace_bytes
    monkeypatch.setattr(local_writer, "_atomic_replace_bytes",
                        lambda path, out: calls.append(path) or real(path, out))

    s._client.remote_write({"name": "p", "summary": "v2", "milestones": []})
    s.load_project()

    assert calls == [str(cache)]


def test_a_read_that_finds_the_mirror_behind_refreshes_it_and_says_why(tmp_path, capsys):
    cache = tmp_path / ".beacon" / "project.json"
    s = _make_store(DOC, cache)
    s.load_project()
    before = _stat(cache)

    s._client.remote_write({"name": "p", "summary": "v2 (別端末が書いた)",
                            "milestones": []})
    s.load_project()

    assert _stat(cache) != before, "クラウドが変わったのにミラーが追従していない"
    assert json.loads(cache.read_text(encoding="utf-8"))["summary"].startswith("v2")
    err = capsys.readouterr()
    assert MIRROR_REASON_REFRESHED in err.err, (
        f"追従したのに理由を述べていない: stderr={err.err!r}")
    assert str(cache) in err.err, "どのファイルを触ったのかが分からない"
    assert err.out == "", "開示が stdout に出ている (--json を機械で読む側を汚す)"


def test_the_read_time_disclosure_is_said_once_per_process(tmp_path, capsys):
    cache = tmp_path / ".beacon" / "project.json"
    s = _make_store(DOC, cache)
    s.load_project()
    capsys.readouterr()

    for i in range(3):
        s._client.remote_write({"name": "p", "summary": f"v{i + 2}",
                                "milestones": []})
        s.load_project()

    err = capsys.readouterr().err
    assert err.count(MIRROR_REASON_REFRESHED) == 1, (
        f"開示が繰り返されている: {err!r}")


def test_a_save_refreshes_the_mirror_without_the_read_time_note(tmp_path, capsys):
    cache = tmp_path / ".beacon" / "project.json"
    s = _make_store(DOC, cache)
    s.load_project()
    capsys.readouterr()

    s.save_project({"name": "p", "summary": "v9", "milestones": []})

    assert json.loads(cache.read_text(encoding="utf-8"))["summary"] == "v9"
    err = capsys.readouterr().err
    assert MIRROR_REASON_REFRESHED not in err
    assert MIRROR_REASON_CREATED not in err


def test_a_save_that_changes_nothing_also_does_not_touch_the_mirror(tmp_path):
    cache = tmp_path / ".beacon" / "project.json"
    s = _make_store(DOC, cache)
    s.load_project()
    before = _stat(cache)

    s.save_project(copy.deepcopy(DOC))

    assert _stat(cache) == before


def test_every_mirror_call_site_states_its_origin():
    tree = ast.parse(io.open(STORE_API_PATH, encoding="utf-8").read())

    calls = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
        if name == "_write_mirror":
            calls.append(node)

    assert len(calls) >= 3, (
        f"ミラー更新の呼び出し口が {len(calls)} 個しか見えない — "
        "この試験が実表面を見ていない (読み 2 + 保存 1 が最低限)")
    for node in calls:
        kw = {k.arg for k in node.keywords}
        assert "origin" in kw, (
            f"lib/store_api.py:{node.lineno} の _write_mirror 呼び出しが "
            "origin= を明示していない")


def test_the_origin_argument_has_no_default():
    tree = ast.parse(io.open(STORE_API_PATH, encoding="utf-8").read())
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "_write_mirror")
    names = [a.arg for a in fn.args.kwonlyargs]
    assert "origin" in names, "origin はキーワード専用引数であること"
    default = fn.args.kw_defaults[names.index("origin")]
    assert default is None, "origin に既定値があると立場を黙って相続できる"


def test_an_unknown_origin_is_refused(tmp_path):
    cache = tmp_path / ".beacon" / "project.json"
    s = _make_store(DOC, cache)
    with pytest.raises(ValueError) as exc:
        s._write_mirror(DOC, origin="readonly")
    assert MIRROR_ORIGIN_READ in str(exc.value)
    assert MIRROR_ORIGIN_SAVE in str(exc.value)


def test_a_read_only_verb_does_not_touch_the_mirror(tmp_path, monkeypatch, capsys):
    cache = tmp_path / ".beacon" / "project.json"
    store = _make_store(DOC, cache)
    store.load_project()
    before = _stat(cache)
    capsys.readouterr()

    import commands_shared
    monkeypatch.setattr(commands_shared, "get_store", lambda *a, **kw: store)

    data = commands_shared.load_project()

    assert data["milestones"][0]["id"] == "ms-1"
    assert _stat(cache) == before, (
        "読み取りしかしていないのに保存ファイルが触られている")
    assert capsys.readouterr().err == ""


def test_the_dry_run_branch_returns_before_any_save():
    import ast as _ast
    path = os.path.join(LIB, "cmd_pr.py")
    tree = _ast.parse(io.open(path, encoding="utf-8").read())
    fn = next(n for n in _ast.walk(tree)
              if isinstance(n, _ast.FunctionDef) and n.name == "cmd_pr_sync")

    def _calls(node):
        return {c.func.id for c in _ast.walk(node)
                if isinstance(c, _ast.Call) and isinstance(c.func, _ast.Name)}

    dry_branches = [n for n in fn.body
                    if isinstance(n, _ast.If)
                    and isinstance(n.test, _ast.Name) and n.test.id == "dry_run"]
    assert len(dry_branches) == 1, (
        f"cmd_pr_sync の下見分岐が {len(dry_branches)} 個 — この試験が実表面を "
        "見ていない (名前が変わった等)")
    branch = dry_branches[0]
    assert "save_project" not in _calls(branch), "下見の分岐が記録を保存している"
    assert any(isinstance(n, _ast.Return) for n in branch.body), (
        "下見の分岐が戻っていない — 先の保存に落ちる")
    assert "save_project" in _calls(fn), (
        "cmd_pr_sync に保存呼び出しが 1 つも無い — この試験が空振りしている")


def test_listing_without_a_target_names_the_candidates(monkeypatch, capsys):
    import cmd_task

    data = {
        "name": "p", "summary": "",
        "milestones": [
            {"id": "ms-1", "title": "A", "status": "in_progress", "entries": []},
            {"id": "ms-2", "title": "B", "status": "in_progress", "entries": []},
        ],
    }
    monkeypatch.setattr(cmd_task, "load_project", lambda: data)
    monkeypatch.setenv("BEACON_MS_ID", "")
    monkeypatch.setenv("BEACON_JSON", "1")

    with pytest.raises(ValueError) as exc:
        cmd_task.cmd_task_list()

    message = str(exc.value)
    assert "ms-1" in message and "ms-2" in message, (
        f"候補を名指ししていない: {message!r}")
    assert capsys.readouterr().out == "", "止まるべき呼び出しが一覧を出している"


def test_the_disclosure_does_not_blame_an_external_writer(tmp_path, capsys):
    cache = tmp_path / ".beacon" / "project.json"
    s = _make_store(DOC, cache)

    class NormalisingClient(FakeClient):
        def put_project(self, project_id, data):
            stored = copy.deepcopy(data)
            stored["owner"] = "auto-stamped-by-server"
            self._doc = stored
            return {"status": "ok"}

    s._client = NormalisingClient(DOC)
    s.load_project()
    capsys.readouterr()

    s.save_project({"name": "p", "summary": "v2", "milestones": []})
    s.load_project()

    err = capsys.readouterr().err
    assert MIRROR_REASON_REFRESHED in err, (
        f"追従したのに何も述べていない: {err!r}")
    for blame in ("クラウドより古", "別のセッション", "他の端末"):
        assert blame not in err, (
            f"測っていない原因を断定している ({blame}): {err!r}")


def test_a_failed_replace_leaves_no_temp_file(tmp_path, capsys):
    cache = tmp_path / ".beacon" / "project.json"
    cache.parent.mkdir(parents=True)
    cache.mkdir()
    s = _make_store(DOC, cache)

    s.load_project()
    s.load_project()

    strays = [p.name for p in cache.parent.iterdir() if p.name != "project.json"]
    assert strays == [], f"置き換えに失敗した一時ファイルが残っている: {strays}"
    assert MIRROR_REASON_FAILED in capsys.readouterr().err, (
        "ミラーを更新できなかったことが黙って消えている")


MIRROR_WRITERS = {("local_writer", "write_mirror_if_changed"),
                  ("local_writer", "atomic_apply"),
                  ("local_writer", "_atomic_replace_bytes")}


def test_the_mirror_has_exactly_one_writer():
    import ast as _ast

    PATH_NAMES = {"project_file", "cache_path", "mirror_path", "_mirror_path",
                  "_project_file", "pj_path", "project_json"}
    WRITE_CALLS = {"replace", "_atomic_replace_bytes", "mkstemp", "open"}

    roots = []
    for d in ("lib", "server"):
        base = os.path.join(os.path.dirname(__file__), "..", d)
        for name in sorted(os.listdir(base)):
            if name.endswith(".py"):
                roots.append((d + "/" + name, os.path.join(base, name)))

    def _mentions_mirror_path(node):
        for sub in _ast.walk(node):
            if isinstance(sub, _ast.Name) and sub.id in PATH_NAMES:
                return True
            if isinstance(sub, _ast.Attribute) and sub.attr in PATH_NAMES:
                return True
        return False

    offenders = []
    seen_any = 0
    for rel, path in roots:
        tree = _ast.parse(io.open(path, encoding="utf-8").read())
        stack = []

        def visit(node, chain):
            for child in _ast.iter_child_nodes(node):
                nxt = chain
                if isinstance(child, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
                    nxt = chain + [child.name]
                if isinstance(child, _ast.Call):
                    fn = child.func
                    nm = fn.attr if isinstance(fn, _ast.Attribute) else getattr(fn, "id", "")
                    if nm in WRITE_CALLS and child.args and _mentions_mirror_path(child.args[0]):
                        writes = (nm != "open" or any(
                            isinstance(a, _ast.Constant) and isinstance(a.value, str)
                            and ("w" in a.value or "a" in a.value)
                            for a in child.args[1:]) or any(
                            k.arg == "mode" and isinstance(k.value, _ast.Constant)
                            and ("w" in str(k.value.value) or "a" in str(k.value.value))
                            for k in child.keywords))
                        if writes:
                            stack.append((rel, nxt[-1] if nxt else "", child.lineno))
                visit(child, nxt)

        visit(tree, [])
        for rel_, fname, lineno in stack:
            seen_any += 1
            if (rel_.split("/")[-1][:-3], fname) in MIRROR_WRITERS:
                continue
            offenders.append(f"{rel_}:{lineno} ({fname})")

    assert seen_any >= 1, (
        "ミラーへの書き込みを 1 件も見ていない — この検査が実表面を捉えていない "
        "(置き場の名前の列挙が古い可能性)")
    assert offenders == [], (
        "ミラーを書く口が台帳の外にある (原子性・内容比較・開示を通らない):\n  "
        + "\n  ".join(offenders))


def test_the_sqlite_sibling_also_skips_an_unchanged_mirror(tmp_path, monkeypatch):
    import local_writer
    from store_sqlite import SqliteStore

    proj = tmp_path / ".beacon" / "project.json"
    proj.parent.mkdir(parents=True)
    doc = {"name": "p", "summary": "v1", "milestones": []}
    proj.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")

    store = SqliteStore(str(proj))
    store.populate_if_empty(doc)
    store.load_project()

    calls = []
    real = local_writer._atomic_replace_bytes
    monkeypatch.setattr(local_writer, "_atomic_replace_bytes",
                        lambda path, out: calls.append(path) or real(path, out))

    store.save_project(copy.deepcopy(doc))
    assert calls == [], f"同じ内容の保存でミラーを書き直している: {calls}"

    doc2 = dict(store.load_project(), summary="v2")
    store.save_project(doc2)
    assert calls == [str(proj)], "内容が変わったのにミラーを書いていない"
