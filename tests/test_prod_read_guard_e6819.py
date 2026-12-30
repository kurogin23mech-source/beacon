from __future__ import annotations

import ast
import os
import sys
import unittest

_LIB = os.path.join(os.path.dirname(__file__), "..", "lib")
sys.path.insert(0, _LIB)

import _ast_structural as astx
import api_client
import cloud_write_guard


class TestProdReadRefused(unittest.TestCase):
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

    def _prod(self):
        return api_client.ApiClient("https://beacon-ai.dev", token="x")

    def test_a_read_verb_is_refused(self):
        with self.assertRaises(cloud_write_guard.ProdWriteBlocked):
            self._prod().get_project("beacon-b95643")

    def test_the_message_points_at_fixture_data(self):
        with self.assertRaises(cloud_write_guard.ProdWriteBlocked) as ex:
            self._prod().get_project("p")
        msg = str(ex.exception)
        self.assertIn("not reproducible", msg)
        for mechanism in ("load_project", "fake_cloud_config", "isolated_project"):
            self.assertIn(mechanism, msg)

    def test_local_target_is_not_refused(self):
        client = api_client.ApiClient("http://localhost:8000", token="x")
        try:
            client.get_project("p")
        except cloud_write_guard.ProdWriteBlocked as exc:
            self.fail("local target で読み取りが拒否されました: " + str(exc))
        except Exception:
            pass

    def test_escape_hatch_allows_prod(self):
        os.environ["BEACON_ALLOW_PROD_TEST_WRITE"] = "1"
        try:
            self._prod().get_project("p")
        except cloud_write_guard.ProdWriteBlocked as exc:
            self.fail("抜け道が効いていません: " + str(exc))
        except Exception:
            pass

    def test_noop_outside_test_context(self):
        os.environ.pop("BEACON_TEST_MODE", None)
        saved = os.environ.pop("PYTEST_CURRENT_TEST", None)
        try:
            self.assertFalse(
                cloud_write_guard.prod_test_write_blocked("https://beacon-ai.dev"))
        finally:
            if saved is not None:
                os.environ["PYTEST_CURRENT_TEST"] = saved


def _api_client_class():
    tree = ast.parse(open(os.path.join(_LIB, "api_client.py"), encoding="utf-8").read())
    return next(n for n in ast.walk(tree)
                if isinstance(n, ast.ClassDef) and n.name == "ApiClient")


def test_the_transport_asks_the_read_guard():
    methods = astx.functions_of(_api_client_class())
    called = astx.called_names(methods["_request"])
    assert "_guard_read" in called, (
        "_request が読み取りガードを通っていません — 36 ある読み取り動詞のどれかが"
        f"抜け道になります。呼ばれている: {sorted(called)}")


def test_the_read_guard_helper_delegates_to_the_single_rule():
    methods = astx.functions_of(_api_client_class())
    called = astx.called_names(methods["_guard_read"])
    assert "guard_prod_read" in called, sorted(called)


def test_no_read_bypasses_the_transport():
    cls = _api_client_class()
    raw = {name for name, fn in astx.functions_of(cls).items()
           if astx.called_names(fn) & {"Request", "urlopen"}}
    assert raw == {"_request", "upload_document_image"}, (
        "生 HTTP を使うメソッドが変わりました — 読み取りが廊下を迂回していないか"
        f"確認してください: {sorted(raw)}")


