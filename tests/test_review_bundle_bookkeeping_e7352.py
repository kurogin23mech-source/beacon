from __future__ import annotations

import ast
import glob
import os
import inspect

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

import commands
import review_spine as rs


def _section(path_a, path_b=None, body="@@ -1 +1 @@\n-old\n+new\n"):
    b = path_b or path_a
    return (f"diff --git a/{path_a} b/{b}\n"
            f"--- a/{path_a}\n"
            f"+++ b/{b}\n"
            f"{body}")


CODE = _section("engine/run.py")
LEDGER = _section(".beacon/project.json", body='@@ -1 +1 @@\n-{"summary": "前回の経緯"}\n+{"summary": "今回の経緯"}\n')
CHANGELOG = _section(".beacon/changelog.jsonl")


def test_bookkeeping_sections_are_dropped():
    filtered, dropped = rs.strip_bookkeeping_from_diff(CODE + LEDGER + CHANGELOG)
    assert "engine/run.py" in filtered
    assert ".beacon/" not in filtered
    assert [p for p, _ in dropped] == [".beacon/project.json",
                                       ".beacon/changelog.jsonl"]


def test_reviewable_diff_is_untouched():
    filtered, dropped = rs.strip_bookkeeping_from_diff(CODE)
    assert filtered == CODE and dropped == []


def test_empty_and_headerless_input_survive():
    assert rs.strip_bookkeeping_from_diff("") == ("", [])
    assert rs.strip_bookkeeping_from_diff("no diff here\n") == ("no diff here\n", [])


def test_rename_drops_on_either_side():
    into = _section("notes.md", ".beacon/notes.md", body="@@ -0,0 +1 @@\n+x\n")
    out_of = _section(".beacon/notes.md", "notes.md", body="@@ -1 +0,0 @@\n-x\n")
    for d in (into, out_of):
        filtered, dropped = rs.strip_bookkeeping_from_diff(CODE + d)
        assert len(dropped) == 1, d
        assert ".beacon/" not in filtered


def test_path_with_spaces_is_classified_by_file_headers():
    d = _section(".beacon/my notes.json")
    filtered, dropped = rs.strip_bookkeeping_from_diff(d)
    assert [p for p, _ in dropped] == [".beacon/my notes.json"]
    assert filtered.strip() == ""


def test_preamble_before_first_section_is_kept():
    filtered, _ = rs.strip_bookkeeping_from_diff("Merge preamble\n" + LEDGER)
    assert filtered == "Merge preamble\n"


def test_drop_is_disclosed_with_what_and_how_much():
    _, dropped = rs.strip_bookkeeping_from_diff(CODE + LEDGER)
    gap = rs.bookkeeping_drop_gap(dropped)
    assert ".beacon/project.json" in gap
    assert "字" in gap
    assert "判定に入っていません" in gap


def test_no_disclosure_when_nothing_dropped():
    assert rs.bookkeeping_drop_gap([]) == ""


def test_many_drops_are_summarised_not_truncated_silently():
    dropped = [(f".beacon/f{i}.json", 10) for i in range(8)]
    gap = rs.bookkeeping_drop_gap(dropped)
    assert "8 ファイル" in gap and "ほか 3 ファイル" in gap


def test_both_collectors_go_through_the_chokepoint():
    for fn in (commands._collect_change_diff,
               commands._collect_whole_target_artifact):
        src = inspect.getsource(fn)
        assert _CHOKEPOINT in src, fn.__name__
        assert "strip_bookkeeping_from_diff" not in src, (
            f"{fn.__name__} が自前で落としている。落とすのは {_CHOKEPOINT} の 1 箇所だけ")
    choke = inspect.getsource(commands._run_diff_command)
    assert "strip_bookkeeping_from_diff" in choke
    assert "bookkeeping_drop_gap" in inspect.getsource(commands._collect_change_diff)
    assert "bookkeeping_drop_gap" in inspect.getsource(
        commands._collect_whole_target_artifact)


_CHOKEPOINT = "_run_diff_command"

_PATCH_FLAGS = {"-p", "-u", "--patch", "-U", "--unified"}
_NAMES_ONLY_FLAGS = {"--name-only", "--name-status", "--stat", "--numstat",
                     "--shortstat", "--dirstat", "--summary"}
_DIFF_CAPABLE_GH = {("pr", "diff")}

