from __future__ import annotations

import os
import re
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))


def _bash_source() -> str:
    with open(os.path.join(ROOT, "bin", "beacon"), encoding="utf-8") as f:
        return f.read()


def test_the_bash_front_routes_the_sub_verb():
    src = _bash_source()
    start = src.index("\n    operation)")
    body_at = src.index("\n", start + 1) + 1
    nxt = re.search(r"^    [a-z][a-z0-9|_-]*\)", src[body_at:], re.M)
    operation_case = (src[body_at: body_at + nxt.start()] if nxt
                      else src[body_at:])
    assert re.search(r"^\s+server-tick\)", operation_case, re.M), (
        "operation の case に server-tick) が無い:\n" + operation_case[:400])


def test_the_sub_verb_passes_the_env_contract_the_python_side_reads():
    src = _bash_source()
    case = src[src.index("            server-tick)"):]
    case = case[:case.index("operation_server_tick") + len("operation_server_tick")]
    import cmd_operation
    import inspect
    py = inspect.getsource(cmd_operation.cmd_operation_server_tick)
    for env in ("BEACON_OP_ID", "BEACON_SERVER_TICK", "BEACON_CADENCE"):
        assert env in case, f"bash が {env} を渡していない"
        assert env in py, f"python が {env} を読んでいない"


def test_running_it_without_an_op_id_explains_itself(tmp_path):
    proj = _op_project(tmp_path, ("op-1", "open"))
    proc = subprocess.run(
        [os.path.join(ROOT, "bin", "beacon"), "operation", "server-tick"],
        capture_output=True, text=True, cwd=str(proj))
    assert proc.returncode != 0, proc.stdout + proc.stderr
    combined = proc.stdout + proc.stderr
    assert "server-tick <op-id>" in combined, combined


def test_it_is_findable_in_the_single_help_source():
    import commands
    rows = [r for r in commands._help_registry()
            if r["command"].split()[:3] == ["beacon", "operation", "server-tick"]]
    assert len(rows) == 1, [r["command"] for r in commands._help_registry()
                            if "server" in r["command"]]
    flags = " ".join(rows[0]["flags"])
    assert "--on" in flags and "--off" in flags and "--cadence" in flags, flags


SKILL_COPIES = (
    "skills/beacon-operation-setup.md",
    "shared/skills/beacon-operation-setup/SKILL.md",
    "plugins/beacon/skills/beacon-operation-setup/SKILL.md",
)


@pytest.mark.parametrize("rel", SKILL_COPIES)
def test_the_activation_skill_actually_calls_it(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        body = f.read()
    blocks = re.findall(r"```bash\n(.*?)```", body, re.S)
    assert blocks, f"{rel} に bash の囲みが無い"
    joined = "\n".join(blocks)
    assert "beacon operation server-tick" in joined, (
        f"{rel} が opt-in の動詞を **実行するコマンドとして** 踏んでいない "
        f"(散文で触れているだけでは Skill は叩かない)")
    assert "tick-health" in joined, (
        f"{rel} が駆動の生死 (tick-health) の確認を実行するコマンドとして"
        f"持っていない")


def _op_project(tmp_path, *ops):
    import json
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps({
        "name": "t", "profession": "dev", "next_entry_id": 1,
        "milestones": [],
        "operations": [dict(id=i, title=i, status=st, entries=[],
                            schedule={"frequency": "daily", "days": ["mon"]})
                       for i, st in ops],
    }), encoding="utf-8")
    return tmp_path


def _run(tmp_path, *args):
    return subprocess.run([os.path.join(ROOT, "bin", "beacon"),
                           "operation", "server-tick", *args],
                          capture_output=True, text=True, cwd=str(tmp_path))


@pytest.mark.parametrize("bad", ["0", "-5", "abc", "1.5"])
def test_a_cadence_the_reader_would_override_is_refused(tmp_path, bad):
    proj = _op_project(tmp_path, ("op-1", "open"))
    proc = _run(proj, "op-1", "--on", "--cadence", bad)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "--cadence" in proc.stderr, proc.stderr


