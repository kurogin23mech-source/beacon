import json
import os
import subprocess
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import commands  # noqa: E402
import commands_shared  # noqa: E402
import gh_port  # noqa: E402
import review_followup as rf  # noqa: E402

REPO = "o/r"


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _commit(cwd, name, text):
    (cwd / name).write_text(text)
    _git(cwd, "add", name)
    _git(cwd, "commit", "-qm", name)
    return _git(cwd, "rev-parse", "HEAD")


@pytest.fixture
def pr_repo(tmp_path, monkeypatch):
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    _commit(tmp_path, "base.txt", "base\n")
    _git(tmp_path, "switch", "-qc", "work")
    reviewed = _commit(tmp_path, "first.txt", "first\n")
    monkeypatch.chdir(tmp_path)
    return types.SimpleNamespace(path=tmp_path, reviewed=reviewed)


def _diff(repo, base="main"):
    argv, reason = rf.followup_diff_argv(
        previous_sha=repo.reviewed, head_sha=_git(repo.path, "rev-parse", "HEAD"),
        base_sha=_git(repo.path, "rev-parse", base))
    return (subprocess.run(argv, capture_output=True, text=True).stdout if argv else None), reason


def test_only_the_fix_is_in_the_diff(pr_repo):
    _commit(pr_repo.path, "fix.txt", "fix\n")
    diff, _ = _diff(pr_repo)
    assert "fix.txt" in diff and "first.txt" not in diff


def test_the_followup_diff_is_no_wider_than_the_pr_diff(pr_repo):
    lines = [f"line {n}\n" for n in range(200)]
    pr_repo.reviewed = _commit(pr_repo.path, "long.txt", "".join(lines))
    lines[100] = "fixed\n"
    _commit(pr_repo.path, "long.txt", "".join(lines))
    diff, _ = _diff(pr_repo)
    assert "+fixed" in diff and "line 90" not in diff


def test_changes_merged_from_main_are_left_out(pr_repo):
    _git(pr_repo.path, "switch", "-q", "main")
    _commit(pr_repo.path, "others.txt", "others\n")
    _git(pr_repo.path, "switch", "-q", "work")
    _git(pr_repo.path, "merge", "-q", "--no-edit", "main")
    assert _diff(pr_repo) == ("", "")
    _commit(pr_repo.path, "fix.txt", "fix\n")
    diff, _ = _diff(pr_repo)
    assert "fix.txt" in diff and "others.txt" not in diff


def test_a_hand_resolved_conflict_is_shown(pr_repo):
    _git(pr_repo.path, "switch", "-q", "main")
    _commit(pr_repo.path, "first.txt", "main side\n")
    _git(pr_repo.path, "switch", "-q", "work")
    subprocess.run(["git", "merge", "-q", "main"], cwd=pr_repo.path, capture_output=True)
    _commit(pr_repo.path, "first.txt", "resolved by hand\n")
    diff, _ = _diff(pr_repo)
    assert "+resolved by hand" in diff


def test_rewritten_history_is_refused_with_a_reason(pr_repo):
    _git(pr_repo.path, "commit", "-q", "--amend", "-m", "rewritten")
    diff, reason = _diff(pr_repo)
    assert diff is None and "履歴" in reason


def _record(sha, at, *, review="ax", pr="42", repo=REPO, extra=()):
    return {"created_at": at, "evidence": [f"review:{review}", f"pr:{pr}", f"repo:{repo}", f"sha:{sha}", *extra]}


def test_latest_review_matches_type_pr_and_repo_only():
    records = [_record("old", "2026-01-01"), _record("new", "2026-01-03"),
               _record("x", "2026-01-09", review="maintainability"),
               _record("y", "2026-01-09", pr="43"), _record("z", "2026-01-09", repo="a/b")]
    assert rf.latest_review(records, review_type="ax", pr="42", pr_repo=REPO)["previous_sha"] == "new"
    assert rf.latest_review(records, review_type="ax", pr="44", pr_repo=REPO) is None


