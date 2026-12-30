from __future__ import annotations

import ast
import os

import code_graph_derive


def _names_used(node: ast.AST) -> set[str]:
    used: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            used.add(sub.id)
    return used


def _deps_for(node: ast.AST, alias: dict[str, str], self_path: str) -> list[str]:
    used = _names_used(node)
    deps = {alias[name] for name in used if name in alias}
    deps.discard(self_path)
    return sorted(deps)


def _doc_first_line(node: ast.AST) -> str:
    doc = ast.get_docstring(node)
    if not doc:
        return ""
    return doc.strip().splitlines()[0].strip()


def zoom_module(repo: str, module_path: str) -> dict:
    abspath = os.path.join(repo, module_path)
    if not module_path.endswith(".py") or not os.path.isfile(abspath):
        return {"module": module_path, "found": False}
    source = open(abspath, encoding="utf-8").read()
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {"module": module_path, "found": False}

    modules = code_graph_derive.enumerate_source_modules(repo)
    src_dir = module_path.split("/", 1)[0]
    alias = code_graph_derive.import_alias_map(tree, modules, src_dir)

    symbols: list[dict] = []

    def emit(node, kind, parent=""):
        name = getattr(node, "name", "")
        symbols.append({
            "name": f"{parent}.{name}" if parent else name,
            "kind": kind,
            "lineno": getattr(node, "lineno", 0),
            "end_lineno": getattr(node, "end_lineno", 0),
            "doc": _doc_first_line(node),
            "depends_on": _deps_for(node, alias, module_path),
        })

    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            emit(node, "function")
        elif isinstance(node, ast.AsyncFunctionDef):
            emit(node, "async-function")
        elif isinstance(node, ast.ClassDef):
            emit(node, "class")
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    emit(sub, "method", parent=node.name)

    return {
        "module": module_path,
        "found": True,
        "line_count": source.count("\n") + 1,
        "symbol_count": len(symbols),
        "symbols": symbols,
    }