_GENERIC_RUNNERS = {"_git_ok"}

_SUBPROCESS_APIS = {"run", "check_output", "check_call", "call", "Popen",
                    "popen", "getoutput", "getstatusoutput",
                    "system", "posix_spawn", "posix_spawnp",
                    "spawnl", "spawnv", "spawnlp", "spawnvp"}

_RUNNER_MODULES = {"subprocess", "os"}


def _runner_bindings(tree):
    module_aliases = {}
    bare_names = {}
    alias_attrs = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name in _RUNNER_MODULES:
                    module_aliases[a.asname or a.name] = a.name
        elif isinstance(node, ast.ImportFrom):
            if node.module not in _RUNNER_MODULES or node.level:
                continue
            for a in node.names:
                if a.name in _SUBPROCESS_APIS:
                    bare_names[a.asname or a.name] = (node.module, a.name)
    assigns = [n for n in ast.walk(tree) if isinstance(n, ast.Assign)]
    changed = True
    while changed:
        changed = False
        for node in assigns:
            val = node.value
            for tgt in node.targets:
                if isinstance(val, ast.Name) and val.id in module_aliases:
                    if isinstance(tgt, ast.Name) and tgt.id not in module_aliases:
                        module_aliases[tgt.id] = module_aliases[val.id]
                        changed = True
                    elif isinstance(tgt, ast.Attribute) and tgt.attr not in alias_attrs:
                        alias_attrs.add(tgt.attr)
                        changed = True
                elif (isinstance(val, ast.Attribute)
                      and isinstance(val.value, ast.Name)
                      and val.value.id in module_aliases
                      and val.attr in _SUBPROCESS_APIS
                      and isinstance(tgt, ast.Name)
                      and tgt.id not in bare_names):
                    bare_names[tgt.id] = (module_aliases[val.value.id], val.attr)
                    changed = True
                elif (isinstance(val, ast.Name) and val.id in bare_names
                      and isinstance(tgt, ast.Name) and tgt.id not in bare_names):
                    bare_names[tgt.id] = bare_names[val.id]
                    changed = True
    return module_aliases, bare_names, alias_attrs


def _argv_tokens(node):
    if not isinstance(node, ast.List):
        return [], True
    toks = []
    for e in node.elts:
        toks.append(e.value if isinstance(e, ast.Constant)
                    and isinstance(e.value, str) else None)
    return toks, False


def _git_subcommand(tokens):
    i = 1
    while i < len(tokens):
        t = tokens[i]
        if t is None:
            return None
        if t == "-C" or t == "-c":
            i += 2
            continue
        if t.startswith("--git-dir") or t.startswith("--work-tree"):
            i += 1
            continue
        if t.startswith("-"):
            i += 1
            continue
        return t
    return None


_DIFF_CAPABLE_GIT = {"diff", "show", "log", "format-patch", "range-diff",
                     "whatchanged", "diff-tree", "diff-index", "diff-files",
                     "cherry", "apply"}


def _is_provably_non_diff(tokens, opaque, mutated=False):
    if opaque:
        return False
    if not tokens:
        return True
    if tokens[0] is None:
        return True
    if tokens[0] not in ("git", "gh"):
        return True
    sub = _git_subcommand(tokens)
    if sub is None:
        return False
    if tokens[0] == "gh":
        verbs = [t for t in tokens[1:] if t and not t.startswith("-")][:2]
        return tuple(verbs) not in _DIFF_CAPABLE_GH
    if sub not in _DIFF_CAPABLE_GIT:
        return True
    if mutated:
        return False
    if any(f in tokens for f in _NAMES_ONLY_FLAGS):
        return True
    if sub == "format-patch":
        return False
    if any(t is None for t in tokens):
        return False
    if sub == "log":
        return not any(t in _PATCH_FLAGS or t.startswith("-U") for t in tokens)
    return False


def _enclosing_function(parents, node):
    f = node
    while f in parents:
        f = parents[f]
        if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return f.name
    return "<module>"


def _list_assignments(fn):
    out = {}
    for node in ast.walk(fn):
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.List):
            continue
        for tgt in node.targets:
            if isinstance(tgt, ast.Name):
                out.setdefault(tgt.id, []).append(_argv_tokens(node.value)[0])
    return out


