#!/usr/bin/env python3
import ast
import collections
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

AMBIENT_ENV = {
    ("*", "BEACON_DEBUG"),
    ("*", "BEACON_SESSION_ID"),
    ("*", "BEACON_SESSION_KIND"),
    ("*", "BEACON_OPERATION_AUTO_EXECUTE"),
    ("*", "BEACON_OPERATION_ENVELOPE_ID"),
    ("doctor", "BEACON_DOCTOR_MIN_VERSION"),
    ("doctor", "BEACON_DOCTOR_SKIP_CLOUD_STATE"),
    ("doctor", "BEACON_DOCTOR_SKIP_MS81"),
    ("doctor", "BEACON_DOCTOR_SKIP_PRINCIPLE_MARKER"),
    ("doctor", "BEACON_DOCTOR_SKIP_SKILL_DRIFT"),
    ("bus_send", "BEACON_QUALGATE_OFF"),
    ("summary", "BEACON_SUPPRESS_DEPRECATION"),
    ("view", "BEACON_VIEW_SKIP_HANDSHAKE"),
    ("view", "BEACON_VIEW_SKIP_STALENESS_CHECK"),
    ("doc_add", "BEACON_TREK_ID"),
    ("doc_update", "BEACON_TREK_ID"),
}


def _is_ambient(verb: str, env: str) -> bool:
    return ("*", env) in AMBIENT_ENV or (verb, env) in AMBIENT_ENV


def _verb_reads(lib_dir: pathlib.Path) -> dict:
    reads = collections.defaultdict(set)
    for path in sorted(lib_dir.glob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, OSError):
            continue
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not fn.name.startswith("cmd_"):
                continue
            for node in ast.walk(fn):
                if (isinstance(node, ast.Call)
                        and getattr(node.func, "attr", None) in ("get", "getenv")
                        and node.args):
                    a = node.args[0]
                    if (isinstance(a, ast.Constant) and isinstance(a.value, str)
                            and a.value.startswith("BEACON_")):
                        reads[fn.name[4:]].add(a.value)
                if (isinstance(node, ast.Subscript)
                        and isinstance(node.slice, ast.Constant)
                        and isinstance(node.slice.value, str)
                        and node.slice.value.startswith("BEACON_")):
                    reads[fn.name[4:]].add(node.slice.value)
    return reads


def _env_keys_of(node) -> set:
    out = set()
    if isinstance(node, ast.Dict):
        for k in node.keys:
            if (isinstance(k, ast.Constant) and isinstance(k.value, str)
                    and k.value.startswith("BEACON_")):
                out.add(k.value)
    return out


def _copy_source(node):
    if (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "dict"
            and len(node.args) == 1 and isinstance(node.args[0], ast.Name)):
        return node.args[0].id
    if isinstance(node, ast.Dict):
        for k, v in zip(node.keys, node.values):
            if k is None and isinstance(v, ast.Name):
                return v.id
    return None


_HEADER_FIELDS = {
    ast.If: ("test",),
    ast.While: ("test",),
    ast.For: ("target", "iter"),
    ast.AsyncFor: ("target", "iter"),
    ast.With: ("items",),
    ast.AsyncWith: ("items",),
    ast.Try: (),
    ast.ExceptHandler: ("type", "name"),
}
if hasattr(ast, "TryStar"):
    _HEADER_FIELDS[ast.TryStar] = ()
if hasattr(ast, "match_case"):
    _HEADER_FIELDS[ast.Match] = ("subject",)
    _HEADER_FIELDS[ast.match_case] = ("guard",)

for _node_type, _fields in _HEADER_FIELDS.items():
    _known = set(getattr(_node_type, "_fields", ()))
    _unknown = [f for f in _fields if f not in _known]
    if _unknown:
        raise AssertionError(
            f"_HEADER_FIELDS[{_node_type.__name__}] が持たないフィールドを挙げています: "
            f"{_unknown} (実在するのは {sorted(_known)})。"
            f"綴りを間違えると参照側の getattr が None を返して黙って何も数えなくなり、"
            f"配線されている鍵を『渡していない』と誤判定します")

_NOT_EXECUTED_HERE = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def _walk_executed(node):
    yield node
    if isinstance(node, _NOT_EXECUTED_HERE):
        for field in ("decorator_list", "bases", "keywords", "args", "returns"):
            value = getattr(node, field, None)
            items = value if isinstance(value, list) else [value]
            for item in items:
                if isinstance(item, ast.AST):
                    yield from _walk_executed(item)
        return
    for child in ast.iter_child_nodes(node):
        yield from _walk_executed(child)


