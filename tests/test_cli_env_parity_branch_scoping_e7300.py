from __future__ import annotations

import importlib.util
import pathlib
import tempfile

REPO = pathlib.Path(__file__).resolve().parent.parent
CHECKER = REPO / "scripts" / "check-cli-env-parity.py"


def _load_checker():
    spec = importlib.util.spec_from_file_location("_cli_env_parity", CHECKER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PROBE = '''
def _handle(cmd, args):
    if cmd == "a":
        env = {"BEACON_A": "1"}
        _run_commands_py(x, "verb_a", env)
    elif cmd == "b":
        env = {"BEACON_B": "1"}
        _run_commands_py(x, "verb_b", env)
    elif cmd == "c":
        env = {"BEACON_C0": "1"}
        if args.flag:
            env["BEACON_C1"] = "1"
        _run_commands_py(x, "verb_c", env)
    elif cmd == "d":
        _run_commands_py(x, "verb_d", {"BEACON_D": "1"})
        env = {"BEACON_LATER": "1"}
    elif cmd == "e":
        try:
            env = {"BEACON_E": "1"}
            _run_commands_py(x, "verb_e", env)
        except Exception:
            env = {"BEACON_EXCEPT": "1"}
    elif cmd == "f":
        def _helper():
            env = {"BEACON_NESTED": "1"}
            return env
        g = lambda: {"BEACON_LAMBDA": "1"}
        env = {"BEACON_F": "1"}
        _run_commands_py(x, "verb_f", env)
    elif cmd == "g":
        try:
            pass
        except Exception:
            env = {"BEACON_G1": "1"}
        env = {"BEACON_G0": "1"}
        _run_commands_py(x, "verb_g", env)
'''


def _sets_for(src: str) -> dict:
    mod = _load_checker()
    with tempfile.TemporaryDirectory() as d:
        f = pathlib.Path(d) / "probe.py"
        f.write_text(src, encoding="utf-8")
        sets, _verbs = mod._python_sets(f)
    return {k: set(v) for k, v in sets.items()}


def test_sibling_branches_do_not_lend_each_other_keys():
    sets = _sets_for(PROBE)
    assert sets["verb_a"] == {"BEACON_A"}, (
        f"verb_a が隣の分岐の鍵を借りている: {sorted(sets['verb_a'])}")
    assert sets["verb_b"] == {"BEACON_B"}, (
        f"verb_b が隣の分岐の鍵を借りている: {sorted(sets['verb_b'])}")


def test_keys_added_along_the_reaching_path_still_count():
    sets = _sets_for(PROBE)
    assert sets["verb_c"] == {"BEACON_C0", "BEACON_C1"}, (
        f"経路上の追加が数えられていない: {sorted(sets['verb_c'])}")


def test_assignments_after_the_call_do_not_leak_backwards():
    sets = _sets_for(PROBE)
    assert sets["verb_d"] == {"BEACON_D"}, (
        f"呼び出しの後に置いた辞書を数えている (前方リーク): "
        f"{sorted(sets['verb_d'])}")


def test_the_real_dispatch_is_still_parseable_and_reports_verbs():
    mod = _load_checker()
    sets, verbs = mod._python_sets(REPO / "beacon_cli" / "dispatch.py")
    assert len(verbs) > 50, f"verb をほとんど拾えていない: {len(verbs)}"
    assert any(sets.get(v) for v in verbs), "どの verb も鍵を 1 つも拾えていない"


def test_an_except_handler_above_the_call_is_not_on_the_path():
    sets = _sets_for(PROBE)
    assert sets["verb_e"] == {"BEACON_E"}, (
        f"except 本体の鍵が経路に混入している: {sorted(sets['verb_e'])}")


def test_a_nested_definition_before_the_call_contributes_nothing():
    sets = _sets_for(PROBE)
    assert sets["verb_f"] == {"BEACON_F"}, (
        f"入れ子の定義の本体が経路に混入している: {sorted(sets['verb_f'])}")


def test_an_except_handler_before_the_call_still_counts():
    sets = _sets_for(PROBE)
    assert sets["verb_g"] == {"BEACON_G0", "BEACON_G1"}, (
        f"到達前に走り得る except の鍵を落としている (偽のギャップ): "
        f"{sorted(sets['verb_g'])}")


def test_a_loop_header_above_the_call_is_on_the_path():
    sets = _sets_for('''
def _handle(cmd, args):
    for k in [1]:
        env = {"BEACON_LOOP": "1"}
        _run_commands_py(x, "verb_loop", env)
''')
    assert sets["verb_loop"] == {"BEACON_LOOP"}, (
        f"ループ配下の経路が落ちている: {sorted(sets['verb_loop'])}")


def test_a_typo_in_the_header_table_fails_loudly_at_import():
    import subprocess
    import tempfile

    src = CHECKER.read_text(encoding="utf-8")
    assert 'ast.With: ("items",),' in src, "表の該当行が見つからない (検査の前提が崩れている)"
    mutated = src.replace('ast.With: ("items",),', 'ast.With: ("itemz",),', 1)
    with tempfile.TemporaryDirectory() as d:
        f = pathlib.Path(d) / "mutated.py"
        f.write_text(mutated, encoding="utf-8")
        proc = subprocess.run([__import__("sys").executable, "-B", str(f)],
                              capture_output=True, text=True, timeout=120,
                              cwd=str(REPO))
    assert proc.returncode != 0, (
        "表のフィールド名を間違えても落ちない — 参照側の getattr が None を返して"
        "黙って何も数えない形に戻っている")
    assert "_HEADER_FIELDS" in proc.stderr, (
        f"落ちたが理由が表の問題だと分からない: {proc.stderr[-300:]}")


def test_every_statement_type_with_a_body_is_classified():
    import ast as _ast

    checker = _load_checker()
    classified = set(checker._HEADER_FIELDS) | set(checker._NOT_EXECUTED_HERE)

    missing = []
    for name in dir(_ast):
        node_type = getattr(_ast, name)
        if not (isinstance(node_type, type) and issubclass(node_type, _ast.AST)):
            continue
        fields = getattr(node_type, "_fields", ())
        if not any(f in fields for f in ("body", "orelse", "finalbody", "handlers")):
            continue
        containers = tuple(t for t in (
            getattr(_ast, "stmt", None),
            getattr(_ast, "match_case", None),
            getattr(_ast, "excepthandler", None),
        ) if t is not None)
        if not issubclass(node_type, containers):
            continue
        if node_type in classified:
            continue
        if node_type in (_ast.stmt, _ast.AST, _ast.Module, _ast.Interactive,
                         _ast.Expression, getattr(_ast, "excepthandler", None)):
            continue
        missing.append(name)

    assert not missing, (
        f"body を持つ文型が分類から漏れています: {sorted(missing)}。"
        f"_HEADER_FIELDS (= 入る前に評価される header を挙げる) か "
        f"_NOT_EXECUTED_HERE (= 本体は走らない) のどちらかに足すこと。"
        f"漏れると、その文が祖先に来たときに header が静かに欠けます")


def test_while_with_and_match_headers_are_on_the_path():
    for label, src, verb in (
        ("while", '''
def _handle(cmd, args):
    while args.more:
        env = {"BEACON_W": "1"}
        _run_commands_py(x, "verb_w", env)
''', "verb_w"),
        ("with", '''
def _handle(cmd, args):
    with open(args.path) as fh:
        env = {"BEACON_W": "1"}
        _run_commands_py(x, "verb_w", env)
''', "verb_w"),
    ):
        sets = _sets_for(src)
        assert sets.get(verb) == {"BEACON_W"}, (
            f"{label} 配下の経路が繋がっていない: {sorted(sets.get(verb) or [])}")


def test_a_walrus_assignment_is_counted():
    sets = _sets_for('''
def _handle(cmd, args):
    if cmd == "w":
        if (env := {"BEACON_WALRUS": "1"}):
            _run_commands_py(x, "verb_walrus", env)
''')
    assert sets.get("verb_walrus") == {"BEACON_WALRUS"}, (
        f"walrus で組んだ辞書を数えていない: {sorted(sets.get('verb_walrus') or [])}")


def test_a_call_inside_an_except_handler_has_a_known_limit():
    sets = _sets_for('''
def _handle(cmd, args):
    if cmd == "x":
        try:
            env = {"BEACON_TRY": "1"}
            risky()
        except Exception:
            env["BEACON_EXC"] = "1"
            _run_commands_py(x, "verb_exc", env)
''')
    got = sets.get("verb_exc") or set()
    assert got == {"BEACON_EXC"}, (
        f"except 節の中の経路の扱いが変わった: {sorted(got)}。"
        f"try 本体の鍵まで数えるようになったなら、それは限界の解消なので "
        f"scripts/check-cli-env-parity.py の ast.ExceptHandler の注記と"
        f"この試験の期待値を一緒に直すこと")
