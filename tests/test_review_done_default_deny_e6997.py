import io
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
BEACON = os.path.join(ROOT, "bin", "beacon")
LIB = os.path.join(ROOT, "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)


def _project(tmp_path, *, pr="4242", repo="o/r", target=""):
    proj = tmp_path / "proj"
    (proj / ".beacon" / "triggers").mkdir(parents=True)
    (proj / ".beacon" / "project.json").write_text(
        json.dumps({"name": "p", "summary": "", "milestones": [
            {"id": "ms-9", "title": "t", "status": "in_progress", "entries": []}]}),
        encoding="utf-8")
    trig = proj / ".beacon" / "triggers"
    if target:
        (trig / f"review-due-{target}.json").write_text(
            json.dumps({"name": f"review-due-{target}", "kind": "review-due",
                        "target_id": target, "bindings": ["ax"]}),
            encoding="utf-8")
    else:
        (trig / f"ax-review-due-{pr}@{repo.replace('/', '~')}.json").write_text(
            json.dumps({"name": f"ax-review-due-{pr}", "kind": "ax-review-due",
                        "pr_number": pr, "review": "ax"}), encoding="utf-8")
    return proj


def _run(proj, *args):
    env = dict(os.environ)
    for k in list(env):
        if k.startswith("BEACON_"):
            env.pop(k)
    return subprocess.run([BEACON, "review", *args], cwd=str(proj), env=env,
                          capture_output=True, text=True)


def _triggers(proj):
    d = proj / ".beacon" / "triggers"
    return sorted(p.name for p in d.iterdir()) if d.exists() else []


@pytest.mark.parametrize("selector", [("--pr", "4242", "--repo", "o/r"),
                                      ("--target", "ms-9")])
def test_done_refuses_to_open_without_an_adjudication(tmp_path, selector):
    target = selector[1] if selector[0] == "--target" else ""
    proj = _project(tmp_path, target=target)
    before = _triggers(proj)
    assert before, "前提: レビュー未実施の印が在る"

    r = _run(proj, "done", "--type", "ax", *selector)

    assert r.returncode != 0, f"採否なしで成功している: {r.stdout}"
    assert "採否" in r.stderr, r.stderr
    assert "--no-findings" in r.stderr, "0 件だった場合の出口を案内していない"
    assert _triggers(proj) == before, (
        "拒否したのに印を消している (= 関門が開いた)")


@pytest.mark.parametrize("selector", [("--pr", "4242", "--repo", "o/r"),
                                      ("--target", "ms-9")])
def test_no_findings_must_be_explicit_to_open_the_gate(tmp_path, selector):
    target = selector[1] if selector[0] == "--target" else ""
    proj = _project(tmp_path, target=target)

    r = _run(proj, "done", "--type", "ax", *selector, "--no-findings")

    assert r.returncode == 0, r.stderr
    assert "review-due 解消" in r.stdout or "実施を記録" in r.stdout, r.stdout


@pytest.mark.parametrize("selector", [("--pr", "4242", "--repo", "o/r"),
                                      ("--target", "ms-9")])
def test_an_adjudication_summary_also_opens_the_gate(tmp_path, selector):
    target = selector[1] if selector[0] == "--target" else ""
    proj = _project(tmp_path, target=target)

    r = _run(proj, "done", "--type", "ax", *selector,
             "--adjudication-summary", "high 1 件を採用",
             "--adjudications", '[{"finding": "空の値で落ちる", "disposition": "accepted"}]')

    assert r.returncode == 0, r.stderr


def test_done_refuses_both_no_findings_and_an_adjudication(tmp_path):
    proj = _project(tmp_path)
    before = _triggers(proj)

    r = _run(proj, "done", "--type", "ax", "--pr", "4242", "--repo", "o/r",
             "--no-findings", "--adjudication-summary", "x")

    assert r.returncode != 0
    assert "--no-findings" in r.stderr
    assert _triggers(proj) == before, "拒否したのに印を消している"


def test_no_findings_is_recorded_as_a_decision(monkeypatch):
    import commands

    posted = []

    class _Client:
        def record_decision(self, project_id, payload):
            posted.append(payload)
            return {"decision_id": "dec-1"}

    import commands_shared
    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(commands_shared, "_get_api_client",
                        lambda: (_Client(), {"project_id": "p1"}))
    monkeypatch.setattr(commands_shared, "decided_by_for_review",
                        lambda: "autonomous-AI")

    commands._record_review_adjudication_decision(
        "ax", "4242", "", [], "o/r", no_findings=True)

    assert len(posted) == 1, f"0 件の明示が記録されていない: {posted}"
    assert posted[0]["kind"] == "review-adjudication"
    assert "0 件" in (posted[0]["decision"] or ""), posted[0]
    assert "review:ax" in (posted[0].get("evidence") or [])


def test_nothing_is_recorded_when_neither_is_given(monkeypatch):
    import commands, commands_shared

    posted = []

    class _Client:
        def record_decision(self, project_id, payload):
            posted.append(payload)
            return {}

    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(commands_shared, "_get_api_client",
                        lambda: (_Client(), {"project_id": "p1"}))
    commands._record_review_adjudication_decision("ax", "4242", "", [], "o/r")
    assert posted == []


def test_the_help_registry_advertises_the_requirement():
    import commands
    rows = [r for r in commands._help_registry()
            if r.get("command", "").startswith("beacon review done")]
    assert len(rows) == 1, rows
    cmd = rows[0]["command"]
    assert "--no-findings" in cmd, f"文法に --no-findings が無い: {cmd}"
    assert "--adjudication-summary" in cmd, cmd
    assert "|" in cmd.split("--adjudication-summary")[1].split(")")[0], cmd


def test_the_bash_front_accepts_no_findings():
    src = io.open(BEACON, encoding="utf-8").read()
    arm = src[src.index('        done)'):]
    arm = arm[:arm.index('            skip)')]
    assert "--no-findings)" in arm, "bash の review done が --no-findings を受けない"
    assert "BEACON_REVIEW_NO_FINDINGS=" in arm, "python 側へ渡していない"


def test_broken_adjudication_json_does_not_promise_the_gate_opens(tmp_path):
    proj = _project(tmp_path)
    before = _triggers(proj)

    r = _run(proj, "done", "--type", "ax", "--pr", "4242", "--repo", "o/r",
             "--adjudications", "{壊れた json")

    assert r.returncode != 0, r.stdout
    assert "解析に失敗" in r.stderr, r.stderr
    assert "関門は開きません" in r.stderr, (
        f"この後どうなるかを述べていない: {r.stderr!r}")
    assert "gate は解消します" not in r.stderr, (
        f"事実と逆の約束が残っている: {r.stderr!r}")
    assert _triggers(proj) == before, "拒否したのに印を消している"


def test_an_adjudications_payload_alone_opens_the_gate(tmp_path):
    proj = _project(tmp_path)

    r = _run(proj, "done", "--type", "ax", "--pr", "4242", "--repo", "o/r",
             "--adjudications",
             '[{"finding":"x","disposition":"accepted","rationale":"y"}]')

    assert r.returncode == 0, r.stderr


def test_the_usage_grammar_does_not_nest_the_two_adjudication_means():
    import commands
    rows = [r for r in commands._help_registry()
            if r.get("command", "").startswith("beacon review done")]
    grammar = rows[0]["command"]
    tail = grammar.split("--adjudication-summary", 1)[1]
    assert "[--adjudications" not in tail, (
        f"--adjudications が従属オプションとして書かれている: {grammar}")
    assert "| --adjudications" in tail, (
        f"2 つの手段が独立した選択肢になっていない: {grammar}")
