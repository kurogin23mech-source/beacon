#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import glob
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))

import capability_ledger as cl
import work_model as _wm
import target_state as _ts


def _scanned_paths(commands_path: str = "") -> list:
    if commands_path:
        return [commands_path]
    lib = os.path.join(REPO, "lib")
    candidates = [os.path.join(lib, "commands.py"),
                  os.path.join(lib, "commands_shared.py")]
    candidates += sorted(glob.glob(os.path.join(lib, "cmd_*.py")))
    seen, out = set(), []
    for p in candidates:
        ap = os.path.abspath(p)
        if ap not in seen and os.path.exists(p):
            seen.add(ap)
            out.append(p)
    return out


def _load_trees(paths: list) -> list:
    out = []
    for p in paths:
        src = open(p, encoding="utf-8").read()
        tree = ast.parse(src)
        rel = os.path.relpath(p, REPO)
        out.append((rel, tree, _build_function_index(tree)))
    return out


def _forbidden_attr(node: ast.AST) -> str:
    if not isinstance(node, ast.Call):
        return ""
    fn = node.func
    if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
        dotted = f"{fn.value.id}.{fn.attr}"
        if dotted in cl.PROFESSION_CONCRETE_SYMBOLS:
            return dotted
    return ""


def _build_function_index(tree: ast.AST) -> list:
    funcs = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = getattr(node, "end_lineno", node.lineno)
            funcs.append((node.name, node.lineno, end))
    return funcs


def _enclosing_function(funcs: list, lineno: int) -> str:
    best, best_span = "", None
    for name, start, end in funcs:
        if start <= lineno <= end:
            span = end - start
            if best_span is None or span < best_span:
                best, best_span = name, span
    return best


def _verb_of_handler(handler: str) -> str:
    return handler[4:] if handler.startswith("cmd_") else ""


def _build_reverse_call_graph(trees: list) -> dict:
    edges: dict = {}
    for _rel, tree, funcs in trees:
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            if not isinstance(f, ast.Name):
                continue
            caller = _enclosing_function(funcs, node.lineno)
            if caller:
                edges.setdefault(f.id, set()).add(caller)
    return edges


def _cmd_handlers_reaching(callers_map: dict, start: str) -> list:
    seen, stack, result = set(), [start], set()
    while stack:
        fn = stack.pop()
        for caller in callers_map.get(fn, ()):
            if caller in seen:
                continue
            seen.add(caller)
            if caller.startswith("cmd_"):
                result.add(caller)
            stack.append(caller)
    return sorted(result)


def _governing_shared_verbs(trees: list, file_funcs: list, lineno: int,
                            callers_map: dict = None) -> list:
    if callers_map is None:
        callers_map = _build_reverse_call_graph(trees)
    encloser = _enclosing_function(file_funcs, lineno)
    candidates = []
    if encloser.startswith("cmd_"):
        candidates.append((_verb_of_handler(encloser), ""))
    elif encloser:
        for h in _cmd_handlers_reaching(callers_map, encloser):
            candidates.append((_verb_of_handler(h), encloser))
    out = []
    for verb, via in candidates:
        scope = cl.scope_of(verb)
        if cl.is_profession_shared(scope):
            out.append((verb, scope, via))
    return out


def _collection_key(node: ast.AST) -> str:
    if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
        sl = node.slice
        if isinstance(sl, ast.Constant) and isinstance(sl.value, str) \
                and sl.value in cl.PROFESSION_CONCRETE_COLLECTIONS:
            return sl.value
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
            and node.func.attr == "get" and node.args:
        a0 = node.args[0]
        if isinstance(a0, ast.Constant) and isinstance(a0.value, str) \
                and a0.value in cl.PROFESSION_CONCRETE_COLLECTIONS:
            return a0.value
    return ""


def _arm_key(node: ast.AST) -> str:
    if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
        sl = node.slice
        if isinstance(sl, ast.Constant) and isinstance(sl.value, str) \
                and sl.value in cl.PROFESSION_CONCRETE_ARMS:
            return sl.value
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
            and node.func.attr == "get" and node.args:
        a0 = node.args[0]
        if isinstance(a0, ast.Constant) and isinstance(a0.value, str) \
                and a0.value in cl.PROFESSION_CONCRETE_ARMS:
            return a0.value
    return ""


_ARM_SCAN_EXCLUDE = {"occupation.py"}


_AGGREGATOR_SIGNALS = ("iter_target_records", "target_collections",
                       "target_decomposition")