def _mutated_names(fn):
    names = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("append", "extend", "insert", "__iadd__")
                and isinstance(node.func.value, ast.Name)):
            names.add(node.func.value.id)
    return names


def _invocation_sites(tree):
    module_aliases, bare_names, alias_attrs = _runner_bindings(tree)
    parents = {}
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            parents[c] = n
    fn_nodes = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fn_nodes[n.name] = n
    sites = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        if (isinstance(node.func, ast.Attribute)
                and node.func.attr in _SUBPROCESS_APIS):
            recv = node.func.value
            is_run = ((isinstance(recv, ast.Name) and recv.id in module_aliases)
                      or (isinstance(recv, ast.Attribute)
                          and recv.attr in alias_attrs))
        elif isinstance(node.func, ast.Name) and node.func.id in bare_names:
            is_run = True
        else:
            is_run = False
        is_runner = isinstance(node.func, ast.Name) and node.func.id in _GENERIC_RUNNERS
        if not (is_run or is_runner):
            continue
        fname = _enclosing_function(parents, node)
        if is_run and fname in _GENERIC_RUNNERS:
            continue
        arg = node.args[0]
        if isinstance(arg, ast.Name) and fname in fn_nodes:
            assigns = _list_assignments(fn_nodes[fname])
            resolved = assigns.get(arg.id)
            mutated = arg.id in _mutated_names(fn_nodes[fname])
            if resolved and all(toks for toks in resolved):
                for toks in resolved:
                    sites.append((fname, toks, False, mutated))
                continue
        toks, opaque = _argv_tokens(arg)
        sites.append((fname, toks, opaque, False))
    return sites


def test_strip_is_called_in_exactly_one_place_and_it_is_the_chokepoint():
    hits = []
    for path in sorted(glob.glob(os.path.join(REPO_ROOT, "lib", "*.py"))):
        tree = ast.parse(open(path, encoding="utf-8").read())
        parents = {}
        for n in ast.walk(tree):
            for c in ast.iter_child_nodes(n):
                parents[c] = n
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and
                    isinstance(node.func, ast.Attribute) and
                    node.func.attr == "strip_bookkeeping_from_diff"):
                hits.append((os.path.basename(path),
                             _enclosing_function(parents, node)))
    assert hits, "落とす処理の呼び出しが 1 つも無い = 誰も落としていない"
    assert len(hits) == 1, f"落とす箇所が増えている: {hits}。唯一の口に寄せる"
    assert hits[0][1] == _CHOKEPOINT, f"落としているのが唯一の口の外: {hits[0]}"


def test_no_diff_can_be_obtained_outside_the_chokepoint():
    tree = ast.parse(inspect.getsource(commands))
    sites = _invocation_sites(tree)
    assert sites, "git/gh の起動が 1 つも見つからない = 述語が壊れている"
    offenders = [
        (fn, " ".join(str(t) for t in toks[:5]) or "(argv を確かめられない)")
        for fn, toks, opaque, mut in sites
        if fn != _CHOKEPOINT and not _is_provably_non_diff(toks, opaque, mut)
    ]
    assert not offenders, (
        f"唯一の口 ({_CHOKEPOINT}) の外で差分を採りうる箇所: {offenders}。"
        f"差分が要るなら {_CHOKEPOINT} を通す (そこで作業記録が落ちる)")


def _fake_run(stdout):
    class _P:
        returncode = 0
        stderr = ""
    p = _P()
    p.stdout = stdout
    return lambda *a, **k: p


def test_bookkeeping_only_pr_stops_instead_of_emitting_an_empty_artifact(monkeypatch):
    monkeypatch.setattr(commands.subprocess, "run", _fake_run(LEDGER))
    gaps = []
    with pytest.raises(SystemExit):
        commands._collect_change_diff(["gh", "pr", "diff", "6"], "o/r#6", gaps,
                                      empty_is_error=True)


def test_bookkeeping_only_diffref_keeps_the_bundle_but_says_so(monkeypatch):
    monkeypatch.setattr(commands.subprocess, "run", _fake_run(LEDGER))
    gaps = []
    out = commands._collect_change_diff(["git", "diff", "-U25", "a...b"],
                                        "a...b", gaps)
    assert out.strip() == ""
    assert any("作業記録" in g for g in gaps)
    assert any("レビュー対象の変更が" in g for g in gaps)


