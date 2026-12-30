from __future__ import annotations

import os

import code_graph_derive


def _rel_module_path(file_path: str, repo: str) -> str | None:
    if not file_path:
        return None
    abspath = os.path.abspath(file_path)
    absrepo = os.path.abspath(repo)
    if abspath == absrepo or not abspath.startswith(absrepo + os.sep):
        return None
    return os.path.relpath(abspath, absrepo).replace(os.sep, "/")


def reminder_for_edit(file_path: str, repo: str,
                      modules: set[str] | None = None) -> str | None:
    rel = _rel_module_path(file_path, repo)
    if rel is None:
        return None
    if modules is None:
        modules = code_graph_derive.enumerate_source_modules(repo)
    if rel not in modules:
        return None
    return (
        f"BEACON: {rel} を編集しました。コード理解グラフ (code-graph) の "
        f"契約 / 継ぎ目がこの module について古くなったかもしれません。"
        f"契約 / 意図を直すには `python3 scripts/graph-curate.py --module {rel} "
        f"--contract \"…\"`、構造 (依存 / 新旧 module) のズレ確認は "
        f"`python3 scripts/check-graph-drift.py`。"
        f"(最小版 = 促すのみ、強制はしません)"
    )
