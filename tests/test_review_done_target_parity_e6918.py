from __future__ import annotations

import ast
import inspect
import io
import json
import os
import re
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))

BEACON = os.path.join(ROOT, "bin", "beacon")


def _project(tmp_path, bindings=("philosophy", "attainment"), target="ms-9"):
    (tmp_path / ".beacon" / "triggers").mkdir(parents=True)
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps({
        "name": "t", "profession": "dev", "next_entry_id": 1,
        "milestones": [{"id": target, "title": "t", "status": "in_progress",
                        "progress": 0, "entries": []}],
    }), encoding="utf-8")
    if bindings is not None:
        (tmp_path / ".beacon" / "triggers"
         / f"review-due-{target}.json").write_text(json.dumps({
             "name": f"review-due-{target}", "kind": "review-due",
             "target_id": target, "bindings": list(bindings), "message": "m",
         }), encoding="utf-8")
    return tmp_path


def _with_adjudication(args: tuple) -> list:
    args = list(args)
    if not args or args[0] != "done":
        return args
    if any(a in ("--no-findings", "--adjudication-summary", "--adjudications")
           for a in args):
        return args
    return args + ["--no-findings"]


def _run(proj, *args):
    return subprocess.run([BEACON, "review", *_with_adjudication(args)],
                          capture_output=True, text=True, cwd=str(proj))


def test_done_clears_a_targets_obligation(tmp_path):
    proj = _project(tmp_path)
    proc = _run(proj, "done", "--type", "philosophy", "--target", "ms-9")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "義務を解消しました" in proc.stdout, proc.stdout


def test_done_clears_only_the_named_type(tmp_path):
    proj = _project(tmp_path, bindings=("philosophy", "attainment"))
    _run(proj, "done", "--type", "philosophy", "--target", "ms-9")
    left = json.loads((proj / ".beacon" / "triggers"
                       / "review-due-ms-9.json").read_text(encoding="utf-8"))
    assert left["bindings"] == ["attainment"], left


@pytest.mark.parametrize("setup,code,needle", [
    ("other-type", 3, "含まれていません"),
    ("absent", 2, "トリガーがありません"),
    ("unreadable", 4, "読めませんでした"),
])
def test_done_distinguishes_why_nothing_was_owed(tmp_path, setup, code, needle):
    if setup == "other-type":
        proj = _project(tmp_path, bindings=("attainment",))
    elif setup == "absent":
        proj = _project(tmp_path, bindings=None)
    else:
        proj = _project(tmp_path, bindings=None)
        (proj / ".beacon" / "triggers" / "review-due-ms-9.json").write_text(
            "not json", encoding="utf-8")
    proc = _run(proj, "done", "--type", "philosophy", "--target", "ms-9")
    assert proc.returncode == code, (proc.returncode, proc.stdout + proc.stderr)
    assert needle in proc.stderr, proc.stderr
    assert "review-due 解消" not in proc.stdout, proc.stdout


def test_a_call_that_cleared_nothing_does_not_poison_the_ledger(tmp_path):
    proj = _project(tmp_path, bindings=("attainment",))
    first = _run(proj, "done", "--type", "philosophy", "--target", "ms-9")
    assert first.returncode == 3, first.stdout + first.stderr
    second = _run(proj, "done", "--type", "philosophy", "--target", "ms-9")
    assert second.returncode == 3, (
        "失敗した呼び出しが台帳を汚し、2 回目が成功扱いになった:\n"
        + second.stdout + second.stderr)


def test_an_idempotent_repeat_stays_exit_zero(tmp_path):
    proj = _project(tmp_path)
    first = _run(proj, "done", "--type", "philosophy", "--target", "ms-9")
    assert first.returncode == 0, first.stdout + first.stderr
    again = _run(proj, "done", "--type", "philosophy", "--target", "ms-9")
    assert again.returncode == 0, again.stdout + again.stderr
    assert "既に記録済み" in again.stdout, again.stdout


def test_done_refuses_repo_with_target(tmp_path):
    proj = _project(tmp_path)
    proc = _run(proj, "done", "--type", "philosophy", "--target", "ms-9",
                "--repo", "o/r")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "--repo は --pr と一緒に" in proc.stderr, proc.stderr


def test_done_refuses_both_pr_and_target(tmp_path):
    proj = _project(tmp_path)
    proc = _run(proj, "done", "--type", "ax", "--pr", "1", "--target", "ms-9")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "同時に指定できません" in proc.stderr, proc.stderr


def test_done_refuses_an_unknown_type_for_a_target(tmp_path):
    proj = _project(tmp_path)
    proc = _run(proj, "done", "--type", "bogus", "--target", "ms-9")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "未知の review type" in proc.stderr, proc.stderr


