from __future__ import annotations

import ast
from pathlib import Path

ROUTER = Path(__file__).resolve().parent.parent / "server" / "store_router.py"
BACKEND_MODULES = {"firestore_client", "dynamodb_client", "mysql_client"}

ALLOWED_ASYMMETRIES = {
    "_db": "firestore 固有: test が db._db を patch する escape hatch",
    "get_db": "firestore 固有: test が db.get_db を patch する escape hatch",
    "COLLECTION": "firestore 固有: collection 名定数",
    "USERS_COLLECTION": "firestore 固有: users collection 名定数",
    "PROJECT_ID": "firestore 固有: GCP project id 定数",
    "SCHEMA_V3_ENTRY": "mysql v3 schema 定数。operations.py が backend+schema を見て v3 経路に分岐 (直呼びしない)",
    "get_project_v3": "mysql v3 entry-split。operations.py dispatch が backend 判定して呼ぶ (firestore/dynamodb は v3 未対応)",
    "save_project_v3": "mysql v3 entry-split。operations.py dispatch 経由 (同上)",
    "apply_project_op_v3": "mysql v3 entry-split。operations.py dispatch 経由 (同上)",
    "replace_project_v3": "mysql v3 entry-split。operations.py dispatch 経由 (同上)",
    "get_project_meta": "mysql 固有 最適化 (whole-doc meta の軽量取得)。他 backend は get_project で代替",
    "list_tick_candidate_project_ids": "mysql 固有 最適化。app.py が getattr guard で optional 扱い、無ければ全 project scan に fallback",
    "find_bus_event_by_client_id": "mysql 固有 client-id 冪等 helper。app.py が getattr guard で optional 扱い",
}


def _exports_per_backend() -> dict[str, set[str]]:
    tree = ast.parse(ROUTER.read_text(encoding="utf-8"))
    exports: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in BACKEND_MODULES:
            exports.setdefault(node.module, set()).update(
                alias.name for alias in node.names
            )
    return exports


def test_all_three_backends_present_in_router():
    exports = _exports_per_backend()
    assert set(exports) == BACKEND_MODULES, (
        f"store_router.py が想定した 3 backend を re-export していません: "
        f"見つかったのは {sorted(exports)}"
    )


def test_store_router_backend_parity():
    exports = _exports_per_backend()
    common = set.intersection(*exports.values())
    every = set().union(*exports.values())
    asymmetric = every - common
    unexplained = sorted(n for n in asymmetric if n not in ALLOWED_ASYMMETRIES)

    detail = []
    for name in unexplained:
        present = sorted(m for m, names in exports.items() if name in names)
        missing = sorted(BACKEND_MODULES - set(present))
        detail.append(f"  - {name}: {present} にあり {missing} に無い")

    assert not unexplained, (
        "store backend 間で re-export が非対称なのに理由が記録されていません:\n"
        + "\n".join(detail)
        + "\n→ 対策なら他 backend にも同じ関数を re-export する (全 backend に配る)。\n"
        "  意図的な非対称なら ALLOWED_ASYMMETRIES に『どの backend 専用か・app 側が\n"
        "  どう吸収するか (getattr guard / escape hatch)』を書くこと。\n"
        "背景: 2026-08 の本番 OOM は、1 backend にだけ入れた対策が別 backend へ移った\n"
        "瞬間 silent 失効したのが遠因 (ms-145 / e-5371)。"
    )


def test_allowlist_has_no_stale_entries():
    exports = _exports_per_backend()
    common = set.intersection(*exports.values())
    every = set().union(*exports.values())
    asymmetric = every - common
    stale = sorted(set(ALLOWED_ASYMMETRIES) - asymmetric)
    assert not stale, (
        f"ALLOWED_ASYMMETRIES に、もう非対称でない/router に存在しない名前が残って"
        f"います: {stale} — 対称化されたなら allowlist から削除してください。"
    )