class _ReachingPath:
    def __init__(self, fn):
        self._fn = fn
        self._parent = {}
        self._slot = {}
        for node in ast.walk(fn):
            for _field, value in ast.iter_fields(node):
                items = value if isinstance(value, list) else [value]
                for i, item in enumerate(items):
                    if not isinstance(item, ast.AST):
                        continue
                    self._parent[item] = node
                    if isinstance(item, ast.stmt) and isinstance(value, list):
                        self._slot[item] = (value, i)

    def _enclosing_stmt(self, node):
        cur = node
        while cur is not None and not (isinstance(cur, ast.stmt) and cur in self._slot):
            cur = self._parent.get(cur)
        return cur

    def stmts_reaching(self, call):
        st = self._enclosing_stmt(call)
        if st is None:
            return []
        chain = []
        cur = st
        while cur is not None:
            chain.append(cur)
            parent = self._parent.get(cur)
            cur = self._enclosing_stmt(parent) if parent is not None else None
            if cur is not None and cur in chain:
                break
        out = []
        for depth, stmt in enumerate(chain):
            lst, idx = self._slot[stmt]
            for before in lst[:idx]:
                out.extend(_walk_executed(before))
            if depth == 0:
                out.extend(_walk_executed(stmt))
            else:
                for field in _HEADER_FIELDS.get(type(stmt), ()):
                    value = getattr(stmt, field, None)
                    items = value if isinstance(value, list) else [value]
                    for item in items:
                        if isinstance(item, ast.AST):
                            out.extend(_walk_executed(item))
        return out


def _locals_along(nodes):
    locals_: dict = collections.defaultdict(set)
    copies: list = []

    def _record(tgt, value):
        keys = _env_keys_of(value)
        if isinstance(tgt, ast.Name):
            if keys:
                locals_[tgt.id] |= keys
            src = _copy_source(value)
            if src:
                copies.append((tgt.id, src))
        if (isinstance(tgt, ast.Subscript)
                and isinstance(tgt.value, ast.Name)
                and isinstance(tgt.slice, ast.Constant)
                and isinstance(tgt.slice.value, str)
                and tgt.slice.value.startswith("BEACON_")):
            locals_[tgt.value.id].add(tgt.slice.value)

    for node in nodes:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                _record(tgt, node.value)
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            _record(node.target, node.value)
        elif isinstance(node, ast.NamedExpr):
            _record(node.target, node.value)
        if (isinstance(node, ast.Call)
                and getattr(node.func, "attr", None) == "update"
                and isinstance(getattr(node.func, "value", None), ast.Name)
                and node.args):
            locals_[node.func.value.id] |= _env_keys_of(node.args[0])

    for _ in range(len(copies) + 1):
        changed = False
        for dest, src in copies:
            if locals_.get(src) and not locals_[src] <= locals_[dest]:
                locals_[dest] |= locals_[src]
                changed = True
        if not changed:
            break
    return locals_


def _python_sets(dispatch_path: pathlib.Path):
    tree = ast.parse(dispatch_path.read_text(encoding="utf-8"))
    sets = collections.defaultdict(set)
    verbs = set()
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        reach = _ReachingPath(fn)

        for node in ast.walk(fn):
            if not (isinstance(node, ast.Call)
                    and getattr(node.func, "id", None) == "_run_commands_py"
                    and len(node.args) >= 2):
                continue
            v = node.args[1]
            if not (isinstance(v, ast.Constant) and isinstance(v.value, str)):
                continue
            verb = v.value
            verbs.add(verb)
            passed = set()
            env_arg = node.args[2] if len(node.args) >= 3 else None
            for kw in node.keywords:
                if kw.arg == "env":
                    env_arg = kw.value
            locals_ = _locals_along(reach.stmts_reaching(node))
            if isinstance(env_arg, ast.Dict):
                passed |= _env_keys_of(env_arg)
            elif isinstance(env_arg, ast.Name):
                passed |= locals_.get(env_arg.id, set())
            elif env_arg is not None:
                passed |= set().union(*locals_.values()) if locals_ else set()
            sets[verb] |= passed
    return sets, verbs


_DISPATCH_RE = re.compile(r'\$COMMANDS_PY"?\s+([a-z0-9_]+)')
_ASSIGN_RE = re.compile(r'\b(BEACON_[A-Z0-9_]+)=')
_BASH_LOOKBACK = 60


def _quote_spans(line: str):
    spans, quote, start, i = [], None, 0, 0
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == quote:
                spans.append((start, i))
                quote = None
        elif ch in "'\"":
            quote, start = ch, i
        elif ch == "#":
            return spans, i
        i += 1
    if quote:
        spans.append((start, len(line)))
    return spans, len(line)


