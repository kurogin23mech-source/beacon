#!/usr/bin/env python3
import ast
import os
import pathlib
import sys

LIB = pathlib.Path(__file__).resolve().parent.parent / "lib"

ALLOW = {
    ("commands.py", "cmd_channel_opt_out", ""):
        "a trailing footer ('Lift later with: …'); it describes how to undo, "
        "not that anything was written. Each preceding branch prints its own "
        "accurate already-set / written line.",
    ("commands.py", "cmd_sales_reply_watch_op_ensure", "reply-watch operation:"):
        "reports the operation's resulting state and says 'created' vs 'exists' "
        "explicitly; when nothing changed there was nothing to write and the "
        "line is still true.",
    ("commands.py", "cmd_sales_reply_watch_op_ensure", "  → 自動発火を有効にするには"):
        "a next-step hint about approval, not a claim about the write.",
}


SAVE_PRIMITIVES = ("save_project",)

_RESOLVE_DEPTH = 1


def _own_body(node):
    out = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda,
                              ast.ClassDef)):
            continue
        out.append(child)
        out.extend(_own_body(child))
    return out


def _terminates(stmt) -> bool:
    if isinstance(stmt, (ast.Return, ast.Raise)):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        f = stmt.value.func
        if getattr(f, "attr", None) == "exit" or getattr(f, "id", None) == "exit":
            return True
    if isinstance(stmt, ast.If):
        return bool(stmt.orelse and _block_terminates(stmt.body)
                    and _block_terminates(stmt.orelse))
    return False


def _block_terminates(stmts) -> bool:
    return any(_terminates(s) for s in stmts)


def _is_save_call(node, helpers) -> bool:
    if not isinstance(node, ast.Call):
        return False
    name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
    if name in SAVE_PRIMITIVES:
        return True
    return bool(name and helpers.get(name, (False, False))[0])


def _direct_save(stmt, helpers) -> bool:
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return False
    nodes = [stmt] + _own_body(stmt)
    if any(isinstance(n, (ast.If, ast.Try, ast.For, ast.While, ast.AsyncFor))
           for n in nodes):
        return False
    return any(_is_save_call(n, helpers) for n in nodes)


def _definitely_saves(stmts, helpers) -> bool:
    for s in stmts:
        if _terminates(s):
            return True
        if _direct_save(s, helpers):
            return True
        if isinstance(s, ast.If):
            if not s.orelse:
                continue
            if (_definitely_saves(s.body, helpers)
                    and _definitely_saves(s.orelse, helpers)):
                return True
        elif isinstance(s, ast.Try):
            if s.finalbody and _definitely_saves(s.finalbody, helpers):
                return True
            if (_definitely_saves(s.body, helpers)
                    and s.handlers
                    and all(_definitely_saves(h.body, helpers) for h in s.handlers)
                    and (not s.orelse or _definitely_saves(s.orelse, helpers))):
                return True
        elif isinstance(s, (ast.For, ast.While, ast.AsyncFor)):
            if s.orelse and _definitely_saves(s.orelse, helpers):
                return True
        elif isinstance(s, (ast.With, ast.AsyncWith)):
            if _definitely_saves(s.body, helpers):
                return True
    return False


def _stdout_print_call(node) -> bool:
    if not (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "print"):
        return False
    for kw in node.keywords:
        if kw.arg != "file":
            continue
        v = kw.value
        if isinstance(v, ast.Attribute) and v.attr == "stderr":
            return False
        return True
    return True


def _direct_stdout_prints(stmt, helpers):
    if not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)):
        return []
    call = stmt.value
    if _stdout_print_call(call):
        return [call]
    name = getattr(call.func, "id", None)
    if name and helpers.get(name, (False, False))[1]:
        return [call]
    return []


def _helper_table(tree, depth=_RESOLVE_DEPTH):
    bodies = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            bodies[node.name] = node
    table = {name: (False, False) for name in bodies}
    for _ in range(depth + 1):
        changed = False
        for name, fn in bodies.items():
            saves, prints = table[name]
            for n in _own_body(fn):
                for sub in ast.walk(n):
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                        continue
                    if _is_save_call(sub, table):
                        saves = True
                    if _stdout_print_call(sub):
                        prints = True
                    callee = getattr(getattr(sub, "func", None), "id", None)
                    if callee and callee in table:
                        s2, p2 = table[callee]
                        saves = saves or s2
                        prints = prints or p2
            if (saves, prints) != table[name]:
                table[name] = (saves, prints)
                changed = True
        if not changed:
            break
    return table


def _literal_prefix(node) -> str:
    if not node.args:
        return ""
    a = node.args[0]
    if isinstance(a, ast.Constant) and isinstance(a.value, str):
        return a.value
    if isinstance(a, ast.JoinedStr):
        return "".join(
            v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else "{…}"
            for v in a.values)
    return "(expr)"