def _calls_iter_target_records(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else (
                f.id if isinstance(f, ast.Name) else "")
            if name in _AGGREGATOR_SIGNALS:
                return True
    return False


def arm_scanned_modules() -> list:
    return sorted(os.path.splitext(os.path.basename(p))[0]
                  for p in _arm_scanned_paths())


def _arm_scanned_paths(arm_path: str = "") -> list:
    if arm_path:
        return [arm_path]
    out = []
    for p in sorted(glob.glob(os.path.join(REPO, "lib", "*.py"))):
        if os.path.basename(p) in _ARM_SCAN_EXCLUDE:
            continue
        try:
            tree = ast.parse(open(p, encoding="utf-8").read())
        except SyntaxError:
            continue
        if _calls_iter_target_records(tree):
            out.append(p)
    return out


def check_coverage() -> dict:
    return cl.reconcile()


_RATCHET_SCAN = {
    "symbol": {"output_key": "symbol", "attribution": "verbs",
               "key_extractor": _forbidden_attr, "population": _scanned_paths},
    "collection": {"output_key": "collection", "attribution": "verbs",
                   "key_extractor": _collection_key, "population": _scanned_paths},
    "arm": {"output_key": "arm", "attribution": "site",
            "key_extractor": _arm_key, "population": _arm_scanned_paths},
}

_REACH_NARROWING_FAMILIES = tuple(_RATCHET_SCAN) + ("iterator_narrowing",)


def _find_family_reaches(family: str, path: str = "") -> list:
    spec = _RATCHET_SCAN[family]
    ok, extract = spec["output_key"], spec["key_extractor"]
    hits = []
    if spec["attribution"] == "verbs":
        trees = _load_trees(spec["population"](path))
        callers_map = _build_reverse_call_graph(trees)
        for rel, tree, funcs in trees:
            for node in ast.walk(tree):
                token = extract(node)
                if not token:
                    continue
                for verb, scope, via in _governing_shared_verbs(
                        trees, funcs, node.lineno, callers_map):
                    status, advice = cl.classify_reach(family, (verb, token))
                    hits.append({"verb": verb, "scope": scope, ok: token,
                                 "advice": advice, "via": via, "file": rel,
                                 "lineno": node.lineno, "status": status})
        dedup = lambda h: (h["verb"], h[ok], h["via"], h["file"], h["lineno"])
        order = lambda h: (h["verb"], h["file"], h["lineno"])
    else:
        for p in spec["population"](path):
            tree = ast.parse(open(p, encoding="utf-8").read())
            rel = os.path.relpath(p, REPO)
            site = os.path.splitext(os.path.basename(p))[0]
            for node in ast.walk(tree):
                token = extract(node)
                if not token:
                    continue
                status, advice = cl.classify_reach(family, (site, token))
                hits.append({"site": site, ok: token, "advice": advice,
                             "file": rel, "lineno": node.lineno,
                             "status": status})
        dedup = lambda h: (h["site"], h[ok], h["file"], h["lineno"])
        order = lambda h: (h["site"], h["file"], h["lineno"])
    seen, unique = set(), []
    for h in hits:
        k = dedup(h)
        if k not in seen:
            seen.add(k)
            unique.append(h)
    return sorted(unique, key=order)


def find_invariant_violations(commands_path: str = "") -> list:
    return _find_family_reaches("symbol", commands_path)


def find_collection_coupling(commands_path: str = "") -> list:
    return _find_family_reaches("collection", commands_path)


def find_arm_coupling(arm_path: str = "") -> list:
    return _find_family_reaches("arm", arm_path)


def _target_id_prefixes() -> tuple:
    return _wm.known_target_prefixes()


def _narrowing_hits(tree: ast.AST) -> list:
    prefixes = set(_target_id_prefixes())
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == "startswith":
            consts = []
            for a in node.args:
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    consts.append(a.value)
                elif isinstance(a, ast.Tuple):
                    consts += [e.value for e in a.elts
                               if isinstance(e, ast.Constant)
                               and isinstance(e.value, str)]
            for v in consts:
                if v in prefixes:
                    hits.append(("id-prefix", v, node.lineno))
        if isinstance(node, ast.Compare):
            consts = []
            for c in [node.left, *node.comparators]:
                if isinstance(c, ast.Constant) and isinstance(c.value, str):
                    consts.append(c.value)
                elif isinstance(c, (ast.Tuple, ast.Set, ast.List)):
                    consts += [e.value for e in c.elts
                               if isinstance(e, ast.Constant)
                               and isinstance(e.value, str)]
            for v in consts:
                if v in cl.DEV_NARROWING_STATE_VOCAB:
                    hits.append(("dev-state", v, node.lineno))
    return hits


_NARROWING_ADVICE = {
    "id-prefix":
        "filtering iter_target_records by an id-prefix keeps only ONE class and "
        "drops the others (a sales project's opp-/acc- Targets). Branch on the "
        "manifest's target-class kind (occupation.profession_manifest) or handle "
        "every enumerated record, not one prefix.",
    "dev-state":
        "branching on a dev-milestone state literal assumes the dev lifecycle a "
        "sales opportunity (phases) / operation (open/closed) never has. Read the "
        "class's state model (target_state.state_model_for) instead of a hardcoded "
        "dev status.",
}


def find_iterator_narrowing(path: str = "") -> list:
    paths = [path] if path else _arm_scanned_paths()
    out = []
    for p in paths:
        with open(p, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        rel = os.path.relpath(p, REPO)
        stem = os.path.splitext(os.path.basename(p))[0]
        for signal_kind, token, lineno in _narrowing_hits(tree):
            status, evidence = cl.classify_narrowing(stem, token)
            advice = evidence if status == "reviewed_correct" \
                else _NARROWING_ADVICE[signal_kind]
            out.append({"module": stem, "signal_kind": signal_kind, "token": token,
                        "advice": advice, "file": rel,
                        "lineno": lineno, "status": status})
    return out


def _completion_scan_paths() -> list:
    lib = os.path.join(REPO, "lib")
    out = list(_scanned_paths())
    for p in sorted(glob.glob(os.path.join(REPO, "server", "*.py"))):
        if os.path.exists(p):
            out.append(p)
    return out


def _decision_scan_paths() -> list:
    out = []
    for pat in (os.path.join(REPO, "lib", "*.py"), os.path.join(REPO, "server", "*.py")):
        for p in sorted(glob.glob(pat)):
            if os.path.exists(p):
                out.append(p)
    return out


def _direct_call_tokens(trees: list) -> dict:
    out: dict = {}
    for _rel, tree, funcs in trees:
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            if isinstance(fn, ast.Name):
                token = fn.id
            elif isinstance(fn, ast.Attribute):
                token = fn.attr
            else:
                continue
            host = _enclosing_function(funcs, node.lineno)
            if host:
                out.setdefault(host, set()).add(token)
    return out


def _wired_tokens(trees: list) -> set:
    out: set = set()

    def _tok(node):
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return node.attr
        return None

    for _rel, tree, _funcs in trees:
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                t = _tok(node.func)
                if t:
                    out.add(t)
            elif isinstance(node, ast.Dict):
                for value in node.values:
                    t = _tok(value)
                    if t:
                        out.add(t)
    return out


def _terminable_builtin_classes() -> list:
    out = []
    for kind, cls in _ts.BUILTIN_TARGET_CLASSES.items():
        if not cls.get("never_terminal", False) and cls.get("completion_gate"):
            out.append((kind, cls.get("completion_gate")))
    return out


def find_producer_coverage_gaps() -> list:
    trees = _load_trees(_completion_scan_paths())
    wired = set()
    for tokens in _direct_call_tokens(trees).values():
        wired |= tokens
    gaps = []
    for dim, spec in cl.COMPLETION_DIMENSIONS.items():
        tokens = cl.COMPLETION_PRODUCER_CALLS.get(dim, frozenset())
        producer_exists = any(t in wired for t in tokens)
        declaration_driven = spec.get("mode") == "declaration-driven"
        if not producer_exists and not declaration_driven:
            gaps.append({"dimension": dim, "mode": spec.get("mode", ""),
                         "advice": spec.get("advice", ""), "status": "new_violation"})
    return gaps


def find_completion_seam_gaps() -> list:
    trees = _load_trees(_completion_scan_paths())
    calls = _direct_call_tokens(trees)

    def _reaches(handlers: tuple, producer_tokens) -> bool:
        for h in handlers:
            if calls.get(h, set()) & set(producer_tokens):
                return True
        return False

    targets = [(kind, gate) for kind, gate in _terminable_builtin_classes()]
    targets.append((cl.DESCRIPTOR_TERMINAL_SENTINEL, _ts.GATE_SELF_CLOSE_BAN))

    gaps = []
    for kind, gate in targets:
        handlers = cl.terminal_handlers_for(kind, gate_is_spine=(gate == _ts.GATE_SPINE))
        for dim in cl.COMPLETION_DIMENSIONS:
            if not _reaches(handlers, cl.COMPLETION_PRODUCER_CALLS.get(dim, frozenset())):
                status, advice = cl.classify_completion_seam(kind, dim)
                gaps.append({"class": kind, "dimension": dim, "terminals": list(handlers),
                             "status": status, "advice": advice})
    return sorted(gaps, key=lambda g: (g["class"], g["dimension"]))


def _definition_sites(trees: list) -> list:
    sites = []

    def _tok(node):
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return node.attr
        return None

    def _own_tokens(fn_node):
        tokens = set()
        nested = {n for n in ast.walk(fn_node)
                  if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and n is not fn_node}
        nested_nodes = set()
        for n in nested:
            nested_nodes |= set(ast.walk(n))
        for node in ast.walk(fn_node):
            if isinstance(node, ast.Call) and node not in nested_nodes:
                t = _tok(node.func)
                if t:
                    tokens.add(t)
        return tokens

    def _walk(node, chain):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                here = [child.name] + chain
                sites.append((here, _own_tokens(child)))
                _walk(child, here)
            elif isinstance(child, ast.ClassDef):
                _walk(child, [child.name] + chain)

    for _rel, tree, _funcs in trees:
        _walk(tree, [])
    return sites


_SITES_CACHE: dict = {}


def _route_entry_points(trees: list) -> set:
    names: set = set()
    for _rel, tree, _funcs in trees:
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for deco in node.decorator_list:
                f = deco.func if isinstance(deco, ast.Call) else deco
                if (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)
                        and f.value.id in ("router", "app")):
                    names.add(node.name)
                    break
    return names


def _completion_scan_index() -> dict:
    if not _SITES_CACHE:
        trees = _load_trees(_completion_scan_paths())
        _SITES_CACHE["sites"] = _definition_sites(trees)
        _SITES_CACHE["routes"] = _route_entry_points(trees)
    return _SITES_CACHE


def _terminal_reaching_names(sites: list, prims: set) -> set:
    by_name: dict = {}
    for chain, tokens in sites:
        by_name.setdefault(chain[0], set()).update(tokens)
    reaching = set(prims)
    changed = True
    while changed:
        changed = False
        for name, tokens in by_name.items():
            if name not in reaching and (tokens & reaching):
                reaching.add(name)
                changed = True
    return reaching


def _unregistered_terminal_rows(sites: list, routes: set, cls: str, prims: set,
                                registered: set) -> list:
    reaching = _terminal_reaching_names(sites, prims)
    rows = []
    seen = set()
    for chain, tokens in sites:
        hit = tokens & reaching
        if not hit:
            continue
        entry = next((name for name in chain
                      if name.startswith("cmd_") or name in routes), "")
        if not entry or entry in registered or entry in seen:
            continue
        seen.add(entry)
        status, advice = cl.classify_unregistered_terminal(cls, entry)
        rows.append({"class": cls, "function": entry, "primitives": sorted(hit),
                     "registered": sorted(registered), "status": status,
                     "advice": advice})
    return rows


def find_unregistered_terminal_gaps() -> list:
    index = _completion_scan_index()
    spine_kinds = {kind for kind, gate in _terminable_builtin_classes()
                   if gate == _ts.GATE_SPINE}
    gaps = []
    for cls in sorted(cl.COMPLETION_TERMINAL_PRIMITIVES):
        gaps.extend(_unregistered_terminal_rows(
            index["sites"], index["routes"], cls,
            set(cl.COMPLETION_TERMINAL_PRIMITIVES[cls]),
            set(cl.terminal_handlers_for(cls, gate_is_spine=(cls in spine_kinds)))))
    return gaps


def find_unregistered_spine_terminal_gaps() -> list:
    index = _completion_scan_index()
    return _unregistered_terminal_rows(
        index["sites"], index["routes"], "*shared-spine*",
        set(cl.SHARED_SPINE_TERMINAL_PRIMITIVES),
        set(cl.SHARED_SPINE_TERMINAL_HANDLERS))


def find_decision_capture_gaps() -> list:
    trees = _load_trees(_decision_scan_paths())
    wired = _wired_tokens(trees)
    gaps = []
    for kind in sorted(cl.DECISION_CAPTURE_PRODUCERS):
        producers = cl.DECISION_CAPTURE_PRODUCERS[kind]
        if cl.decision_capture_requires_all(kind):
            unwired = sorted(t for t in producers if t not in wired)
        else:
            unwired = [] if any(t in wired for t in producers) else sorted(producers)
        if unwired:
            status, advice = cl.classify_decision_capture(kind)
            gaps.append({"kind": kind, "producers": sorted(producers),
                         "unwired": unwired, "status": status, "advice": advice})
    return gaps


def run(commands_path: str = "", arm_path: str = "") -> dict:
    cov = check_coverage()
    skill_cov = cl.reconcile_skills()
    ownership = cl.reconcile_ownership()
    skill_ownership = cl.reconcile_skills_ownership()
    all_symbol = find_invariant_violations(commands_path)
    new_symbol = [v for v in all_symbol if v["status"] == "new_violation"]
    pending_symbol = [v for v in all_symbol if v["status"] == "pending_debt"]
    reviewed_symbol = [v for v in all_symbol if v["status"] == "reviewed_correct"]
    all_collection = find_collection_coupling(commands_path)
    new_collection = [c for c in all_collection if c["status"] == "new_violation"]
    pending_collection = [c for c in all_collection if c["status"] == "pending_debt"]
    reviewed_collection = [c for c in all_collection if c["status"] == "reviewed_correct"]
    all_arm = find_arm_coupling(arm_path)
    new_arm = [a for a in all_arm if a["status"] == "new_violation"]
    pending_arm = [a for a in all_arm if a["status"] == "pending_debt"]
    reviewed_arm = [a for a in all_arm if a["status"] == "reviewed_correct"]
    all_iterator_narrowing = find_iterator_narrowing(arm_path)
    new_iterator_narrowing = [n for n in all_iterator_narrowing if n["status"] == "new_violation"]
    pending_iterator_narrowing = [n for n in all_iterator_narrowing if n["status"] == "pending_debt"]
    reviewed_iterator_narrowing = [n for n in all_iterator_narrowing if n["status"] == "reviewed_correct"]
    l0_leak = cl.shipped_l0_verbs()
    l0_skill_leak = cl.shipped_l0_skills()
    producer_coverage = find_producer_coverage_gaps()
    all_completion_seam = find_completion_seam_gaps()
    new_completion_seam = [g for g in all_completion_seam if g["status"] == "new_violation"]
    pending_completion_seam = [g for g in all_completion_seam if g["status"] == "pending_debt"]
    all_decision_capture = find_decision_capture_gaps()
    new_decision_capture = [g for g in all_decision_capture if g["status"] == "new_violation"]
    pending_decision_capture = [g for g in all_decision_capture if g["status"] == "pending_debt"]
    all_unregistered_terminal = (find_unregistered_terminal_gaps()
                                 + find_unregistered_spine_terminal_gaps())
    new_unregistered_terminal = [g for g in all_unregistered_terminal
                                 if g["status"] == "new_violation"]
    pending_unregistered_terminal = [g for g in all_unregistered_terminal
                                     if g["status"] == "pending_debt"]
    ok = (not cov["unclassified"] and not skill_cov["unclassified"]
          and not ownership["unowned"] and not skill_ownership["unowned"]
          and not new_symbol and not new_collection and not new_arm
          and not new_iterator_narrowing
          and not l0_leak and not l0_skill_leak
          and not producer_coverage and not new_completion_seam
          and not new_decision_capture and not new_unregistered_terminal)
    return {"ok": ok, "coverage": cov, "skill_coverage": skill_cov,
            "ownership": ownership, "skill_ownership": skill_ownership,
            "families": list(_REACH_NARROWING_FAMILIES),
            "all_symbol": all_symbol,
            "new_symbol": new_symbol,
            "pending_symbol": pending_symbol,
            "reviewed_symbol": reviewed_symbol,
            "all_collection": all_collection,
            "new_collection": new_collection,
            "pending_collection": pending_collection,
            "reviewed_collection": reviewed_collection,
            "all_arm": all_arm,
            "new_arm": new_arm,
            "pending_arm": pending_arm,
            "reviewed_arm": reviewed_arm,
            "all_iterator_narrowing": all_iterator_narrowing,
            "new_iterator_narrowing": new_iterator_narrowing,
            "pending_iterator_narrowing": pending_iterator_narrowing,
            "reviewed_iterator_narrowing": reviewed_iterator_narrowing,
            "l0_distribution_leak": l0_leak,
            "l0_skill_distribution_leak": l0_skill_leak,
            "producer_coverage": producer_coverage,
            "all_completion_seam": all_completion_seam,
            "new_completion_seam": new_completion_seam,
            "pending_completion_seam": pending_completion_seam,
            "all_decision_capture": all_decision_capture,
            "new_decision_capture": new_decision_capture,
            "pending_decision_capture": pending_decision_capture,
            "all_unregistered_terminal": all_unregistered_terminal,
            "new_unregistered_terminal": new_unregistered_terminal,
            "pending_unregistered_terminal": pending_unregistered_terminal}


def render_proposal(prop: dict) -> None:
    print("capability scope classification proposal (ms-134 e-4739)")
    scanned = prop.get("scanned", {})
    if prop["ok"]:
        print("  OK: no open gaps — every capability is classified and owned. "
              "Nothing to propose.")
        print(f"      (scanned {scanned.get('verbs', '?')} verbs + "
              f"{scanned.get('skills', '?')} skills. If you expected a gap, "
              f"verify the new capability is on the live surface — a new verb in "
              f"commands.py / a new skills/<name>.md file.)")
        return
    print(f"  {prop['gap_count']} open gap(s). For each, confirm a layer/owner and "
          f"apply the edit (do this via /beacon-scope-classify — AI proposes, you "
          f"confirm, it writes the ledger).")
    print("  scope menu:")
    for lvl, desc in prop["scope_menu"].items():
        print(f"    {lvl} — {desc}")
    print(f"  owner menu (for L3 → a profession): {', '.join(prop['owner_menu'])}")
    for p in prop["proposals"]:
        guess = p["proposed_scope"] or "?"
        if p["proposed_owner"]:
            guess += f"/{p['proposed_owner']}"
        print(f"\n  - [{p['kind']} · {p['gap']} gap] {p['capability']}"
              f"  → guess {guess} ({p['confidence']} confidence)")
        print(f"      why: {p['rationale']}")
        for e in p["edits"]:
            print(f"      edit: {e['file']} :: {e['dict']}[{e['key']!r}] = "
                  f"{e['value_hint']}")
            print(f"            {e['note']}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Beacon capability scope checker")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--propose", action="store_true",
                    help="emit a classification proposal for open gaps (ms-134 "
                         "e-4739); read-only, ALWAYS exits 0 — automation must "
                         "branch on the JSON `ok` field (false=gaps), not $?")
    ap.add_argument("--commands-path", default="", help="override commands.py path")
    args = ap.parse_args()

    if args.propose:
        prop = cl.propose()
        if args.json:
            print(json.dumps(prop, ensure_ascii=False))
        else:
            render_proposal(prop)
        return 0

    result = run(args.commands_path)

    if args.json:
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["ok"] else 1

    cov = result["coverage"]
    scov = result["skill_coverage"]
    print("capability scope checker (ms-134)")
    print(f"  coverage: {sum(cov['by_scope'].values())} verbs classified "
          f"{cov['by_scope']}")
    print(f"  skills:   {sum(scov['by_scope'].values())} skills classified "
          f"{scov['by_scope']}")
    own = result["ownership"]
    sown = result["skill_ownership"]
    print(f"  ownership: verbs {own['by_owner']} / skills {sown['by_owner']}")
    if result["l0_distribution_leak"]:
        print(f"  DISTRIBUTION EXCLUSION VIOLATION ({len(result['l0_distribution_leak'])}) "
              f"— L0 (non-distributed, product-operation) verbs are in the shipped "
              f"dispatch surface (ms-134 e-5062):")
        for v in result["l0_distribution_leak"]:
            print(f"    - {v} [L0] is dispatchable in the public CLI")
        print("    → an L0 capability must not ship: reclassify it (universal "
              "tooling → L1) or move it out of the wheel-packaged dispatch.")
    if result["l0_skill_distribution_leak"]:
        print(f"  DISTRIBUTION EXCLUSION VIOLATION ({len(result['l0_skill_distribution_leak'])}) "
              f"— L0 (non-distributed, product-operation) Skills are in the shipped "
              f"skills/ tree (ms-134 e-5086):")
        for s in result["l0_skill_distribution_leak"]:
            print(f"    - {s} [L0] ships in the bundled skills/ (pyproject package-data)")
        print("    → an L0 Skill must not ship. Decide by what the Skill actually does:")
        print("      · if it is instance-universal (any beacon user, incl. a pipx "
              "install, would run it): reclassify → L1 in _SKILL_SCOPE.")
        print("      · if it is genuinely Beacon-repo-only operation: move it out of "
              "the shipped skills/ tree (a non-packaged dev-tools location).")
    if cov["unclassified"]:
        print(f"  UNCLASSIFIED VERBS ({len(cov['unclassified'])}): "
              f"{', '.join(cov['unclassified'])}")
        print("    → give the new noun a scope in lib/capability_ledger.py "
              "(_NOUN_SCOPE) or a per-verb override.")
    if scov["unclassified"]:
        print(f"  UNCLASSIFIED SKILLS ({len(scov['unclassified'])}): "
              f"{', '.join(scov['unclassified'])}")
        print("    → give the skill a scope in lib/capability_ledger.py "
              "(_SKILL_SCOPE / _SKILL_PREFIX_SCOPE).")
    if own["unowned"]:
        print(f"  UNOWNED L3/L4 VERBS ({len(own['unowned'])}): "
              f"{', '.join(own['unowned'])}")
        print("    → give the L3 noun a profession in _L3_NOUN_PROFESSION "
              "(or the L4 verb a project in _L4_VERB_PROJECT).")
    if sown["unowned"]:
        print(f"  UNOWNED L3/L4 SKILLS ({len(sown['unowned'])}): "
              f"{', '.join(sown['unowned'])}")
        print("    → if the skill matches an existing prefix (e.g. beacon-sales-*): "
              "add its exact name to _SKILL_OWNER. If it introduces a NEW "
              "profession prefix (e.g. beacon-backoffice-*): add a tuple to "
              "_SKILL_OWNER_PREFIX so all future skills under it resolve too.")
    new_viol = result["new_symbol"]
    pending_viol = result["pending_symbol"]
    if new_viol:
        print(f"  INVARIANT VIOLATIONS ({len(new_viol)}):")
        for v in new_viol:
            via = f" (via {v['via']})" if v["via"] else ""
            print(f"    - {v['verb']} [{v['scope']}] calls {v['symbol']}"
                  f"{via} @ {v['file']}:{v['lineno']}")
            print(f"      → {v['advice']}")
    if pending_viol:
        pend_sym = sorted({(v["verb"], v["symbol"]) for v in pending_viol})
        print(f"  pending symbol-reach debt ({len(pend_sym)}, allowlisted — "
              f"remediate then drop from KNOWN_SYMBOL_REACH):")
        for verb, sym in pend_sym:
            print(f"    · {verb} calls {sym}")
    new_coupling = result["new_collection"]
    pending_coupling = result["pending_collection"]
    if new_coupling:
        print(f"  NEW COLLECTION COUPLING ({len(new_coupling)}) — a shared "
              f"capability reads a profession collection directly:")
        for c in new_coupling:
            via = f" (via {c['via']})" if c["via"] else ""
            print(f"    - {c['verb']} [{c['scope']}] reads data['{c['collection']}']"
                  f"{via} @ {c['file']}:{c['lineno']}")
            print(f"      → {c['advice']}")
    if pending_coupling:
        pend_pairs = sorted({(c["verb"], c["collection"]) for c in pending_coupling})
        print(f"  pending collection-coupling debt ({len(pend_pairs)}, "
              f"allowlisted — remediate then drop from KNOWN_COLLECTION_COUPLING):")
        for verb, coll in pend_pairs:
            print(f"    · {verb} reads data['{coll}']")
    reviewed = result["reviewed_collection"]
    if reviewed:
        rev_pairs = sorted({(c["verb"], c["collection"]) for c in reviewed})
        print(f"  reviewed-correct reads ({len(rev_pairs)}, human-confirmed "
              f"correct — data lives only there by design, do NOT remediate):")
        for verb, coll in rev_pairs:
            print(f"    ✓ {verb} reads data['{coll}']")
    new_arm = result["new_arm"]
    pending_arm = result["pending_arm"]
    if new_arm:
        print(f"  NEW ARM COUPLING ({len(new_arm)}) — a shared-frame aggregator "
              f"reads a profession arm name off a Target record directly:")
        for a in new_arm:
            print(f"    - {a['site']} reads tgt['{a['arm']}'] @ "
                  f"{a['file']}:{a['lineno']}")
            print(f"      → {a['advice']}")
    if pending_arm:
        pend_arms = sorted({(a["site"], a["arm"]) for a in pending_arm})
        print(f"  pending arm-coupling debt ({len(pend_arms)}, allowlisted — "
              f"remediate then drop from KNOWN_ARM_REACH):")
        for site, arm in pend_arms:
            print(f"    · {site} reads tgt['{arm}']")
    reviewed_arm = result["reviewed_arm"]
    if reviewed_arm:
        rev_arms = sorted({(a["site"], a["arm"]) for a in reviewed_arm})
        print(f"  reviewed-correct arm reads ({len(rev_arms)}, human-confirmed — an "
              f"L1 record's arm, not a profession Target's, do NOT remediate):")
        for site, arm in rev_arms:
            print(f"    ✓ {site} reads ['{arm}']")
    new_narrow = result["new_iterator_narrowing"]
    pending_narrow = result["pending_iterator_narrowing"]
    if new_narrow:
        print(f"  NEW ITERATOR NARROWING ({len(new_narrow)}) — a shared-frame "
              f"aggregator consumes iter_target_records then narrows by a dev signal:")
        for n in new_narrow:
            print(f"    - {n['module']} narrows by {n['signal_kind']} '{n['token']}' "
                  f"@ {n['file']}:{n['lineno']}")
            print(f"      → {n['advice']}")
    if pending_narrow:
        pend_narr = sorted({(n["module"], n["signal_kind"], n["token"])
                            for n in pending_narrow})
        print(f"  pending iterator-narrowing debt ({len(pend_narr)}, allowlisted — "
              f"remediate then drop from KNOWN_ITERATOR_NARROWING):")
        for mod, signal_kind, token in pend_narr:
            print(f"    · {mod} narrows by {signal_kind} '{token}'")
    reviewed_narrow = result["reviewed_iterator_narrowing"]
    if reviewed_narrow:
        rev_narr = sorted({(n["module"], n["signal_kind"], n["token"])
                           for n in reviewed_narrow})
        print(f"  reviewed-correct narrowing ({len(rev_narr)}, human-confirmed — the "
              f"literal does not narrow Target records, do NOT remediate):")
        for mod, signal_kind, token in rev_narr:
            print(f"    ✓ {mod} '{token}' ({signal_kind}) is not a Target narrowing")
    prod_cov = result["producer_coverage"]
    if prod_cov:
        print(f"  PRODUCER COVERAGE VIOLATION ({len(prod_cov)}) — an L2 completion-"
              f"dimension has no producer and is not declaration-driven:")
        for g in prod_cov:
            print(f"    - {g['dimension']}: no built-in produces it (mode={g['mode']})")
            print(f"      → {g['advice']}")
    new_seam = result["new_completion_seam"]
    pending_seam = result["pending_completion_seam"]
    if new_seam:
        print(f"  NEW COMPLETION-SEAM GAP ({len(new_seam)}) — a terminable target-class's "
              f"completion does not reach a producer (ms-163):")
        for g in new_seam:
            print(f"    - {g['class']} completion does not produce '{g['dimension']}' "
                  f"(terminals: {', '.join(g['terminals'])})")
            print(f"      → {g['advice']}")
    if pending_seam:
        pend = sorted({(g["class"], g["dimension"]) for g in pending_seam})
        print(f"  pending completion-seam gap ({len(pend)}, allowlisted — remediate via "
              f"the generic completion seam then drop from KNOWN_COMPLETION_SEAM_GAP):")
        for kind, dim in pend:
            print(f"    · {kind} completion does not yet produce '{dim}'")
    new_dcap = result["new_decision_capture"]
    pending_dcap = result["pending_decision_capture"]
    if new_dcap:
        print(f"  NEW DECISION-CAPTURE GAP ({len(new_dcap)}) — a judgment-seam decision kind "
              f"produces no decision (配線はあるが silent、ms-166):")
        for g in new_dcap:
            unwired = g.get("unwired") or sorted(g["producers"])
            print(f"    - kind '{g['kind']}': 配線されていない producer "
                  f"{', '.join(unwired)} "
                  f"(宣言されている producer: {', '.join(sorted(g['producers']))})")
            print(f"      → {g['advice']}")
    if pending_dcap:
        print(f"  pending decision-capture gap ({len(pending_dcap)}, allowlisted — wire the "
              f"producer then drop from KNOWN_DECISION_CAPTURE_GAP):")
        for g in pending_dcap:
            print(f"    · kind '{g['kind']}' produces no decision yet")
    new_term = result["new_unregistered_terminal"]
    pending_term = result["pending_unregistered_terminal"]
    if new_term:
        print(f"  NEW UNREGISTERED TERMINAL ({len(new_term)}) — a path reaches a completion "
              f"terminal but is not in COMPLETION_TERMINAL_HANDLERS (ms-166):")
        for g in new_term:
            print(f"    - {g['class']}: '{g['function']}' calls "
                  f"{', '.join(g['primitives'])} (registered: "
                  f"{', '.join(g['registered']) or '—'})")
            print(f"      → {g['advice']}")
    if pending_term:
        print(f"  pending unregistered terminal ({len(pending_term)}, allowlisted — register "
              f"the handler then drop from KNOWN_UNREGISTERED_TERMINAL):")
        for g in pending_term:
            print(f"    · {g['class']}: '{g['function']}' reaches a terminal unregistered")
    if result["ok"]:
        print("  OK: every capability is classified, no profession-shared capability "
              "reaches a profession concrete (no NEW symbol reach / collection coupling / "
              "arm coupling / iterator narrowing), every L2 completion-dimension has a "
              "producer reached by every terminable class (no producer-coverage or "
              "完遂-seam gap), EVERY declared producer of every judgment-seam decision "
              "kind is wired (path-level, not just one-of — ms-166 e-6997) "
              "(no decision-capture gap), and every code path reaching a completion "
              "terminal is accounted for in the台帳 (no unregistered terminal).")
    else:
        print("  → Fix the items above, then re-run "
              "python3 scripts/check-capability-scope.py:")
        print("    · unclassified / reach / narrowing: classify the verb/skill, or route "
              "the shared capability through the occupation abstraction "
              "(occupation.record_target_entry for recording, the work_model target "
              "registry for enumeration).")
        print("    · completion-seam gap (ms-163): wire the class's terminal to call "
              "target_completion.on_target_completion DIRECTLY and add the class to "
              "capability_ledger.COMPLETION_TERMINAL_HANDLERS.")
        print("    · producer-coverage: give the L2 completion-dimension a real producer "
              "(wired at a seam) or mark it declaration-driven in COMPLETION_DIMENSIONS.")
        print("    · decision-capture gap (ms-166): wire a producer that builds/records the "
              "kind's decision and call/register it, or (if the kind names a conversational-"
              "only judgment with no code seam) add it to "
              "capability_ledger.DECISION_CAPTURE_BOUNDARY.")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