def _bash_assignments(line: str) -> set:
    spans, comment_at = _quote_spans(line)
    out = set()
    for m in _ASSIGN_RE.finditer(line):
        pos = m.start(1)
        if pos >= comment_at:
            continue
        if any(a < pos < b for a, b in spans):
            continue
        out.add(m.group(1))
    return out


def _bash_sets(bin_path: pathlib.Path, lib_dir: pathlib.Path):
    sets = collections.defaultdict(set)
    verbs = set()
    for src in [bin_path] + sorted(lib_dir.glob("*.sh")):
        try:
            lines = src.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        assigns = [_bash_assignments(l) for l in lines]
        for i, line in enumerate(lines):
            _, comment_at = _quote_spans(line)
            m = _DISPATCH_RE.search(line[:comment_at])
            if not m:
                continue
            verb = m.group(1)
            verbs.add(verb)
            lo = max(0, i - _BASH_LOOKBACK)
            for j in range(lo, i + 1):
                sets[verb] |= assigns[j]
    return sets, verbs


def collect(root: pathlib.Path = ROOT, exclude=None) -> list:
    if exclude is None:
        exclude = KNOWN_GAPS
    reads = _verb_reads(root / "lib")
    py_sets, py_verbs = _python_sets(root / "beacon_cli" / "dispatch.py")
    sh_sets, sh_verbs = _bash_sets(root / "bin" / "beacon", root / "bin" / "lib")

    out = []
    for verb in sorted(reads):
        for env in sorted(e for e in reads[verb] if not _is_ambient(verb, e)):
            if verb in sh_verbs and env not in sh_sets.get(verb, set()):
                out.append((verb, env, "bash"))
            if verb in py_verbs and env not in py_sets.get(verb, set()):
                out.append((verb, env, "python"))
    return [row for row in out if row not in exclude]


def main() -> int:
    rows = collect()
    raw = set(_collect_raw())
    stale = sorted(g for g in KNOWN_GAPS if g not in raw)
    if not rows and not stale:
        print("[cli-env-parity] OK: no NEW (verb, env, frontend) gap outside "
              "the recorded backlog ({0} rows). Method: per-reaching-path def-use on "
              "the Python side, per-file comment/quote-aware scan on the bash "
              "side — both err toward reporting less, so this is 'nothing new "
              "was detected', not 'every mapping is proven'."
              .format(len(KNOWN_GAPS)))
        return 0
    if rows:
        print("[cli-env-parity] a verb reads an env its frontend never passes:",
              file=sys.stderr)
        for verb, env, front in rows:
            print(f"  {verb}: {env}  (not set by the {front} frontend)",
                  file=sys.stderr)
        print("", file=sys.stderr)
        print("  The flag parses but its value never reaches the implementation,", file=sys.stderr)
        print("  or the flag does not exist on that frontend at all. Name parity", file=sys.stderr)
        print("  (check-cli-help-drift.py) cannot see this — an absent flag is not", file=sys.stderr)
        print("  'unequal'. See ms-160 e-6674.", file=sys.stderr)
        print("  -> wire the flag → env mapping on that frontend, or add the row to", file=sys.stderr)
        print("     AMBIENT_ENV if the value is genuinely not a frontend's to pass.", file=sys.stderr)
    if stale:
        print("[cli-env-parity] KNOWN_GAPS rows that are no longer gaps:", file=sys.stderr)
        for verb, env, front in stale:
            print(f"  {verb}: {env} ({front})", file=sys.stderr)
        print("  -> delete them; a fixed gap left in the list exempts the next "
              "regression at the same spot.", file=sys.stderr)
    return 1


def _collect_raw() -> list:
    return collect(exclude=set())


