from __future__ import annotations

import ast
import json
import logging
import os
import sys
import unittest

import pytest

_LIB = os.path.join(os.path.dirname(__file__), "..", "lib")
sys.path.insert(0, _LIB)

import _ast_structural as astx
import api_client
import cloud_write_guard
import commands_shared


class TestRecordDecisionGuarded(unittest.TestCase):
    def setUp(self):
        self._saved = os.environ.get("BEACON_TEST_MODE")
        os.environ["BEACON_TEST_MODE"] = "1"
        self._hatch = os.environ.pop("BEACON_ALLOW_PROD_TEST_WRITE", None)

    def tearDown(self):
        if self._saved is None:
            os.environ.pop("BEACON_TEST_MODE", None)
        else:
            os.environ["BEACON_TEST_MODE"] = self._saved
        if self._hatch is not None:
            os.environ["BEACON_ALLOW_PROD_TEST_WRITE"] = self._hatch
        else:
            os.environ.pop("BEACON_ALLOW_PROD_TEST_WRITE", None)

    def _prod_client(self):
        return api_client.ApiClient("https://beacon-ai.dev", token="x")

    def test_record_decision_blocks_prod_in_test_context(self):
        with self.assertRaises(cloud_write_guard.ProdWriteBlocked):
            self._prod_client().record_decision(
                "beacon-b95643", {"kind": "task-done", "decision": "done"})

    def test_refusal_message_says_the_stream_cannot_be_undone(self):
        with self.assertRaises(cloud_write_guard.ProdWriteBlocked) as ex:
            self._prod_client().record_decision("p", {"kind": "x", "decision": "y"})
        msg = str(ex.exception)
        self.assertIn("append-only", msg)
        self.assertIn("fake_cloud_config", msg)
        self.assertIn("BEACON_ALLOW_PROD_TEST_WRITE", msg)

    def test_local_target_is_not_refused(self):
        client = api_client.ApiClient("http://localhost:8000", token="x")
        try:
            client.record_decision("p", {"kind": "x", "decision": "y"})
        except cloud_write_guard.ProdWriteBlocked as exc:
            self.fail("local target でガードが拒否しました: " + str(exc))
        except Exception:
            pass

    def test_escape_hatch_allows_prod(self):
        os.environ["BEACON_ALLOW_PROD_TEST_WRITE"] = "1"
        try:
            self._prod_client().record_decision("p", {"kind": "x", "decision": "y"})
        except cloud_write_guard.ProdWriteBlocked as exc:
            self.fail("抜け道が効いていません: " + str(exc))
        except Exception:
            pass

    def test_noop_outside_test_context(self):
        os.environ.pop("BEACON_TEST_MODE", None)
        saved_pytest = os.environ.pop("PYTEST_CURRENT_TEST", None)
        try:
            self.assertFalse(
                cloud_write_guard.prod_test_write_blocked("https://beacon-ai.dev"))
            try:
                self._prod_client().record_decision("p", {"kind": "x", "decision": "y"})
            except cloud_write_guard.ProdWriteBlocked as exc:
                self.fail("テスト文脈外で拒否されました: " + str(exc))
            except Exception:
                pass
        finally:
            if saved_pytest is not None:
                os.environ["PYTEST_CURRENT_TEST"] = saved_pytest


def test_seam_reports_a_guard_refusal_as_the_guard_working(caplog):
    with caplog.at_level(logging.WARNING):
        with commands_shared.best_effort_decision_write("task-done for task=e-1"):
            raise cloud_write_guard.ProdWriteBlocked("refusing to append ...")
    msgs = " ".join(r.getMessage() for r in caplog.records)
    assert "refused by the prod-test-write guard" in msgs, msgs
    assert "the guard working, not a failure" in msgs, msgs
    assert "decision write failed" not in msgs, msgs


def test_seam_still_reports_a_real_failure_as_a_failure(caplog):
    with caplog.at_level(logging.WARNING):
        with commands_shared.best_effort_decision_write("task-done for task=e-1"):
            raise RuntimeError("502 endpoint down")
    msgs = " ".join(r.getMessage() for r in caplog.records)
    assert "decision write failed" in msgs, msgs
    assert "prod-test-write guard" not in msgs, msgs


def test_seam_does_not_break_the_caller_on_a_guard_refusal():
    reached = []
    with commands_shared.best_effort_decision_write("x"):
        raise cloud_write_guard.ProdWriteBlocked("nope")
    reached.append(True)
    assert reached == [True]


_WRITE_VERBS = frozenset({"post", "put", "delete", "patch"})
_RAW_HTTP_MARKERS = frozenset({"Request", "urlopen"})
_RAW_TRANSPORT = frozenset({"_request"})