def test_mixed_diff_passes_through_with_disclosure(monkeypatch):
    monkeypatch.setattr(commands.subprocess, "run", _fake_run(CODE + LEDGER))
    gaps = []
    out = commands._collect_change_diff(["gh", "pr", "diff", "6"], "o/r#6", gaps,
                                        empty_is_error=True)
    assert "engine/run.py" in out and ".beacon/" not in out
    assert len(gaps) == 1 and ".beacon/project.json" in gaps[0]


def _bundle(artifact, gaps=None):
    return rs.assemble_review_context(
        "ax", origin_id="o", origin_content="原典", diff_text="",
        mode="diff", target_ref="o/r#1", gaps=gaps,
        known_judge_types={"ax"}, artifact=artifact)


def test_unstripped_diff_artifact_is_cleaned_at_assembly():
    b = _bundle({"kind": "diff", "ref": "o/r#1", "content": CODE + LEDGER})
    content = b["artifact"]["content"]
    assert "engine/run.py" in content
    assert ".beacon/project.json" not in content
    assert any(".beacon" in g for g in b["gaps"]), b["gaps"]


def test_unstripped_whole_target_artifact_is_cleaned_at_assembly():
    b = _bundle({"kind": "whole-target", "commits": [
        {"hash": "a1", "diff": CODE + LEDGER},
        {"hash": "b2", "diff": LEDGER},
    ]})
    by = {c["hash"]: c for c in b["artifact"]["commits"]}
    assert ".beacon/project.json" not in by["a1"]["diff"]
    assert "engine/run.py" in by["a1"]["diff"]
    assert by["b2"]["diff"].strip() == ""
    assert any(".beacon" in g for g in b["gaps"]), b["gaps"]


def test_assembly_is_idempotent_and_silent_when_nothing_to_drop():
    b = _bundle({"kind": "diff", "ref": "o/r#1", "content": CODE})
    assert b["artifact"]["content"] == CODE
    assert not any(".beacon" in g for g in b["gaps"]), b["gaps"]
    again, dropped = rs.strip_artifact_bookkeeping(b["artifact"])
    assert again["content"] == CODE and dropped == []


def test_surface_snapshot_artifact_is_left_alone():
    art = {"kind": "surface-snapshot", "commands": [{"argv": "beacon --help"}]}
    b = _bundle(art)
    assert b["artifact"] == art


def test_attainment_bundle_is_cleaned_at_assembly():
    b = rs.assemble_attainment_context(
        target_id="ms-T", spec_origin_id="s", spec_content="SPEC",
        criteria={"acceptance": "x"}, target_ref="ms-T",
        diff_text=CODE + LEDGER)
    content = b["artifact"]["content"]
    assert "engine/run.py" in content
    assert ".beacon/project.json" not in content, "目的達成の束に作業記録が残っている"
    assert any(".beacon" in g for g in b["gaps"]), b["gaps"]


def test_attainment_bundle_is_silent_when_nothing_to_drop():
    b = rs.assemble_attainment_context(
        target_id="ms-T", spec_origin_id="s", spec_content="SPEC",
        criteria={"acceptance": "x"}, target_ref="ms-T", diff_text=CODE)
    assert b["artifact"]["content"] == CODE
    assert not any(".beacon" in g for g in b["gaps"]), b["gaps"]


def test_every_judge_bundle_builder_goes_through_the_finishing_gate():
    builders = [n for n in dir(rs)
                if n.startswith("assemble_") and n.endswith("_context")]
    assert len(builders) >= 2, builders
    missing = [n for n in builders
               if "judge_artifact" not in inspect.getsource(getattr(rs, n))]
    assert not missing, (
        f"judge に渡る束を組むのに仕上げ口を通っていない: {missing}。"
        f"judge_artifact を通す (そこで作業記録が落ちる)")


QUOTED_LEDGER = (
    'diff --git "a/.beacon/\\346\\227\\245.json" "b/.beacon/\\346\\227\\245.json"\n'
    '--- "a/.beacon/\\346\\227\\245.json"\n'
    '+++ "b/.beacon/\\346\\227\\245.json"\n'
    '@@ -1 +1 @@\n-{"summary": "前回の経緯"}\n+{"summary": "今回の経緯"}\n'
)