def test_a_positive_cadence_is_accepted(tmp_path):
    proj = _op_project(tmp_path, ("op-1", "open"))
    proc = _run(proj, "op-1", "--on", "--cadence", "30")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "cadence_minutes=30" in proc.stdout, proc.stdout


def test_the_rule_for_cadence_lives_in_one_place():
    import pathlib as _pl
    import re as _re
    import tick_scheduler
    assert hasattr(tick_scheduler, "validate_cadence_minutes"), (
        "cadence の規則の持ち主 (tick_scheduler.validate_cadence_minutes) が無い")

    owner = "tick_scheduler.py"
    bound = _re.compile(r"cadence_minutes\s*[<>]=?\s*\d|\d+\s*[<>]=?\s*cadence_minutes")
    offenders = []
    for f in sorted(_pl.Path(__file__).resolve().parents[1].joinpath("lib").glob("*.py")):
        if f.name == owner:
            continue
        if bound.search(f.read_text(encoding="utf-8")):
            offenders.append(f.name)
    assert not offenders, (
        "cadence の境界判定を自前で持つ module が在る (= 同じフィールドで規則が 2 つ、"
        f"片方だけ緩いまま残る): {offenders}。"
        f"tick_scheduler.validate_cadence_minutes を呼ぶ形に寄せること")


def test_the_firing_preconditions_live_in_one_place():
    import ast as _ast
    import inspect
    import cmd_operation
    import tick_scheduler
    assert hasattr(tick_scheduler, "firing_blockers")
    calls = {(getattr(c.func, "id", None) or getattr(c.func, "attr", ""))
             for c in _ast.walk(_ast.parse(inspect.getsource(
                 cmd_operation.cmd_operation_server_tick)))
             if isinstance(c, _ast.Call)}
    assert "firing_blockers" in calls, (
        "報告する側が共通の前提判定を通っていない: " + repr(sorted(calls)))
    with open(os.path.join(ROOT, "server", "app.py"), encoding="utf-8") as f:
        app_tree = _ast.parse(f.read())
    fire_fn = next((n for n in _ast.walk(app_tree)
                    if isinstance(n, _ast.FunctionDef)
                    and n.name == "_fire_operation"), None)
    assert fire_fn is not None, "_fire_operation が見つからない"
    fire_calls = {(getattr(c.func, "id", None) or getattr(c.func, "attr", ""))
                  for c in _ast.walk(fire_fn) if isinstance(c, _ast.Call)}
    assert "firing_blockers" in fire_calls, (
        "実際に発火する側が共通の前提判定を通っていない (= CLI の報告と食い違う): "
        + repr(sorted(fire_calls)))


@pytest.mark.parametrize("state,expect_blocked", [
    ("present", False), ("absent", True), ("unknown", False),
])
def test_the_envelope_gate_is_part_of_the_preconditions(state, expect_blocked):
    import tick_scheduler
    blockers, undetermined = tick_scheduler.firing_blockers(
        status="open", server_tick=True, envelope_state=state)
    assert bool(blockers) is expect_blocked, (state, blockers)
    if state == "unknown":
        assert undetermined, "確認できないことを黙って無視した"
    else:
        assert not undetermined, (state, undetermined)


def test_it_says_whether_firing_will_actually_happen(tmp_path):
    proj = _op_project(tmp_path, ("op-1", "open"), ("op-2", "todo"))
    ok = _run(proj, "op-1", "--on")
    assert ok.returncode == 0, ok.stderr
    combined_ok = ok.stdout + ok.stderr
    assert "確認できていません" in combined_ok, combined_ok
    assert "発火します" not in combined_ok, (
        "envelope を確認できていないのに発火すると断定した:\n" + combined_ok)

    not_yet = _run(proj, "op-2", "--on")
    assert not_yet.returncode == 0, not_yet.stderr
    combined = not_yet.stdout + not_yet.stderr
    assert "まだ発火しません" in combined, combined
    assert "status が open ではありません" in combined, combined
    assert "activate" in combined, "open にする手順を案内していない"