_WRITE_GUARD_NAMES = frozenset({"_guard_write", "guard_prod_write"})

_LEDGER_TRIAGE_VALUES = frozenset({"pending", "exempt"})


def _load_debt_ledger():
    rows = json.load(open(_DEBT_FILE, encoding="utf-8"))
    return {r["method"]: r for r in rows}


_DEBT_FILE = os.path.join(os.path.dirname(__file__), "_unguarded_api_doors.json")
_DEBT_LEDGER = _load_debt_ledger()
_RECORDED_UNGUARDED_DOORS = frozenset(_DEBT_LEDGER)


def api_client_write_doors():
    tree = ast.parse(open(os.path.join(_LIB, "api_client.py"), encoding="utf-8").read())
    cls = next(n for n in ast.walk(tree)
               if isinstance(n, ast.ClassDef) and n.name == "ApiClient")
    methods = {name: astx.called_names(fn)
               for name, fn in astx.functions_of(cls).items()}
    helpers = {n for n, c in methods.items()
               if n.startswith("_guard") and any(x.startswith("guard_prod") for x in c)}

    def guarded(c):
        return any(x.startswith("guard_prod") for x in c) or bool(c & helpers)

    transport_guarded = {n for n in _RAW_TRANSPORT
                         if methods.get(n, set()) & _WRITE_GUARD_NAMES}
    routes_to_transport = {n for n, c in methods.items()
                           if c & _RAW_TRANSPORT} | set(_RAW_TRANSPORT)

    def covered(name, c):
        if guarded(c):
            return True
        if c & _RAW_HTTP_MARKERS:
            return False
        return bool(transport_guarded) and bool(c & routes_to_transport)

    doors = {n: covered(n, c) for n, c in methods.items()
             if ((c & _WRITE_VERBS) or (c & _RAW_HTTP_MARKERS))
             and n not in _RAW_TRANSPORT and not n.startswith("_guard")}
    return doors, sorted(helpers)


def raw_http_methods():
    tree = ast.parse(open(os.path.join(_LIB, "api_client.py"), encoding="utf-8").read())
    cls = next(n for n in ast.walk(tree)
               if isinstance(n, ast.ClassDef) and n.name == "ApiClient")
    return {name for name, fn in astx.functions_of(cls).items()
            if astx.called_names(fn) & _RAW_HTTP_MARKERS}


def test_record_decision_is_wired_to_the_guard():
    doors, helpers = api_client_write_doors()
    assert doors.get("record_decision") is True, (
        "record_decision が prod-test-write ガードを通っていません (ms-166 e-6637)")
    assert "_guard_decision_write" in helpers, (
        "判定を 1 箇所に置く helper が在りません — 呼び出し地点に 2 行の前置きを"
        "コピーすると次の author に暗黙の同期義務を課します (_guard_bus_write と同じ分界)")


def test_no_new_unguarded_write_door():
    doors, _ = api_client_write_doors()
    unguarded = {n for n, ok in doors.items() if not ok}
    new = sorted(unguarded - _RECORDED_UNGUARDED_DOORS)
    assert not new, (
        "ガードを通らない新しい書き込み扉が増えました (ms-166 e-6637 のラチェット): "
        + repr(new) + "。テストから本番に書ける扉なので、_guard_* helper を通すか、"
        "本当に不要なら tests/_unguarded_api_doors.json に理由を添えて足してください。")


def test_fixed_doors_are_dropped_from_the_debt_list():
    doors, _ = api_client_write_doors()
    stale = sorted(n for n, ok in doors.items()
                   if ok and n in _RECORDED_UNGUARDED_DOORS)
    assert not stale, (
        "ガード済みになった扉が負債一覧に残っています (免除が腐り、同じ場所の次の退行を"
        "黙って通します): " + repr(stale) + " — tests/_unguarded_api_doors.json から"
        "削除してください。")


def test_debt_list_names_only_real_methods():
    doors, _ = api_client_write_doors()
    ghosts = sorted(_RECORDED_UNGUARDED_DOORS - set(doors))
    assert not ghosts, (
        "負債一覧に実在しない扉が載っています (改名で腐りました): " + repr(ghosts))


def test_the_ratchet_actually_fails_on_a_new_door():
    doors = {"brand_new_write": False, "record_decision": True}
    new = sorted({n for n, ok in doors.items() if not ok} - _RECORDED_UNGUARDED_DOORS)
    assert new == ["brand_new_write"], new