def test_quoted_non_ascii_bookkeeping_path_is_dropped():
    out, dropped = rs.strip_bookkeeping_from_diff(CODE + QUOTED_LEDGER)
    assert "engine/run.py" in out
    assert "前回の経緯" not in out, "非 ASCII 名の作業記録が judge に渡っている"
    assert dropped, "落としたのに記録されていない"
    assert any(".beacon/" in path for path, _ in dropped), dropped


def test_quoted_path_is_decoded_back_to_its_real_name():
    assert rs.unquote_git_path('"a/.beacon/\\346\\227\\245.json"') == "a/.beacon/日.json"
    assert rs.unquote_git_path("a/engine/run.py") == "a/engine/run.py"


def test_quoted_non_ascii_is_also_dropped_at_the_assembly_boundary():
    b = _bundle({"kind": "diff", "ref": "o/r#1", "content": CODE + QUOTED_LEDGER})
    assert "前回の経緯" not in b["artifact"]["content"]
    assert any(".beacon" in g for g in b["gaps"]), b["gaps"]


def test_gh_call_with_diff_as_an_argument_value_is_not_flagged():
    assert _is_provably_non_diff(["gh", "issue", "list", "--label", "diff"], False)
    assert not _is_provably_non_diff(["gh", "pr", "diff", "123"], False)


def _offenders_in(src):
    sites = _invocation_sites(ast.parse(src))
    return [fn for fn, toks, opaque, mut in sites
            if fn != _CHOKEPOINT and not _is_provably_non_diff(toks, opaque, mut)]


def test_aliased_bare_import_of_a_runner_is_examined():
    assert _offenders_in(
        "from subprocess import run as _r\n"
        "def collect(ref):\n"
        "    return _r(['git', 'diff', '-U25', ref]).stdout\n"
    ) == ["collect"]
    assert _offenders_in(
        "def collect(ref):\n"
        "    from subprocess import check_output as _co\n"
        "    return _co(['git', 'diff', '-U25', ref])\n"
    ) == ["collect"]


def test_run_method_on_an_unrelated_object_is_not_flagged():
    assert _offenders_in(
        "import subprocess\n"
        "class Pipeline:\n"
        "    def run(self, payload):\n"
        "        return payload\n"
        "def drive(pipeline, payload):\n"
        "    return pipeline.run(payload)\n"
    ) == []
    assert _offenders_in(
        "import subprocess as sp\n"
        "def collect(ref):\n"
        "    return sp.run(['git', 'diff', ref]).stdout\n"
    ) == ["collect"]


def test_import_of_a_non_running_name_is_not_treated_as_a_runner():
    assert _offenders_in(
        "from subprocess import PIPE\n"
        "def shape(x):\n"
        "    return PIPE(x)\n"
    ) == []


TRICKY_RENAME = (
    "diff --git a/weird b/case.txt b/.beacon/thing.txt\n"
    "similarity index 100%\n"
    "rename from weird b/case.txt\n"
    "rename to .beacon/thing.txt\n"
)
PLAIN_RENAME = (
    "diff --git a/old.txt b/.beacon/moved.txt\n"
    "similarity index 100%\n"
    "rename from old.txt\n"
    "rename to .beacon/moved.txt\n"
)
TRICKY_MODE_ONLY = (
    "diff --git a/weird b/case.txt b/weird b/case.txt\n"
    "old mode 100644\n"
    "new mode 100755\n"
)


def test_headerless_rename_from_a_confusing_name_is_dropped():
    out, dropped = rs.strip_bookkeeping_from_diff(CODE + TRICKY_RENAME)
    assert "engine/run.py" in out
    assert ".beacon/thing.txt" not in out, "作業記録への rename が judge に渡っている"
    assert [p for p, _ in dropped] == [".beacon/thing.txt"], dropped


def test_headerless_rename_paths_are_split_correctly():
    assert rs._diff_section_paths(TRICKY_RENAME.splitlines(keepends=True)) == [
        "weird b/case.txt", ".beacon/thing.txt"]
    assert rs._diff_section_paths(PLAIN_RENAME.splitlines(keepends=True)) == [
        "old.txt", ".beacon/moved.txt"]