def test_the_cross_worktree_ledger_covers_targets_too(tmp_path):
    import commands_shared as cs
    proj = _project(tmp_path)
    proc = _run(proj, "done", "--type", "philosophy", "--target", "ms-9")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    name = cs._review_done_marker_name("philosophy", "ms-9", cs.REF_KIND_TARGET)
    assert name == "target-ms-9-philosophy.json", name
    assert "この作業フォルダ限り" not in proc.stderr, (
        "解消した限界をまだ名乗っている:\n" + proc.stderr)


@pytest.mark.parametrize("verb", ["done", "skip", "context"])
def test_a_stray_positional_is_refused_by_every_sibling(tmp_path, verb):
    proj = _project(tmp_path)
    proc = _run(proj, verb, "ms-166")
    assert proc.returncode != 0, f"{verb}: 位置引数を黙って受けた"
    combined = proc.stdout + proc.stderr
    assert "ms-166" in combined, f"{verb}: 何が余分だったか名指ししていない"


def test_the_bare_positional_uses_the_purpose_built_guard(tmp_path):
    proj = _project(tmp_path)
    bare = _run(proj, "done", "ms-166")
    assert bare.returncode != 0, bare.stdout
    assert "unexpected argument 'ms-166'" in bare.stderr, bare.stderr
    assert "looks like a flag" not in bare.stderr, (
        "非 flag の語に「flag のようだ」と事実でない診断を返した:\n" + bare.stderr)
    flagish = _run(proj, "done", "--bogus")
    assert flagish.returncode != 0
    assert ("not a valid flag" in flagish.stderr
            or "looks like a flag" in flagish.stderr), flagish.stderr


def test_the_shared_flag_guard_was_not_widened():
    with open(BEACON, encoding="utf-8") as f:
        src = f.read()
    fn = src[src.index("_guard_positional() {"):]
    fn = fn[:fn.index("\n}") + 2]

    case_lines = [ln.strip() for ln in fn.splitlines()
                  if ln.strip().startswith("case ")]
    assert case_lines == ['case "$1" in'], (
        "共有 helper の分岐対象が加工された値になっている (flag 専用の前提が"
        "崩れる):\n" + "\n".join(case_lines))
    assert "位置引数ですが" not in fn, (
        "共有 helper に非 flag 用の分岐が残っている:\n" + fn)