def _allowed(filename, fnname, text, used=None) -> bool:
    for key in ALLOW:
        f, fn, prefix = key
        if f == filename and fn == fnname and text.startswith(prefix):
            if used is not None:
                used.add(key)
            return True
    return False


def _scan(stmts, inherited, filename, fnname, hits, helpers, committed=False, used=None):
    pending = [] if committed else list(inherited)
    for s in stmts:
        if _direct_save(s, helpers):
            _report(pending, filename, fnname, hits, used)
            pending = []
            committed = True
            continue
        if isinstance(s, (ast.If, ast.Try, ast.For, ast.While, ast.With,
                          ast.AsyncFor, ast.AsyncWith)):
            for attr in ("body", "orelse", "finalbody"):
                sub = getattr(s, attr, None) or []
                if sub:
                    _scan(sub, pending, filename, fnname, hits, helpers, committed, used)
            for h in getattr(s, "handlers", None) or []:
                _scan(h.body, pending, filename, fnname, hits, helpers, committed, used)
            if _definitely_saves([s], helpers):
                _report(pending, filename, fnname, hits, used)
                pending = []
                committed = True
            continue
        if _terminates(s):
            return
        if not committed:
            pending.extend(_direct_stdout_prints(s, helpers))


def _report(prints, filename, fnname, hits, used=None):
    for p in prints:
        text = _literal_prefix(p)
        if not _allowed(filename, fnname, text, used):
            hits.append((filename, fnname, p.lineno, text))


def _scan_function(fn, filename, hits, helpers, used=None):
    if not _contains_save(fn, helpers):
        return
    leftovers = []
    _scan(fn.body, [], filename, fn.name, hits, helpers, used=used)
    _scan_tail(fn.body, [], filename, fn.name, leftovers, helpers, used=used)
    for h in leftovers:
        if h not in hits:
            hits.append(h)


def _contains_save(fn, helpers) -> bool:
    for n in _own_body(fn):
        for sub in ast.walk(n):
            if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            if _is_save_call(sub, helpers):
                return True
    return False


def _scan_tail(stmts, inherited, filename, fnname, hits, helpers, committed=False, used=None):
    pending = [] if committed else list(inherited)
    for s in stmts:
        if _direct_save(s, helpers):
            pending = []
            committed = True
            continue
        if isinstance(s, (ast.If, ast.Try, ast.For, ast.While, ast.With,
                          ast.AsyncFor, ast.AsyncWith)):
            if _definitely_saves([s], helpers):
                pending = []
                committed = True
            continue
        if _terminates(s):
            return
        if not committed:
            pending.extend(_direct_stdout_prints(s, helpers))
    _report(pending, filename, fnname, hits, used)


def collect(lib_dir: pathlib.Path = LIB, with_stale: bool = False):
    hits = []
    used = set()
    for path in sorted(lib_dir.glob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, OSError):
            hits.append((path.name, "(whole file)", 0, "could not be parsed"))
            continue
        helpers = _helper_table(tree)
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _scan_function(fn, path.name, hits, helpers, used)
    seen, uniq = set(), []
    for h in hits:
        if h not in seen:
            seen.add(h)
            uniq.append(h)
    uniq.sort()
    if not with_stale:
        return uniq
    stale = sorted(
        "lib/{0}:{1}() -> {2!r}".format(f, fn, prefix)
        for (f, fn, prefix) in ALLOW if (f, fn, prefix) not in used)
    return uniq, stale


def main() -> int:
    hits, stale = collect(with_stale=True)
    scanned = len(list(LIB.glob("*.py")))
    if not hits and not stale:
        print("[print-before-save] OK: in lib/*.py, no success line is printed "
              "before its save_project() write ({0} files scanned). Scope is "
              "lib/ + the save_project primitive only — the server stores are "
              "NOT checked.".format(scanned))
        return 0
    if hits:
        print("[print-before-save] a success line is printed BEFORE its write:",
              file=sys.stderr)
        for filename, fnname, lineno, text in hits:
            print(f"  lib/{filename}:{lineno}  {fnname}()  -> {text[:70]!r}",
                  file=sys.stderr)
        print("", file=sys.stderr)
        print("  save_project() exits non-zero when the lost-update guard trips, so a line", file=sys.stderr)
        print("  printed above it reports a write that never happened (ms-160 e-6688).", file=sys.stderr)
        print("  -> move the print BELOW save_project(), or add it to ALLOW in", file=sys.stderr)
        print("     scripts/check-print-before-save.py with the reason it is not a", file=sys.stderr)
        print("     success claim about that write.", file=sys.stderr)
    if stale:
        print("[print-before-save] ALLOW entries that no longer match anything:",
              file=sys.stderr)
        for row in stale:
            print("  " + row, file=sys.stderr)
        print("", file=sys.stderr)
        print("  The ordering they excused is fixed (or the code moved), so the line", file=sys.stderr)
        print("  now only hides the NEXT regression at that same spot.", file=sys.stderr)
        print("  -> delete the entry from ALLOW, or correct it to match where the", file=sys.stderr)
        print("     print actually lives now.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
