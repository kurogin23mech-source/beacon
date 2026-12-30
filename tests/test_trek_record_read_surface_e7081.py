from __future__ import annotations

import ast
import pathlib

REPO = pathlib.Path(__file__).resolve().parents[1]

READ_SURFACES = {
    "一覧 (HTTP)": (pathlib.Path("server/routers_treks.py"), '@router.get("/api/treks")'),
    "個別表示 (HTTP)": (pathlib.Path("server/routers_treks.py"),
                        '@router.get("/api/treks/{trek_id}")'),
    "記録の読み出し (HTTP)": (pathlib.Path("server/routers_treks.py"),
                              '@router.get("/api/treks/{trek_id}/logs.jsonl")'),
}

STORE_READS = ("get_trek", "list_treks", "list_trek_logs")
STORE_FILES = (pathlib.Path("server/firestore_client.py"),
               pathlib.Path("server/dynamodb_client.py"))


def _defines(path: pathlib.Path, name: str) -> bool:
    tree = ast.parse((REPO / path).read_text(encoding="utf-8"))
    return any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
               for n in ast.walk(tree))


def test_http_read_surfaces_survive():
    missing = []
    for label, (path, marker) in READ_SURFACES.items():
        if marker not in (REPO / path).read_text(encoding="utf-8"):
            missing.append(f"{label} ({marker} in {path})")
    assert not missing, (
        "過去の Trek の記録を読む面が落ちています: " + "; ".join(missing) +
        "。ms-185 e-7081 の判断は『読み出しは残し、書き込みだけ落とす』です。"
        "本当に読めなくするなら、判断記録を書き換えてからこのテストを畳むこと")


def test_store_read_functions_survive_on_both_backends():
    missing = [f"{path}:{name}" for path in STORE_FILES for name in STORE_READS
               if not _defines(path, name)]
    assert not missing, (
        f"保存層の読み取り関数が落ちています: {missing}。"
        f"片方の backend だけ残すと、backend を切り替えた瞬間に読めなくなる")


def test_the_local_read_path_is_gone_and_stays_gone():
    import importlib
    import sys

    sys.path.insert(0, str(REPO / "lib"))

    for mod_name, cls_name in (("store", "Store"), ("store_local", "LocalStore"),
                               ("store_api", "StoreApi"), ("store_sqlite", "SqliteStore")):
        mod = importlib.import_module(mod_name)
        cls = getattr(mod, cls_name, None)
        assert cls is not None, f"{mod_name}.{cls_name} が無い (この検査の前提が崩れている)"
        assert not hasattr(cls, "list_treks"), (
            f"{cls_name}.list_treks が戻っている — 読み手が在るか確かめること。"
            f"前回は読み手ゼロのまま『cmd_bus が来る』と書いて 5 ファイルに残した")

    api_client = importlib.import_module("api_client")
    for name in ("list_treks", "get_trek"):
        assert not hasattr(api_client.ApiClient, name), (
            f"api_client.ApiClient.{name} が戻っている — 32 メソッドに適用した"
            f"『呼び出し元ゼロなら落とす』と一貫しない")

    assert not (REPO / "lib" / "trek_store.py").exists(), (
        "lib/trek_store.py が戻っている — 読み手と一緒に戻したのか確認すること")


def test_the_search_path_can_still_include_trek_records():
    import inspect
    import sys
    sys.path.insert(0, str(REPO / "lib"))
    import retro_query
    params = inspect.signature(retro_query.retro_query).parameters
    assert "include_trek" in params, (
        "--include-trek の受け口が落ちています。記録は残っているのに "
        "横断検索から引けない状態になります")
    cli = (REPO / "lib" / "commands.py").read_text(encoding="utf-8")
    assert "BEACON_INCLUDE_TREK" in cli, (
        "CLI 側が --include-trek を渡さなくなっています (受け口だけ残っても "
        "人は引けない)")


RETIRED_KINDS = ("trek-review", "halt", "resume")


def test_the_decision_vocabulary_keeps_the_trek_kinds():
    import sys
    sys.path.insert(0, str(REPO / "lib"))
    import decision_vocab

    for kind in RETIRED_KINDS:
        assert kind in decision_vocab.RETIRED_DECISION_KINDS, (
            f"引退した種別 {kind!r} が読み手用の辞書から消えています。過去の判断記録を"
            f"この種別で引いた人に『綴り違いの可能性』と偽の警告が出ます (e-7320)")
        assert decision_vocab.explain_retired_decision_kind(kind), (
            f"{kind!r} の説明文が空です (読み手が種別の意味を解決できません)")
        assert kind not in decision_vocab.KNOWN_DECISION_KINDS, (
            f"{kind!r} が産出者台帳の母集団 (KNOWN_DECISION_KINDS) に戻っています。"
            f"産出する継ぎ目が無いので捕獲被覆の検査が永久に赤くなります。"
            f"本当に戻すなら producer を一緒に戻すこと")

    assert "scope-approval" in decision_vocab.KNOWN_DECISION_KINDS
    assert "scope-approval" not in decision_vocab.RETIRED_DECISION_KINDS


def test_retired_kinds_do_not_trigger_the_typo_warning():
    import sys
    sys.path.insert(0, str(REPO / "lib"))
    import cmd_decision

    recognized = cmd_decision._recognized_decision_kinds()
    for kind in RETIRED_KINDS:
        assert kind in recognized, (
            f"{kind!r} が『見覚えのある種別』に入っていません。0 件のときに綴り違いを"
            f"疑わせる偽の警告が出ます (e-7320)")
