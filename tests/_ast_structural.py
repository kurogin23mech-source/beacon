from __future__ import annotations

import ast


def callee_name(call: ast.Call) -> str:
    f = call.func
    if isinstance(f, ast.Name):
        return f.id
    return getattr(f, "attr", "") or ""


def called_names(node: ast.AST) -> set:
    out = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            name = callee_name(sub)
            if name:
                out.add(name)
    return out


def function_named(tree: ast.AST, name: str):
    for node in ast.walk(tree):
        if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name == name):
            return node
    return None


def called_names_in_function(tree: ast.AST, name: str) -> set:
    fn = function_named(tree, name)
    return called_names(fn) if fn is not None else set()


def functions_of(node: ast.AST) -> dict:
    return {fn.name: fn for fn in getattr(node, "body", [])
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))}