def test_turning_it_off_says_it_will_not_fire(tmp_path):
    proj = _op_project(tmp_path, ("op-1", "open"))
    proc = _run(proj, "op-1", "--off")
    assert proc.returncode == 0, proc.stderr
    combined = proc.stdout + proc.stderr
    assert "server_tick が off" in combined, combined


def test_a_stray_second_op_id_is_refused(tmp_path):
    proj = _op_project(tmp_path, ("op-1", "open"), ("op-2", "open"))
    proc = _run(proj, "op-1", "op-2", "--on")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "余分な引数" in proc.stderr, proc.stderr
    assert "op-1" in proc.stderr and "op-2" in proc.stderr, proc.stderr


def test_every_operation_positional_arm_uses_the_one_shared_guard():
    import re as _re
    with open(os.path.join(ROOT, "bin", "beacon"), encoding="utf-8") as f:
        src = f.read()
    assert src.count("\n_guard_extra_positional() {") == 1, (
        "位置引数ガードの定義が 1 つでない (bash は後の定義が勝つので、"
        "引数順の違う重複は呼び出しを黙って壊す)")
    start = src.index("\n    operation)")
    nxt = _re.search(r"^    [a-z][a-z0-9|_-]*\)",
                     src[src.index("\n", start + 1) + 1:], _re.M)
    case = src[start: start + nxt.start()] if nxt else src[start:]
    silent = _re.findall(r'\*\) \[\[ -z "\$\w+" \]\] && \w+="\$1"; shift ;;', case)
    assert silent == [], (
        "余分な位置引数を黙って捨てる腕が残っている: " + repr(silent))
    arms = [ln for ln in case.splitlines()
            if _re.search(r'\*\)\s*_guard_extra_positional', ln)]
    assert len(arms) >= 6, (
        "共通ガードを通る位置引数の腕が少なすぎる: " + repr(len(arms)))


def test_an_unknown_operation_sub_verb_exits_non_zero(tmp_path):
    proj = _op_project(tmp_path, ("op-1", "open"))
    for guess in ("opt-in", "opt-out", "server-tick-on", "bogus"):
        proc = subprocess.run(
            [os.path.join(ROOT, "bin", "beacon"), "operation", guess, "op-1"],
            capture_output=True, text=True, cwd=str(proj))
        assert proc.returncode != 0, f"{guess}: exit 0 で黙って成功した"
        assert guess in proc.stderr, (
            f"{guess}: 何が知らない語だったのか名指ししていない:\n" + proc.stderr)


def test_asking_for_the_operation_usage_still_succeeds(tmp_path):
    proj = _op_project(tmp_path, ("op-1", "open"))
    proc = subprocess.run(
        [os.path.join(ROOT, "bin", "beacon"), "operation"],
        capture_output=True, text=True, cwd=str(proj))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "server-tick" in proc.stdout, "一覧に新しい動詞が出ていない"


def test_every_subprocess_in_this_file_runs_in_a_throwaway_project():
    import ast as _ast
    SPAWN = {"run", "call", "check_call", "check_output", "Popen"}
    ALLOWED_NAMES = {"proj", "tmp_path", "str"}

    with open(__file__, encoding="utf-8") as f:
        tree = _ast.parse(f.read())
    offenders = []
    for node in _ast.walk(tree):
        if not isinstance(node, _ast.Call):
            continue
        if getattr(node.func, "attr", "") not in SPAWN:
            continue
        cwd = next((k.value for k in node.keywords if k.arg == "cwd"), None)
        if cwd is None:
            offenders.append(f"line {node.lineno}: cwd 未指定 "
                             f"(pytest の cwd = この repo を継いでしまう)")
            continue
        names = {n.id for n in _ast.walk(cwd) if isinstance(n, _ast.Name)}
        extra = names - ALLOWED_NAMES
        if extra or not names:
            offenders.append(
                f"line {node.lineno}: cwd={_ast.unparse(cwd)} "
                f"(許可された出どころは {sorted(ALLOWED_NAMES)} だけ)")
    assert offenders == [], (
        "使い捨てプロジェクト以外を cwd にして beacon を叩いている "
        "(ローカルだけ緑になる): " + repr(offenders))