@pytest.mark.parametrize("verb", ["context", "done", "skip"])
def test_the_family_help_lists_every_sibling(verb):
    proc = subprocess.run([BEACON, "review", "--help"],
                          capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"beacon review {verb}" in proc.stdout, (
        f"review --help に {verb} が載っていない:\n" + proc.stdout)


@pytest.mark.parametrize("verb", ["context", "done", "skip"])
def test_each_sibling_help_explains_itself(verb):
    proc = subprocess.run([BEACON, "review", verb, "--help"],
                          capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    combined = proc.stdout + proc.stderr
    assert "run 'beacon review --help' for usage" not in combined, (
        f"{verb} が親に丸投げしている (案内の行き先に情報が無い形):\n" + combined)
    assert f"beacon review {verb}" in combined, combined


def _registry_flags(sub_verb: str) -> set:
    import commands
    rows = [r for r in commands._help_registry()
            if r["command"].split()[:3] == ["beacon", "review", sub_verb]]
    assert len(rows) == 1, f"registry の {sub_verb} の行が 1 つでない: {len(rows)}"
    out = {f.split()[0] for f in rows[0]["flags"] if f.startswith("--")}
    out |= {t.strip("()[]|,") for t in rows[0]["command"].split()
            if t.lstrip("([|").startswith("--")}
    return {t for t in out if t.startswith("--")}


def _case_pattern_flags(block: str) -> set:
    flags = set()
    for line in block.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        m = re.match(r"^((?:--[A-Za-z0-9-]+\|?)+)\)", stripped)
        if m:
            flags |= {t for t in m.group(1).split("|") if t.startswith("--")}
    return flags


def _bash_accepted_flags(sub_verb: str) -> set:
    with open(BEACON, encoding="utf-8") as f:
        src = f.read()
    start = src.index(f"\n            {sub_verb})")
    head = src.index("\n", start + 1) + 1
    nxt = re.search(r"^            [a-z*][a-z0-9|_*-]*\)", src[head:], re.M)
    arm = src[start + 1: head + nxt.start()] if nxt else src[start + 1:]
    flags = _case_pattern_flags(arm)
    if flags:
        return flags
    m = re.search(r"cmd_review_([a-z_]+)", arm)
    assert m, f"{sub_verb}: 旗も委譲も見つからない:\n" + arm[:300]
    fn = f"cmd_review_{m.group(1)}"
    with open(os.path.join(ROOT, "bin", "lib", "cmd_review.sh"),
              encoding="utf-8") as f:
        sh = f.read()
    fn_at = sh.index(f"{fn}() {{")
    return _case_pattern_flags(sh[fn_at:])


@pytest.mark.parametrize("sub_verb", ["context", "done", "skip"])
def test_the_help_advertises_exactly_the_flags_the_parser_accepts(sub_verb):
    advertised = _registry_flags(sub_verb)
    accepted = _bash_accepted_flags(sub_verb)
    assert accepted, f"{sub_verb} の arm から旗を取れていない (抽出の誤り)"
    phantom = advertised - accepted
    assert phantom == set(), (
        f"review {sub_verb}: help が宣伝しているのにパーサが受けない旗 "
        f"{sorted(phantom)} (受ける旗: {sorted(accepted)})")


def test_done_and_skip_accept_the_same_target_selectors():
    done = _bash_accepted_flags("done")
    skip = _bash_accepted_flags("skip")
    for selector in ("--pr", "--target"):
        assert selector in done, f"done が {selector} を受けない"
        assert selector in skip, f"skip が {selector} を受けない"


def test_the_python_side_reads_the_target_the_bash_side_passes():
    with open(BEACON, encoding="utf-8") as f:
        src = f.read()
    arm_at = src.index("\n            done)")
    arm = src[arm_at: src.index("review_done ;;", arm_at)]
    assert "BEACON_TARGET_ID" in arm, "bash が BEACON_TARGET_ID を渡していない"
    import commands
    py = inspect.getsource(commands.cmd_review_done)
    assert "BEACON_TARGET_ID" in py, "python が BEACON_TARGET_ID を読んでいない"


def test_the_target_branch_measures_before_it_writes():
    import commands
    tree = ast.parse(inspect.getsource(commands._emit_review_done_for_target))
    peek_at = clear_at = None
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", None) or getattr(node.func, "attr", "")
        if name == "_target_review_due_state" and peek_at is None:
            peek_at = node.lineno
        if (name in ("_remove_binding_from_target_review_due",
                     "record_review_done_across_worktrees",
                     "_record_review_adjudication_decision")
                and clear_at is None):
            clear_at = node.lineno
    assert peek_at is not None and clear_at is not None, (peek_at, clear_at)
    assert peek_at < clear_at, (
        f"義務の有無を消した後に数えている (peek 行 {peek_at} > clear 行 {clear_at})")


def test_no_subprocess_here_runs_in_the_repo_itself():
    with open(__file__, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    SPAWN = {"run", "call", "check_call", "check_output", "Popen"}
    offenders = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if getattr(node.func, "attr", "") not in SPAWN:
            continue
        cwd = next((k.value for k in node.keywords if k.arg == "cwd"), None)
        if cwd is None:
            offenders.append(f"line {node.lineno}: cwd 未指定")
            continue
        names = {n.id for n in ast.walk(cwd) if isinstance(n, ast.Name)}
        if names <= {"proj", "tmp_path", "str"}:
            continue
        args = node.args[0] if node.args else None
        argv = ast.unparse(args) if args is not None else ""
        if names == {"ROOT"} and "--help" in argv:
            continue
        offenders.append(f"line {node.lineno}: cwd={ast.unparse(cwd)} argv={argv}")
    assert offenders == [], (
        "使い捨てプロジェクト以外を cwd にして beacon を叩いている: "
        + repr(offenders))


def test_the_decision_evidence_tags_a_target_as_a_target(monkeypatch):
    import commands
    captured = {}

    class _Client:
        def record_decision(self, pid, payload):
            captured["pid"] = pid
            captured["payload"] = payload

    import commands_shared as cs
    monkeypatch.setattr(cs, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(cs, "_get_api_client",
                        lambda: (_Client(), {"project_id": "p"}))
    commands._record_review_adjudication_decision(
        "philosophy", "ms-9", "採否の総括", [], ref_kind="target")
    ev = (captured.get("payload") or {}).get("evidence") or []
    assert "target:ms-9" in ev, (
        "target の採否が target: タグで記録されていない: " + repr(ev))
    assert "pr:ms-9" not in ev, (
        "target id が PR 番号のように記録されている: " + repr(ev))

    captured.clear()
    commands._record_review_adjudication_decision(
        "ax", "798", "総括", [], "kurogin23mech-source/beacon")
    ev = (captured.get("payload") or {}).get("evidence") or []
    assert "pr:798" in ev, ev
    assert "repo:kurogin23mech-source/beacon" in ev, ev


def test_the_usage_error_is_rendered_from_the_help_registry(tmp_path):
    import ast as _ast
    import commands
    tree = _ast.parse(inspect.getsource(commands.cmd_review_done))
    calls = {(getattr(c.func, "id", None) or getattr(c.func, "attr", ""))
             for c in _ast.walk(tree) if isinstance(c, _ast.Call)}
    assert "_registry_usage_line" in calls, (
        "Usage を手で再掲している (registry が単一ソースになっていない): "
        + repr(sorted(calls)))
    line = commands._registry_usage_line("review done")
    assert "(--pr" in line and "| --target" in line, (
        "registry の文法が排他 / 必須を表していない: " + line)
    proj = _project(tmp_path)
    proc = subprocess.run([BEACON, "review", "done", "--type", "ax"],
                          capture_output=True, text=True, cwd=str(proj))
    assert proc.returncode != 0
    assert line in (proc.stdout + proc.stderr), (
        "Usage エラーが registry の行と一致しない:\n" + proc.stdout + proc.stderr)


def test_the_target_call_site_passes_the_target_ref_kind():
    import ast as _ast
    import commands
    tree = _ast.parse(inspect.getsource(commands._emit_review_done_for_target))
    calls = [n for n in _ast.walk(tree) if isinstance(n, _ast.Call)
             and (getattr(n.func, "id", None) or getattr(n.func, "attr", ""))
             == "_record_review_adjudication_decision"]
    assert len(calls) == 1, f"採否の記録の呼び出しが 1 つでない: {len(calls)}"
    kw = {k.arg: _ast.unparse(k.value) for k in calls[0].keywords}
    assert kw.get("ref_kind") == '"target"' or kw.get("ref_kind") == "'target'", (
        "target の経路が ref_kind='target' を渡していない (既定の 'pr' に戻ると "
        "milestone の採否が PR 番号のように記録される): " + repr(kw))


def test_every_ledger_reader_keys_by_kind():
    import ast as _ast
    import importlib
    offenders = []
    for modname in ("commands", "commands_shared"):
        mod = importlib.import_module(modname)
        tree = _ast.parse(inspect.getsource(mod))
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Call):
                continue
            if getattr(node.func, "attr", "") != "get":
                continue
            inner = getattr(node.func, "value", None)
            if not (isinstance(inner, _ast.Call)
                    and (getattr(inner.func, "id", None)
                         or getattr(inner.func, "attr", ""))
                    == "_read_review_done_ledger"):
                continue
            key = node.args[0] if node.args else None
            if not isinstance(key, _ast.Tuple):
                offenders.append(
                    f"{modname}:{node.lineno}: key="
                    + (_ast.unparse(key) if key is not None else "(なし)"))
    assert offenders == [], (
        "台帳を種別なしの鍵で引いている読み手がある (PR と target が同じ文字列"
        "空間を共有する): " + repr(offenders))


def test_the_unknown_subverb_fallback_renders_from_the_registry(tmp_path):
    import commands
    proj = _project(tmp_path)
    proc = subprocess.run([BEACON, "review", "bogus"],
                          capture_output=True, text=True, cwd=str(proj))
    assert proc.returncode != 0, proc.stdout
    out = proc.stdout + proc.stderr
    assert "bogus" in out, "何が知らない語か名指ししていない"
    line = commands._registry_usage_line("review done")
    head = line.split(" [")[0]
    assert head in out, (
        "catch-all が registry の文法を出していない (手書きの写しが残っている):\n"
        + out)
    with open(BEACON, encoding="utf-8") as f:
        src = f.read()
    handwritten = [ln for ln in src.splitlines()
                   if "beacon review done --type" in ln and "echo" in ln]
    assert handwritten == [], (
        "bin/beacon に review done の文法の手書きが残っている:\n"
        + "\n".join(handwritten))


def test_forgetting_a_pr_does_not_touch_a_target_with_the_same_ref(tmp_path,
                                                                   monkeypatch):
    import commands_shared as cs
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    monkeypatch.setattr(cs, "_review_done_dir", lambda: (str(ledger), True))
    for kind in (cs.REF_KIND_PR, cs.REF_KIND_TARGET):
        (ledger / cs._review_done_marker_name("ax", "9", kind)).write_text(
            json.dumps({"ref": "9", "ref_kind": kind, "review_type": "ax"}),
            encoding="utf-8")
    cs.forget_review_done_across_worktrees("9")
    left = sorted(p.name for p in ledger.iterdir())
    assert left == ["target-9-ax.json"], (
        "PR の忘却が同じ ref を持つ target の記録まで消した: " + repr(left))