def test_every_raw_http_method_is_a_door_or_the_declared_transport():
    doors, _ = api_client_write_doors()
    unaccounted = sorted(raw_http_methods() - set(doors) - _RAW_TRANSPORT)
    assert not unaccounted, (
        "生 HTTP で書き込むメソッドが扉として数えられていません (覆域の外に居るので"
        "ラチェットが見ません): " + repr(unaccounted) + "。扉なら検出器の述語に入れ、"
        "共有の輸送路なら _RAW_TRANSPORT に理由付きで宣言してください。")


def test_the_raw_http_door_found_by_the_review_is_accounted_for():
    doors, _ = api_client_write_doors()
    assert "upload_document_image" in doors, (
        "upload_document_image が扉として見えていません (AX-1 の退行)")
    accounted = (doors["upload_document_image"]
                 or "upload_document_image" in _RECORDED_UNGUARDED_DOORS)
    assert accounted, (
        "upload_document_image が守られてもおらず台帳にも載っていません — "
        "未ガードの本番書き込み扉を台帳からも落とすと、誰も見ない状態に戻ります")


def test_the_transport_is_not_counted_as_a_door():
    doors, _ = api_client_write_doors()
    for name in _RAW_TRANSPORT:
        assert name not in doors, name


def test_the_raw_http_guard_actually_fails_on_an_unaccounted_door(tmp_path):
    src = (
        "import urllib.request\n"
        "\n"
        "class ApiClient:\n"
        "    def upload_something(self, pid, body):\n"
        "        req = urllib.request.Request(self._base_url, data=body, method='POST')\n"
        "        with urllib.request.urlopen(req) as r:\n"
        "            return r.read()\n"
    )
    p = tmp_path / "fake_client.py"
    p.write_text(src, encoding="utf-8")
    cls = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ClassDef))
    names = {n: astx.called_names(fn) for n, fn in astx.functions_of(cls).items()}
    raw = {n for n, c in names.items() if c & _RAW_HTTP_MARKERS}
    verbs = {n for n, c in names.items() if c & _WRITE_VERBS}
    assert raw == {"upload_something"}, raw
    assert verbs == set(), (
        "この合成例は verb を呼ばない形でなければ回帰ピンにならない: " + repr(verbs))


def test_debt_ledger_entries_carry_a_triage_state():
    for name, row in sorted(_DEBT_LEDGER.items()):
        assert row.get("triage") in _LEDGER_TRIAGE_VALUES, (
            name + " の triage が " + repr(sorted(_LEDGER_TRIAGE_VALUES))
            + " のいずれでもありません: " + repr(row))


def test_exempt_entries_state_why():
    missing = sorted(n for n, r in _DEBT_LEDGER.items()
                     if r.get("triage") == "exempt" and not (r.get("reason") or "").strip())
    assert not missing, (
        "ガード不要と宣言した扉に理由がありません: " + repr(missing))


def test_pending_entries_name_the_task_that_will_triage_them():
    orphan = sorted(n for n, r in _DEBT_LEDGER.items()
                    if r.get("triage") == "pending" and not (r.get("owner_task") or "").strip())
    assert not orphan, (
        "未仕分けの扉に担当 task がありません: " + repr(orphan))