def test_headerless_mode_change_keeps_both_sides_on_the_same_path():
    assert rs._diff_section_paths(TRICKY_MODE_ONLY.splitlines(keepends=True)) == [
        "weird b/case.txt", "weird b/case.txt"]
    out, dropped = rs.strip_bookkeeping_from_diff(TRICKY_MODE_ONLY)
    assert out == TRICKY_MODE_ONLY and dropped == []


@pytest.mark.parametrize("src", [
    "import subprocess\n"
    "sp = subprocess\n"
    "def collect(ref):\n"
    "    return sp.run(['git', 'diff', ref]).stdout\n",
    "import subprocess\n"
    "class C:\n"
    "    def __init__(self):\n"
    "        self.p = subprocess\n"
    "def collect(s, ref):\n"
    "    return s.p.run(['git', 'diff', ref]).stdout\n",
    "import subprocess\n"
    "f = subprocess.run\n"
    "def collect(ref):\n"
    "    return f(['git', 'diff', ref]).stdout\n",
    "import subprocess\n"
    "a = subprocess\n"
    "b = a\n"
    "def collect(ref):\n"
    "    return b.check_output(['git', 'diff', ref])\n",
])
def test_rebound_runner_names_are_examined(src):
    assert _offenders_in(src) == ["collect"], src


def test_a_relative_import_named_subprocess_is_not_a_runner():
    assert _offenders_in(
        "from .subprocess import run\n"
        "def drive(payload):\n"
        "    return run(payload)\n"
    ) == []


def test_headerless_copy_reads_copy_lines():
    sec = ("diff --git a/weird b/src.txt b/.beacon/copy.txt\n"
           "similarity index 100%\n"
           "copy from weird b/src.txt\n"
           "copy to .beacon/copy.txt\n")
    assert rs._diff_section_paths(sec.splitlines(keepends=True)) == [
        "weird b/src.txt", ".beacon/copy.txt"]


def test_headerless_quoted_rename_is_unquoted_and_unprefixed():
    sec = ('diff --git "a/caf\\303\\251.txt" "b/.beacon/caf\\303\\251.txt"\n'
           "similarity index 100%\n"
           'rename from "caf\\303\\251.txt"\n'
           'rename to ".beacon/caf\\303\\251.txt"\n')
    assert rs._diff_section_paths(sec.splitlines(keepends=True)) == [
        "café.txt", ".beacon/café.txt"]


def test_headerless_plain_mode_change_strips_the_ab_prefix():
    sec = ("diff --git a/x.py b/x.py\n"
           "old mode 100644\n"
           "new mode 100755\n")
    assert rs._diff_section_paths(sec.splitlines(keepends=True)) == ["x.py", "x.py"]


def test_a_single_side_line_is_not_enough():
    sec = ("diff --git a/old.txt b/.beacon/new.txt\n"
           "rename from old.txt\n")
    assert rs._diff_section_paths(sec.splitlines(keepends=True)) == [
        "old.txt", ".beacon/new.txt"]


def test_undecidable_split_returns_every_candidate():
    sec = "diff --git a/p b/q b/.beacon/r\n"
    got = rs._diff_section_paths([sec])
    assert set(got) == {"p", "q b/.beacon/r", "p b/q", ".beacon/r"}, got


def test_a_line_not_starting_with_a_slash_yields_nothing():
    assert rs._diff_section_paths(["diff --git x b/y b/z\n"]) == []


def test_batch_origin_rejects_non_repo_file_kinds(capsys):
    import commands
    with pytest.raises(SystemExit):
        commands._origin_for_batch_descriptor(
            {"id": "x", "origin": {"kind": "doc"}}, [])
    assert "repo-file" in capsys.readouterr().err


@pytest.mark.parametrize("src", [
    "import os as _os\n"
    "def collect(ref):\n"
    "    return _os.system('git diff ' + ref)\n",
    "from os import system as s\n"
    "def collect(ref):\n"
    "    return s('git diff ' + ref)\n",
    "import subprocess\n"
    "f = subprocess.run\n"
    "g = f\n"
    "def collect(ref):\n"
    "    return g(['git', 'diff', ref]).stdout\n",
])
def test_os_and_chained_runner_names_are_examined(src):
    assert _offenders_in(src) == ["collect"], src


def test_binding_a_non_running_name_is_not_a_runner():
    assert _offenders_in(
        "import subprocess\n"
        "f = subprocess.PIPE\n"
        "def shape(x):\n"
        "    return f(x)\n"
    ) == []