def test_only_the_get_leg_is_guarded_for_reads():
    src = open(os.path.join(_LIB, "api_client.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    fn = astx.function_named(tree, "_request")
    guarded_inside_if = []
    for node in ast.walk(fn):
        if isinstance(node, ast.If):
            if "_guard_read" in astx.called_names(node):
                guarded_inside_if.append(node.lineno)
    assert guarded_inside_if, (
        "読み取りガードが条件なしで呼ばれています — GET 以外も断つと書き込みの"
        "診断文言が置き換わります")
    assert "GET" in src[src.index("def _request"):src.index("def _request") + 1200], (
        "GET の脚で限定していることが読めません")


_ISOLATION_MECHANISMS = ("fake_cloud_config", "isolated_project", "local/sandbox")


def _refusal_messages() -> dict:
    saved = os.environ.get("BEACON_TEST_MODE")
    hatch = os.environ.pop("BEACON_ALLOW_PROD_TEST_WRITE", None)
    os.environ["BEACON_TEST_MODE"] = "1"
    out = {}
    try:
        for name in ("guard_prod_bus_write", "guard_prod_decision_write",
                     "guard_prod_read"):
            fn = getattr(cloud_write_guard, name)
            try:
                fn("https://beacon-ai.dev")
            except cloud_write_guard.ProdWriteBlocked as exc:
                out[name] = str(exc)
    finally:
        if saved is None:
            os.environ.pop("BEACON_TEST_MODE", None)
        else:
            os.environ["BEACON_TEST_MODE"] = saved
        if hatch is not None:
            os.environ["BEACON_ALLOW_PROD_TEST_WRITE"] = hatch
    return out


def test_every_guard_offers_the_same_isolation_mechanisms():
    msgs = _refusal_messages()
    assert len(msgs) == 3, sorted(msgs)
    for name, msg in sorted(msgs.items()):
        for mechanism in _ISOLATION_MECHANISMS:
            assert mechanism in msg, (
                name + " の拒否文言に隔離手段 " + mechanism + " が出てきません — "
                "案内を手書きで分岐させると、次に手段が増減したとき 1 箇所だけ古くなります")


def test_the_shared_guidance_comes_from_one_place():
    tree = ast.parse(open(os.path.join(_LIB, "cloud_write_guard.py"),
                          encoding="utf-8").read())
    for name in ("guard_prod_bus_write", "guard_prod_decision_write",
                 "guard_prod_read"):
        fn = astx.function_named(tree, name)
        assert fn is not None, name
        called = astx.called_names(fn)
        assert "_isolation_options_note" in called, (
            name + " が共有の案内ヘルパを呼んでいません — 手書きに戻っています。"
            "呼ばれている: " + repr(sorted(called)))


def test_the_sharing_guard_fails_when_a_guard_hand_rolls_the_guidance():
    src = (
        "def guard_prod_something(base_url):\n"
        "    raise ProdWriteBlocked(\n"
        '        "use the ``fake_cloud_config`` fixture or ``isolated_project``"\n'
        "    )\n"
    )
    fn = astx.function_named(ast.parse(src), "guard_prod_something")
    assert "_isolation_options_note" not in astx.called_names(fn), (
        "guard が緩い: 文言に fixture 名が出ているだけで通ってしまう")


def _declared_guards() -> set:
    tree = ast.parse(open(os.path.join(_LIB, "cloud_write_guard.py"),
                          encoding="utf-8").read())
    return {n.name for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and n.name.startswith("guard_prod")}


def test_every_guard_is_named_in_the_hatch_scope():
    declared = _declared_guards()
    scoped = set(cloud_write_guard._HATCH_SCOPED_GUARDS)
    missing = sorted(declared - scoped)
    assert not missing, (
        "抜け道の射程表に載っていないガードがあります — その文言は古くなります "
        f"(lib/cloud_write_guard._HATCH_SCOPED_GUARDS に足してください): {missing}")
    ghosts = sorted(scoped - declared)
    assert not ghosts, (
        f"射程表に実在しないガードが載っています (改名で腐りました): {ghosts}")


def test_the_scope_phrase_is_derived_not_hand_written():
    tree = ast.parse(open(os.path.join(_LIB, "cloud_write_guard.py"),
                          encoding="utf-8").read())
    fn = astx.function_named(tree, "_hatch_note")
    assert fn is not None
    assert "_hatch_scope" in astx.called_names(fn), (
        "_hatch_note が射程を導出していません — 手書きの文字列に戻っています")


def test_every_refusal_names_the_full_scope():
    scope = cloud_write_guard._hatch_scope()
    saved = os.environ.get("BEACON_TEST_MODE")
    hatch = os.environ.pop("BEACON_ALLOW_PROD_TEST_WRITE", None)
    os.environ["BEACON_TEST_MODE"] = "1"
    try:
        for name in sorted(_declared_guards()):
            try:
                getattr(cloud_write_guard, name)("https://beacon-ai.dev")
            except cloud_write_guard.ProdWriteBlocked as exc:
                assert scope in str(exc), (
                    name + " の拒否文言が完全な射程を言っていません: " + str(exc))
            else:
                raise AssertionError(name + " が本番 × テスト文脈で拒否しませんでした")
    finally:
        if saved is None:
            os.environ.pop("BEACON_TEST_MODE", None)
        else:
            os.environ["BEACON_TEST_MODE"] = saved
        if hatch is not None:
            os.environ["BEACON_ALLOW_PROD_TEST_WRITE"] = hatch


def test_the_phrase_does_not_say_writes_only():
    note = cloud_write_guard._hatch_note()
    assert "prod test access" in note, note
    assert "prod test writes" not in note, (
        "射程に読み取りが含まれるのに『writes』と言っています: " + note)


def test_the_scope_guard_fails_when_a_guard_is_forgotten():
    declared = _declared_guards() | {"guard_prod_something_new"}
    scoped = set(cloud_write_guard._HATCH_SCOPED_GUARDS)
    assert sorted(declared - scoped) == ["guard_prod_something_new"]