def test_findings_survive_the_record_and_rationale_does_not():
    evidence = rf.finding_evidence([
        {"finding": "a.py: 空の値で\n落ちる", "disposition": "accepted", "rationale": "secret reason"}])
    got = rf.latest_review([_record("s", "1", extra=evidence)], review_type="ax", pr="42", pr_repo=REPO)
    assert got["previous_findings"] == [{"finding": "a.py: 空の値で 落ちる", "disposition": "accepted"}]
    assert "secret reason" not in json.dumps(got)


@pytest.mark.parametrize("extra,known", [((), False), (rf.finding_evidence([], no_findings=True), True)])
def test_a_summary_only_record_is_not_read_as_no_findings(extra, known):
    got = rf.latest_review([_record("s", "1", extra=extra)], review_type="ax", pr="42", pr_repo=REPO)
    assert got["findings_known"] is known


@pytest.fixture
def cli(pr_repo, monkeypatch):
    head = _commit(pr_repo.path, "fix.txt", "fix\n")
    (pr_repo.path / ".beacon").mkdir()
    (pr_repo.path / ".beacon" / "project.json").write_text(json.dumps({"name": "t", "milestones": []}))
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(pr_repo.path / ".beacon" / "project.json"))
    monkeypatch.setenv("BEACON_PR", "42")
    monkeypatch.setenv("BEACON_PR_REPO", REPO)
    for name in ("BEACON_REVIEW_FULL", "BEACON_DIFF_REF", "BEACON_TARGET_ID", "BEACON_ORIGIN_DOC", "BEACON_MODE"):
        monkeypatch.delenv(name, raising=False)
    real_run = subprocess.run

    def fake_run(argv, *a, **k):
        if argv[:3] == ["gh", "pr", "diff"]:
            return types.SimpleNamespace(returncode=0, stdout="+WHOLE PR\n", stderr="")
        return real_run(argv, *a, **k)

    monkeypatch.setattr(commands.subprocess, "run", fake_run)
    monkeypatch.setattr(commands, "get_store", lambda: types.SimpleNamespace(get_document=lambda _id: None))
    monkeypatch.setattr(commands, "resolve_pr_head", lambda pr, repo: (head, "open", ""))
    monkeypatch.setattr(gh_port, "pr_base_head",
                        lambda pr, repo="": (_git(pr_repo.path, "rev-parse", "main"), head))
    records = [_record(pr_repo.reviewed, "1", extra=rf.finding_evidence(
        [{"finding": "直すべき指摘", "disposition": "accepted"}]))]
    client = types.SimpleNamespace(list_decisions=lambda *a, **k: {"decisions": records})
    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(commands_shared, "_get_api_client", lambda: (client, {"project_id": "p"}))
    return types.SimpleNamespace(records=records, head=head, repo=pr_repo)


def _batch(capsys):
    commands.cmd_review_batch_context()
    return {r["review_type"]: r["bundle"] for r in json.loads(capsys.readouterr().out)["reviews"]}


def test_batch_narrows_only_the_type_that_was_reviewed(cli, capsys):
    bundles = _batch(capsys)
    assert "fix.txt" in bundles["ax"]["artifact"]["content"]
    assert "WHOLE PR" not in bundles["ax"]["artifact"]["content"]
    assert bundles["ax"]["followup"]["previous_findings"][0]["finding"] == "直すべき指摘"
    assert bundles["ax"]["head_sha"] == cli.head
    assert "WHOLE PR" in bundles["maintainability"]["artifact"]["content"]
    assert "followup" not in bundles["maintainability"]


