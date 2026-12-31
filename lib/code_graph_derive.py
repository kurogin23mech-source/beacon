from __future__ import annotations

import ast
import glob as globmod
import os
import re

from code_graph import CodeGraph, Edge, Node

PY_DIRS = ("lib", "server")
MJS_DIRS = ("channel",)

NON_MODULE_PREFIXES = ("seam:", "cli:", "api:", "skill:", "route:")
MODULE_DIR_PREFIXES = ("lib/", "server/", "channel/")


def enumerate_source_modules(repo: str) -> set[str]:
    mods: set[str] = set()
    for d in PY_DIRS:
        for fp in globmod.glob(os.path.join(repo, d, "*.py")):
            base = os.path.basename(fp)
            if base == "__init__.py":
                continue
            mods.add(f"{d}/{base}")
    for d in MJS_DIRS:
        for fp in globmod.glob(os.path.join(repo, d, "*.mjs")):
            mods.add(f"{d}/{os.path.basename(fp)}")
    return mods


def name_index(modules: set[str], directory: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for path in modules:
        if path.startswith(directory + "/") and path.endswith(".py"):
            out[os.path.basename(path)[:-3]] = path
    return out


def resolve_import(name: str, src_dir: str,
                    lib_idx: dict[str, str], server_idx: dict[str, str]) -> str | None:
    if src_dir == "lib" and name in lib_idx:
        return lib_idx[name]
    if src_dir == "server" and name in server_idx:
        return server_idx[name]
    if name in lib_idx:
        return lib_idx[name]
    if name in server_idx:
        return server_idx[name]
    return None


def _module_imports(source: str) -> list[str]:
    names: list[str] = []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return names
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if (node.level or 0) == 0 and node.module:
                names.append(node.module.split(".")[0])
    return names


def python_import_edges(repo: str, modules: set[str]) -> list[Edge]:
    lib_idx = name_index(modules, "lib")
    server_idx = name_index(modules, "server")
    edges: list[Edge] = []
    for path in sorted(modules):
        if not path.endswith(".py"):
            continue
        src_dir = path.split("/", 1)[0]
        try:
            source = open(os.path.join(repo, path), encoding="utf-8").read()
        except OSError:
            continue
        for name in _module_imports(source):
            dst = resolve_import(name, src_dir, lib_idx, server_idx)
            if dst and dst != path:
                edges.append(Edge(src=path, dst=dst, type="depends-on"))
    return edges


def import_alias_map(tree: ast.Module, modules: set[str], src_dir: str) -> dict[str, str]:
    lib_idx = name_index(modules, "lib")
    server_idx = name_index(modules, "server")
    alias: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                bare = a.name.split(".")[0]
                dst = resolve_import(bare, src_dir, lib_idx, server_idx)
                if dst:
                    alias[a.asname or bare] = dst
        elif isinstance(node, ast.ImportFrom):
            if (node.level or 0) != 0 or not node.module:
                continue
            dst = resolve_import(node.module.split(".")[0], src_dir, lib_idx, server_idx)
            if not dst:
                continue
            for a in node.names:
                alias[a.asname or a.name] = dst
    return alias


def call_edges(repo: str, modules: set[str]) -> list[Edge]:
    edges: list[Edge] = []
    for path in sorted(m for m in modules if m.endswith(".py")):
        src_dir = path.split("/", 1)[0]
        try:
            tree = ast.parse(open(os.path.join(repo, path), encoding="utf-8").read())
        except (OSError, SyntaxError):
            continue
        alias = import_alias_map(tree, modules, src_dir)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            base = None
            if isinstance(func, ast.Name):
                base = func.id
            elif isinstance(func, ast.Attribute):
                inner = func.value
                if isinstance(inner, ast.Name):
                    base = inner.id
            dst = alias.get(base) if base else None
            if dst and dst != path:
                edges.append(Edge(src=path, dst=dst, type="depends-on"))
    return edges


_MJS_SPEC_RE = re.compile(
    r"""(?:from|import)\s+['"]([^'"]+)['"]|require\(\s*['"]([^'"]+)['"]\s*\)""")


def mjs_import_edges(repo: str, modules: set[str]) -> list[Edge]:
    edges: list[Edge] = []
    for path in sorted(m for m in modules if m.endswith(".mjs")):
        try:
            src = open(os.path.join(repo, path), encoding="utf-8").read()
        except OSError:
            continue
        for m1, m2 in _MJS_SPEC_RE.findall(src):
            spec = m1 or m2
            if not spec.startswith("."):
                continue
            base = os.path.basename(spec)
            if not base.endswith(".mjs"):
                base += ".mjs"
            dst = f"channel/{base}"
            if dst in modules and dst != path:
                edges.append(Edge(src=path, dst=dst, type="depends-on"))
    return edges


def _norm_path(p: str) -> str:
    n = re.sub(r"\{[^}]+\}", "{}", p.rstrip("/"))
    return n or "/"


def route_surfaces(repo: str, modules: set[str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    app_rel = "server/app.py"
    app_fp = os.path.join(repo, "server", "app.py")
    if app_rel in modules and os.path.isfile(app_fp):
        txt = open(app_fp, encoding="utf-8").read()
        for meth, path in re.findall(
                r'@app\.(get|post|put|patch|delete|websocket)\(\s*["\']([^"\']+)["\']', txt):
            out.append((app_rel, f"api:{meth.upper()} {_norm_path(path)}"))
    scan: list[tuple[str, str]] = [
        (os.path.join(repo, "server", "trailnode.py"), "/api/trailnode"),
        (os.path.join(repo, "server", "trailnode_orgs.py"), "/api/trailnode/orgs"),
    ]
    scan += [(fp, "") for fp in sorted(globmod.glob(os.path.join(repo, "server", "routers_*.py")))]
    for fp, prefix in scan:
        rel = os.path.relpath(fp, repo).replace(os.sep, "/")
        if rel not in modules or not os.path.isfile(fp):
            continue
        txt = open(fp, encoding="utf-8").read()
        for meth, path in re.findall(
                r'@router\.(get|post|put|patch|delete|websocket)\(\s*["\']([^"\']*)["\']', txt):
            out.append((rel, f"api:{meth.upper()} {_norm_path(prefix + path)}"))
    return out


def cli_surfaces(repo: str, modules: set[str]) -> list[tuple[str, str]]:
    cpath = os.path.join(repo, "lib", "commands.py")
    if "lib/commands.py" not in modules or not os.path.isfile(cpath):
        return []
    src = open(cpath, encoding="utf-8").read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    handler_to_mod = import_alias_map(tree, modules, "lib")
    m = re.search(r"\n    commands = \{(.*?)\n    \}", src, re.S)
    out: list[tuple[str, str]] = []
    if not m:
        return out
    for verb, handler in re.findall(r'"([a-z0-9_]+)"\s*:\s*([A-Za-z_][A-Za-z0-9_]*)', m.group(1)):
        mod = handler_to_mod.get(handler)
        if mod:
            out.append((mod, f"cli:beacon {verb.replace('_', ' ')}"))
    return out


def all_depends_on_edges(repo: str, modules: set[str]) -> list[Edge]:
    return (python_import_edges(repo, modules)
            + call_edges(repo, modules)
            + mjs_import_edges(repo, modules))


def all_surface_pairs(repo: str, modules: set[str]) -> list[tuple[str, str]]:
    return route_surfaces(repo, modules) + cli_surfaces(repo, modules)


def augment_with_machine_layer(graph: CodeGraph, repo: str) -> dict:
    modules = enumerate_source_modules(repo)
    nodes_added = 0
    for m in modules:
        if not graph.has_node(m):
            graph.add_node(Node(id=m, path=m))
            nodes_added += 1

    edges_added = 0
    for e in all_depends_on_edges(repo, modules):
        if graph.has_node(e.src) and graph.has_node(e.dst):
            if graph.add_edge(e):
                edges_added += 1

    surfaces_added = 0
    for module_id, surface_id in all_surface_pairs(repo, modules):
        if not graph.has_node(module_id):
            continue
        if not graph.has_node(surface_id):
            kind = "API" if surface_id.startswith("api:") else "CLI"
            graph.add_node(Node(id=surface_id, role=f"surface ({kind}): {surface_id}"))
        if graph.add_edge(Edge(src=module_id, dst=surface_id, type="surfaces-as")):
            surfaces_added += 1

    return {"nodes_added": nodes_added, "edges_added": edges_added,
            "surfaces_added": surfaces_added}


def module_node_ids(graph: CodeGraph) -> set[str]:
    return {n.id for n in graph.nodes() if n.id.startswith(MODULE_DIR_PREFIXES)}


def diff_against_source(graph: CodeGraph, repo: str) -> dict:
    modules = enumerate_source_modules(repo)
    gm = module_node_ids(graph)
    missing_nodes = sorted(modules - gm)
    phantom_nodes = sorted(gm - modules)

    ie = {(e.src, e.dst) for e in all_depends_on_edges(repo, modules)}
    ge = {(e.src, e.dst) for e in graph.edges() if e.type == "depends-on"}
    missing_edges = sorted(ie - ge)
    phantom_edges = sorted(ge - ie)

    src_surf = {(m, s) for m, s in all_surface_pairs(repo, modules)}
    g_surf = {(e.src, e.dst) for e in graph.edges() if e.type == "surfaces-as"}
    missing_surfaces = sorted(src_surf - g_surf)
    phantom_surfaces = sorted(g_surf - src_surf)

    clean = not (missing_nodes or phantom_nodes or missing_edges or phantom_edges
                 or missing_surfaces or phantom_surfaces)
    return {
        "clean": clean,
        "missing_nodes": missing_nodes,
        "phantom_nodes": phantom_nodes,
        "missing_edges": missing_edges,
        "phantom_edges": phantom_edges,
        "missing_surfaces": missing_surfaces,
        "phantom_surfaces": phantom_surfaces,
        "counts": {
            "source_modules": len(modules),
            "graph_module_nodes": len(gm),
            "source_depends_on": len(ie),
            "graph_depends_on": len(ge),
            "source_surfaces_as": len(src_surf),
            "graph_surfaces_as": len(g_surf),
        },
    }