KNOWN_GAPS: dict = {
    ("account_add", "BEACON_ACCOUNT_ASSIGNEE", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("account_contact", "BEACON_CONTACT_PHONE", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("account_list", "BEACON_AS_PROJECT", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("account_list", "BEACON_LINKED", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("bus_directory", "BEACON_DIR_CWD_ONLY", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("bus_send", "BEACON_BUS_ALLOW_DUPLICATE", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("bus_send", "BEACON_BUS_CLIENT_EVENT_ID", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("bus_send", "BEACON_BUS_CONTEXT", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("bus_send", "BEACON_BUS_DEDUP_WINDOW_SEC", "bash"):
        "両フロント未配線 — 旗が存在しない。内部用か未実装かは個別判定が要る",
    ("bus_send", "BEACON_BUS_DEDUP_WINDOW_SEC", "python"):
        "両フロント未配線 — 旗が存在しない。内部用か未実装かは個別判定が要る",
    ("bus_send", "BEACON_BUS_IS_RETRY", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("bus_send", "BEACON_BUS_RATIONALE", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("cloud_check_project", "BEACON_CLOUD_PROJECT_ID", "bash"):
        "両フロント未配線 — 旗が存在しない。内部用か未実装かは個別判定が要る",
    ("cloud_check_project", "BEACON_CLOUD_PROJECT_ID", "python"):
        "両フロント未配線 — 旗が存在しない。内部用か未実装かは個別判定が要る",
    ("cloud_list", "BEACON_JSON", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("deploy_list", "BEACON_BACKEND", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("deploy_record", "BEACON_BACKEND", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("deploy_record", "BEACON_JSON", "bash"):
        "bash 未配線 / python は渡す — bash 側の取りこぼし",
    ("deploy_record", "BEACON_VERSION", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("deploy_rollback", "BEACON_REGION", "bash"):
        "両フロント未配線 — 旗が存在しない。内部用か未実装かは個別判定が要る",
    ("doc_add", "BEACON_ACCOUNT", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("doc_add", "BEACON_FORCE", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("doc_add", "BEACON_OPPORTUNITY", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("doc_delete", "BEACON_REASON", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("doc_list", "BEACON_ACCOUNT", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("doc_list", "BEACON_INCLUDE_TRASHED", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("doc_list", "BEACON_OPPORTUNITY", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("doc_update", "BEACON_ACCOUNT", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("doc_update", "BEACON_MS_SET", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("doc_update", "BEACON_OPPORTUNITY", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("doc_update", "BEACON_OP_SET", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("issue_sync", "BEACON_JSON", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("log", "BEACON_RESOLVES_SET", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("log_finalize", "BEACON_RESOLVES_SET", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("member_role", "BEACON_JSON", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("opportunity_add", "BEACON_OPP_ASSIGNEE", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("opportunity_list", "BEACON_ALL", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("pr_create", "BEACON_GH_ARGS", "bash"):
        "両フロント未配線 — 旗が存在しない。内部用か未実装かは個別判定が要る",
    ("pr_create", "BEACON_GH_ARGS", "python"):
        "両フロント未配線 — 旗が存在しない。内部用か未実装かは個別判定が要る",
    ("push_record", "BEACON_VERSION", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("rollback", "BEACON_ROLLBACK_CWD", "bash"):
        "両フロント未配線 — 旗が存在しない。内部用か未実装かは個別判定が要る",
    ("rollback", "BEACON_ROLLBACK_CWD", "python"):
        "両フロント未配線 — 旗が存在しない。内部用か未実装かは個別判定が要る",
    ("rollback", "BEACON_ROLLBACK_NO_RECORD", "bash"):
        "bash 未配線 / python は渡す — bash 側の取りこぼし",
    ("run_record", "BEACON_JSON", "bash"):
        "両フロント未配線 — 旗が存在しない。内部用か未実装かは個別判定が要る",
    ("sales_gmail_permalink", "BEACON_MSGID", "bash"):
        "両フロント未配線 — 旗が存在しない。内部用か未実装かは個別判定が要る",
    ("sales_gmail_permalink", "BEACON_MSGID", "python"):
        "両フロント未配線 — 旗が存在しない。内部用か未実装かは個別判定が要る",
    ("search", "BEACON_ACTOR", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("search", "BEACON_CLAIMANT", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("search", "BEACON_INCLUDE_BUS_DM", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("search", "BEACON_INCLUDE_SESSION_LOGS", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("search", "BEACON_INCLUDE_TREK", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("search", "BEACON_SOURCE", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("skill_install", "BEACON_SETTINGS_PATH", "bash"):
        "bash 未配線 / python は渡す — bash 側の取りこぼし",
    ("sync", "BEACON_MS_ID", "bash"):
        "両フロント未配線 — 旗が存在しない。内部用か未実装かは個別判定が要る",
    ("sync", "BEACON_MS_ID", "python"):
        "両フロント未配線 — 旗が存在しない。内部用か未実装かは個別判定が要る",
    ("task_cancel", "BEACON_JSON", "bash"):
        "bash 未配線 / python は渡す — bash 側の取りこぼし",
    ("push_record", "BEACON_JSON", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("deploy_record", "BEACON_JSON", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
    ("doc_add", "BEACON_TARGET", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない。"
        "ms-185 e-7071 で beacon-session-end Skill の記述を実測した際に人が見つけた"
        "のと同じギャップで、この scoping 修正で初めて機械が捕まえた",
    ("opportunity_add", "BEACON_OPP_DESCRIPTION", "python"):
        "python 未配線 / bash は渡す — 二重フロント drift。Windows・pipx から使えない",
}

if __name__ == "__main__":
    sys.exit(main())