def _methods_calling_a_write_verb_directly() -> set:
    import re as _re
    src = open(os.path.join(_LIB, "api_client.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    lines = src.splitlines()
    cls = next(n for n in ast.walk(tree)
               if isinstance(n, ast.ClassDef) and n.name == "ApiClient")
    out = set()
    for n in ast.walk(cls):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            seg = "\n".join(lines[n.lineno - 1:n.end_lineno])
            if _re.search(r"self\.(post|put|patch|delete)\(", seg):
                out.add(n.name)
    return out


def test_the_guard_detection_is_not_vacuous():
    doors, helpers = api_client_write_doors()
    direct = _methods_calling_a_write_verb_directly()
    assert direct, "直接の書き込みメソッドが 0 件 (この尺度自体が壊れている疑い)"
    missed = sorted(direct - set(doors))
    assert not missed, (
        "書き込み verb を直に呼ぶメソッドを検出器が扉として見ていません: "
        + repr(missed))
    assert raw_http_methods(), "生 HTTP の検出が空です (印の綴り違いの疑い)"
    guarded = {n for n, ok in doors.items() if ok}
    assert {"post_bus_event", "create_project", "record_decision"} <= guarded, (
        "既知のガード済み扉を検出できていません: " + repr(sorted(guarded)))
    assert "_guard_bus_write" in helpers and "_guard_decision_write" in helpers


def _cmd_decision_record_excepts():
    tree = ast.parse(open(os.path.join(_LIB, "cmd_decision.py"), encoding="utf-8").read())
    fn = astx.function_named(tree, "cmd_decision_record")
    assert fn is not None, "cmd_decision_record が見つかりません"
    out = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Try):
            for h in node.handlers:
                t = h.type
                if t is None:
                    out.append("bare")
                elif isinstance(t, ast.Name):
                    out.append(t.id)
                else:
                    out.append(getattr(t, "attr", "?"))
    return out


def test_foreground_record_command_classifies_a_guard_refusal():
    src = open(os.path.join(_LIB, "cmd_decision.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    fn = astx.function_named(tree, "cmd_decision_record")
    called = astx.called_names(fn)
    assert "ProdWriteBlocked" in {
        getattr(n, "attr", None) or getattr(n, "id", None)
        for node in ast.walk(fn) if isinstance(node, ast.Attribute)
        for n in [node]
    } | called, (
        "cmd_decision_record が ProdWriteBlocked を見分けていません — ガード拒否が"
        "「Error: failed」として報告され、読み手を存在しない障害の捜索に送り出します")


def test_foreground_record_command_does_not_call_a_guard_refusal_a_failure(capsys):
    import cmd_decision

    class _Refusing:
        def record_decision(self, project_id, decision):
            raise cloud_write_guard.ProdWriteBlocked(
                "refusing to append a decision to the production cloud ...")

    saved_cloud = cmd_decision._is_cloud_mode
    saved_client = cmd_decision._get_api_client
    env_keys = ("BEACON_DECISION_WHAT", "BEACON_DECISION_RATIONALE",
                "BEACON_DECISION_KIND", "BEACON_DECISION_EVIDENCE", "BEACON_JSON")
    saved_env = {k: os.environ.get(k) for k in env_keys}
    try:
        cmd_decision._is_cloud_mode = lambda: True
        cmd_decision._get_api_client = lambda: (_Refusing(), {"project_id": "p1"})
        os.environ["BEACON_DECISION_WHAT"] = "何かを決めた"
        os.environ["BEACON_DECISION_RATIONALE"] = "理由"
        os.environ["BEACON_DECISION_EVIDENCE"] = "commit:abc1234"
        os.environ.pop("BEACON_JSON", None)
        with pytest.raises(SystemExit) as ex:
            cmd_decision.cmd_decision_record()
        assert ex.value.code == 1, "記録できなかったので非ゼロで落ちるのが正しい"
        err = capsys.readouterr().err
        assert "Refused:" in err, err
        assert "ガード" in err, err
        assert "Error: failed to record decision" not in err, (
            "ガード拒否を『失敗』と呼んでいます (AX-2 の退行): " + err)
    finally:
        cmd_decision._is_cloud_mode = saved_cloud
        cmd_decision._get_api_client = saved_client
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_the_specific_branch_precedes_the_broad_one():
    order = _cmd_decision_record_excepts()
    assert "Exception" in order, order
    src = open(os.path.join(_LIB, "cmd_decision.py"), encoding="utf-8").read()
    i_check = src.index("ProdWriteBlocked")
    i_generic = src.index('"Error: failed to record decision')
    assert i_check < i_generic, (
        "汎用の失敗メッセージがガード判定より先に出ています (特定の分岐が死にます)")


def _prod_client():
    import api_client
    return api_client.ApiClient("https://beacon-ai.dev")


def test_a_door_with_no_guard_of_its_own_is_still_refused_by_the_corridor():
    import cloud_write_guard
    import pytest as _pytest
    with _pytest.raises(cloud_write_guard.ProdWriteBlocked) as ei:
        _prod_client().add_note("p-test", "テストからの書き込み")
    assert "beacon-ai.dev" in str(ei.value)


def test_the_raw_multipart_door_is_refused_too():
    import cloud_write_guard
    import pytest as _pytest
    with _pytest.raises(cloud_write_guard.ProdWriteBlocked):
        _prod_client().upload_document_image("p-test", "/nonexistent/a.png")


def test_reading_prod_is_refused_with_the_read_wording_not_the_write_one():
    import cloud_write_guard
    import pytest as _pytest
    with _pytest.raises(cloud_write_guard.ProdWriteBlocked) as ei:
        _prod_client().get_project("p-test")
    assert "read" in str(ei.value).lower() or "読" in str(ei.value)


def test_the_specific_guards_still_own_their_wording():
    import cloud_write_guard
    import pytest as _pytest
    with _pytest.raises(cloud_write_guard.ProdWriteBlocked) as ei:
        _prod_client().record_decision("p-test", {"what": "x"})
    assert "append-only" in str(ei.value), (
        "判断記録の固有の診断 (追記専用) が汎用の文言に置き換わっています: "
        + str(ei.value))
