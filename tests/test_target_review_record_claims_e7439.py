import ast
import pathlib

LIB = pathlib.Path(__file__).resolve().parents[1] / "lib"

_TARGET_REVIEW_DUE_NAMES = {
    "_target_review_due_has_binding",
    "_target_review_due_state",
    "_remove_binding_from_target_review_due",
}

_EXPECTED_READERS = {
    ("commands.py", "cmd_review_skip"),
    ("commands.py", "_emit_review_done_for_target"),
}


def _readers():
    found = set()
    for path in sorted(LIB.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            used = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
            used |= {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}
            if used & _TARGET_REVIEW_DUE_NAMES:
                found.add((path.name, node.name))
    return found


def test_only_review_bookkeeping_reads_the_target_review_due_mark():
    actual = _readers()
    assert actual == _EXPECTED_READERS, (
        "target の review-due 印の読み手が変わりました。\n"
        f"  想定: {sorted(_EXPECTED_READERS)}\n"
        f"  実際: {sorted(actual)}\n"
        "完了 / 承認の経路が読むようになったなら、"
        "`_emit_review_done_for_target` が印字する『完了 / 承認は この記録を"
        "読みません』と docstring の『関門ではない』を実態に合わせて直してください "
        "(ms-119 e-7439: 機構が効き目を過大に名乗る形に戻さない)。")


def test_completion_and_approval_paths_are_not_among_the_readers():
    reader_names = {fn for _, fn in _readers()}
    for gate in ("cmd_target_approve", "target_transition_approval_approve",
                 "cmd_milestone_done"):
        assert gate not in reader_names, (
            f"{gate} が target の review-due を読むようになりました。"
            "文面 (助言としての記録) が偽になるので、両方を直してください。")


def test_the_single_sentence_reaches_the_rendered_help():
    import subprocess
    import sys as _sys
    _sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "lib"))
    from commands_shared import TARGET_REVIEW_RECORD_EFFECT
    beacon = pathlib.Path(__file__).resolve().parents[1] / "bin" / "beacon"
    proc = subprocess.run([str(beacon), "review", "done", "--help"],
                          capture_output=True, text=True,
                          cwd=str(pathlib.Path(__file__).resolve().parents[1]))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert TARGET_REVIEW_RECORD_EFFECT in proc.stdout, (
        "help が唯一の文を参照していません (片面だけ直した形に戻っています)。\n"
        f"期待する文: {TARGET_REVIEW_RECORD_EFFECT}\n"
        f"実際の help:\n{proc.stdout}")


def test_the_single_sentence_reaches_the_runtime_print(monkeypatch, capsys):
    import sys as _sys
    _sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "lib"))
    import commands
    from commands_shared import TARGET_REVIEW_RECORD_EFFECT
    monkeypatch.setattr(commands, "_target_review_due_state",
                        lambda *a, **k: "owed")
    monkeypatch.setattr(commands, "_remove_binding_from_target_review_due",
                        lambda *a, **k: True)
    monkeypatch.setattr(commands, "_record_review_adjudication_decision",
                        lambda *a, **k: None)
    monkeypatch.setattr(commands, "record_review_done_across_worktrees",
                        lambda *a, **k: commands.RECORDED_CWD_ONLY)
    commands._emit_review_done_for_target(
        "philosophy", "ms-9", adj_summary="", adjudications=[],
        no_findings=True)
    out = capsys.readouterr().out
    assert TARGET_REVIEW_RECORD_EFFECT in out, out


def test_the_single_sentence_reaches_the_readme_table():
    import sys as _sys
    _sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "lib"))
    from commands_shared import TARGET_REVIEW_RECORD_EFFECT
    readme = (pathlib.Path(__file__).resolve().parents[1] / "README.md"
              ).read_text(encoding="utf-8")
    assert TARGET_REVIEW_RECORD_EFFECT in readme, (
        "README の CLI 表が唯一の文を運んでいません。`review done --target` の "
        "効き目を述べる面は 3 つ (実行時 print / --help / README) あり、"
        "2 面だけ直すと新しい不一致が生まれます (ms-119 e-7439 2 周目の指摘)。\n"
        f"期待する文: {TARGET_REVIEW_RECORD_EFFECT}")


def _bash_flags_for_review_context():
    import re
    src = (pathlib.Path(__file__).resolve().parents[1] / "bin" / "lib"
           / "cmd_review.sh").read_text(encoding="utf-8")
    body = src[src.index("cmd_review_context()"):]
    return set(re.findall(r'^\s*(--[a-z-]+)\)', body, re.M))


def test_review_context_help_advertises_exactly_the_flags_it_accepts():
    import re
    import sys as _sys
    _sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "lib"))
    import commands
    entries = [e for e in commands._help_registry()
               if e.get("command", "").startswith("beacon review context")]
    assert len(entries) == 1, entries
    advertised_text = entries[0]["command"] + " " + " ".join(entries[0].get("flags") or [])
    advertised = set(re.findall(r"--[a-z][a-z-]*", advertised_text))
    accepted = _bash_flags_for_review_context()
    assert advertised == accepted, (
        "`beacon review context` の help と bash arm で旗が食い違っています。\n"
        f"  受け取るのに help に無い: {sorted(accepted - advertised)}\n"
        f"  help に在るのに受け取らない: {sorted(advertised - accepted)}\n"
        "前者は『この旗は無い』と誤解させ (ms-119 e-7439 2 周目)、後者は案内どおり"
        "打つと落ちます。どちらも案内と実装のズレです。")