def test_single_type_is_narrowed_too(cli, capsys, monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_TYPE", "ax")
    commands.cmd_review_context()
    bundle = json.loads(capsys.readouterr().out)
    assert bundle["followup"]["previous_sha"] == cli.repo.reviewed
    assert "WHOLE PR" not in bundle["artifact"]["content"]


def test_full_shows_the_whole_pr(cli, capsys, monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_FULL", "1")
    bundle = _batch(capsys)["ax"]
    assert "WHOLE PR" in bundle["artifact"]["content"] and "followup" not in bundle


def test_an_untraceable_version_falls_back_to_the_whole_pr_and_says_why(cli, capsys):
    cli.records[0]["evidence"][3] = "sha:" + "f" * 40
    bundle = _batch(capsys)["ax"]
    assert "WHOLE PR" in bundle["artifact"]["content"] and "followup" not in bundle
    assert any("PR 全体の差分を渡します" in g for g in bundle["gaps"])


def test_the_same_version_gets_the_whole_pr(cli, capsys):
    cli.records[0]["evidence"][3] = "sha:" + cli.head
    bundle = _batch(capsys)["ax"]
    assert "WHOLE PR" in bundle["artifact"]["content"] and "followup" not in bundle
    assert any("前回と同じ版" in g for g in bundle["gaps"])


def test_an_unknown_head_gets_the_whole_pr(cli, capsys, monkeypatch):
    monkeypatch.setattr(commands, "resolve_pr_head", lambda pr, repo: ("", "", "no head"))
    bundle = _batch(capsys)["ax"]
    assert "WHOLE PR" in bundle["artifact"]["content"] and "followup" not in bundle


def test_the_judge_is_told_when_previous_findings_are_missing(cli, capsys):
    del cli.records[0]["evidence"][4:]
    bundle = _batch(capsys)["ax"]
    assert bundle["followup"]["previous_findings"] == []
    assert any("前回の指摘の中身が記録に無い" in g for g in bundle["gaps"])


@pytest.fixture
def done(cli, monkeypatch, tmp_path_factory):
    ledger = tmp_path_factory.mktemp("ledger")
    monkeypatch.setattr(commands_shared, "_review_done_dir", lambda: (str(ledger), True))
    monkeypatch.setattr(commands, "_ci_flip_review_gate_success", lambda *a, **k: None)
    client = types.SimpleNamespace(
        list_decisions=lambda *a, **k: {"decisions": cli.records},
        record_decision=lambda _pid, body: cli.records.append({**body, "created_at": str(len(cli.records) + 1)}))
    monkeypatch.setattr(commands_shared, "_get_api_client", lambda: (client, {"project_id": "p"}))
    monkeypatch.setenv("BEACON_REVIEW_TYPE", "ax")
    monkeypatch.setenv("BEACON_PR_NUMBER", "42")
    for name in ("BEACON_REVIEW_NO_FINDINGS", "BEACON_REVIEW_UNCHANGED", "BEACON_REVIEW_ADJUDICATIONS",
                 "BEACON_REVIEW_ADJUDICATION_SUMMARY"):
        monkeypatch.delenv(name, raising=False)

    def run(**env):
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("BEACON_REVIEWED_SHA", _git(cli.repo.path, "rev-parse", "HEAD"))
        try:
            commands.cmd_review_done()
        except SystemExit as exc:
            return exc.code
        return 0
    return types.SimpleNamespace(run=run, cli=cli, ledger=ledger)


def _merge_main_without_a_fix(done):
    path = done.cli.repo.path
    _git(path, "reset", "-q", "--hard", done.cli.repo.reviewed)
    _git(path, "switch", "-q", "main")
    _commit(path, "others.txt", "others\n")
    _git(path, "switch", "-q", "work")
    _git(path, "merge", "-q", "--no-edit", "main")
    return path


@pytest.mark.parametrize("extra,known,says", [
    (rf.finding_evidence([], no_findings=True), True, "指摘 0 件"),
    ([], False, "0 件という意味ではありません"),
])
def test_unchanged_keeps_zero_and_unknown_apart(done, extra, known, says, capsys):
    _merge_main_without_a_fix(done)
    done.cli.records[0]["evidence"][4:] = extra
    done.run(BEACON_REVIEW_UNCHANGED="1")
    assert says in capsys.readouterr().out
    assert len(done.cli.records) == 2
    latest = rf.latest_review(done.cli.records, review_type="ax", pr="42", pr_repo=REPO)
    assert latest["previous_findings"] == [] and latest["findings_known"] is known


def test_unchanged_twice_succeeds_without_a_second_record(done, capsys):
    _merge_main_without_a_fix(done)
    done.run(BEACON_REVIEW_UNCHANGED="1")
    capsys.readouterr()
    assert done.run(BEACON_REVIEW_UNCHANGED="1") == 0
    got = capsys.readouterr()
    assert "記録済み" in got.out and "何も記録していません" not in got.err
    assert len(done.cli.records) == 2 and list(done.ledger.iterdir())


@pytest.mark.parametrize("raw", ['[{"finding": ', '"text"'])
def test_broken_adjudications_are_named_and_nothing_else_is_suggested(done, raw, capsys):
    assert done.run(BEACON_REVIEW_ADJUDICATIONS=raw, BEACON_REVIEW_ADJUDICATION_SUMMARY="x") == 1
    err = capsys.readouterr().err
    assert "--adjudications" in err and "--no-findings" not in err
    assert len(done.cli.records) == 1 and not list(done.ledger.iterdir())


def test_unchanged_carries_the_open_findings_to_the_next_judge(done, capsys):
    path = _merge_main_without_a_fix(done)
    done.run(BEACON_REVIEW_UNCHANGED="1")
    assert "指摘 1 件" in capsys.readouterr().out
    assert len(done.cli.records) == 2
    latest = rf.latest_review(done.cli.records, review_type="ax", pr="42", pr_repo=REPO)
    assert latest["previous_sha"] == _git(path, "rev-parse", "HEAD")
    assert latest["previous_findings"] == [{"finding": "直すべき指摘", "disposition": "accepted"}]


def test_unchanged_is_refused_when_the_pr_changed(done, capsys):
    assert done.run(BEACON_REVIEW_UNCHANGED="1") == 1
    assert "PR に変更があります" in capsys.readouterr().err
    assert len(done.cli.records) == 1 and not list(done.ledger.iterdir())


@pytest.mark.parametrize("env", [
    {"BEACON_REVIEW_ADJUDICATION_SUMMARY": "3 件採用"},
    {"BEACON_REVIEW_ADJUDICATIONS": '[{"id": "AX-1", "disposition": "accepted"}]'},
    {"BEACON_REVIEW_ADJUDICATIONS": '[{"finding": "落ちる", "disposition": "fixed"}]'},
    {"BEACON_REVIEW_UNCHANGED": "1", "BEACON_REVIEW_NO_FINDINGS": "1"},
])
def test_records_that_would_lose_the_findings_are_refused(done, env, capsys):
    assert done.run(**env) == 1
    assert "Error" in capsys.readouterr().err
    assert len(done.cli.records) == 1 and not list(done.ledger.iterdir())


def test_unreadable_records_fall_back_to_the_whole_pr_and_say_why(cli, capsys, monkeypatch):
    def boom():
        raise RuntimeError("offline")
    monkeypatch.setattr(commands_shared, "_get_api_client", boom)
    bundle = _batch(capsys)["ax"]
    assert "WHOLE PR" in bundle["artifact"]["content"]
    assert any("offline" in g for g in bundle["gaps"])


def test_review_done_records_what_the_next_judge_needs(monkeypatch):
    sent = []
    client = types.SimpleNamespace(record_decision=lambda _pid, body: sent.append(body))
    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(commands_shared, "_get_api_client", lambda: (client, {"project_id": "p"}))
    commands._record_review_adjudication_decision(
        "ax", "42", "", [{"finding": "落ちる", "disposition": "accepted", "rationale": "r"}], REPO, reviewed_sha="s")
    sent[0]["created_at"] = "1"
    assert rf.latest_review(sent, review_type="ax", pr="42", pr_repo=REPO) == {
        "previous_sha": "s", "findings_known": True,
        "previous_findings": [{"finding": "落ちる", "disposition": "accepted"}]}


def test_full_without_a_pr_is_refused():
    beacon = os.path.join(os.path.dirname(__file__), "..", "bin", "beacon")
    env = {**os.environ, "BEACON_REVIEW_TYPE": "ax", "BEACON_REVIEW_FULL": "1", "BEACON_DIFF_REF": "HEAD"}
    env.pop("BEACON_PR", None)
    script = os.path.join(os.path.dirname(beacon), "..", "lib", "commands.py")
    got = subprocess.run([sys.executable, script, "review_context"], env=env, capture_output=True, text=True)
    assert got.returncode == 1 and "--full" in got.stderr
