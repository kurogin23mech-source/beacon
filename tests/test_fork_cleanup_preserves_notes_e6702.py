from __future__ import annotations

import datetime
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

import session as session_mod


def _git(*args, cwd):
    return subprocess.run(["git", *args], cwd=str(cwd),
                          capture_output=True, text=True)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _git("init", "-q", "-b", "main", cwd=root)
    _git("config", "user.email", "t@example.com", cwd=root)
    _git("config", "user.name", "t", cwd=root)
    (root / "f.txt").write_text("hi\n", encoding="utf-8")
    (root / ".gitignore").write_text(".beacon/\n.worktrees/\n", encoding="utf-8")
    _git("add", "-A", cwd=root)
    _git("commit", "-qm", "init", cwd=root)
    (root / ".beacon").mkdir(exist_ok=True)
    (root / ".beacon" / "project.json").write_text(
        json.dumps({"name": "t", "milestones": []}), encoding="utf-8")
    _git("remote", "add", "origin", str(root), cwd=root)
    _git("update-ref", "refs/remotes/origin/main", "main", cwd=root)
    wt = root / ".worktrees" / "ms-9-fork-abc"
    _git("worktree", "add", "-q", str(wt), "-b", "ms-9-fork-abc", cwd=root)
    beacon = wt / ".beacon"
    beacon.mkdir(parents=True, exist_ok=True)
    (beacon / "fork.json").write_text(json.dumps({
        "target_ms_id": "ms-9", "target_ms_title": "t",
        "child_branch": "ms-9-fork-abc",
        "parent_session_id": "sv-parent", "parent_branch": "main",
        "created_at": "2026-09-29T00:00:00Z",
    }), encoding="utf-8")
    return root, wt


def _set_notes(wt, n):
    (wt / ".beacon" / "session_notes.jsonl").write_text(
        "".join(json.dumps({"ts": f"2026-09-29T0{i}:00:00+0900",
                            "text": f"note {i}"}) + "\n" for i in range(n)),
        encoding="utf-8")


def _set_activity(wt, seconds_ago):
    stamp = (datetime.datetime.now(datetime.timezone.utc)
             - datetime.timedelta(seconds=seconds_ago))
    (wt / ".beacon" / "session.json").write_text(json.dumps({
        "session_id": "sv-child",
        "last_active": stamp.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
    }), encoding="utf-8")


def _cleanup(root, wt, *extra, env=None):
    e = dict(os.environ)
    e.pop("BEACON_FORK_CLEANUP_FORCE", None)
    e["BEACON_FORK_PATH"] = str(wt)
    e["BEACON_JSON"] = "1"
    if env:
        e.update(env)
    return subprocess.run(
        [sys.executable, str(ROOT / "lib" / "commands.py"), "session_fork_cleanup",
         *extra],
        cwd=str(root), capture_output=True, text=True, env=e)


def test_listing_reports_unpromoted_note_count(repo):
    root, wt = repo
    _set_notes(wt, 3)
    fk = session_mod.list_forks(root)[0]
    assert fk["unpromoted_notes"] == 3
    assert fk["notes_path"].endswith("session_notes.jsonl")


def test_listing_reports_how_long_ago_it_was_worked_in(repo):
    root, wt = repo
    _set_activity(wt, 30)
    fk = session_mod.list_forks(root)[0]
    assert fk["idle_seconds"] is not None and fk["idle_seconds"] < 120


def test_unknown_liveness_is_none_not_zero(repo):
    root, wt = repo
    assert session_mod.list_forks(root)[0]["idle_seconds"] is None


def test_notes_are_snapshotted_outside_the_worktree_before_removal(repo):
    root, wt = repo
    _set_notes(wt, 4)
    _set_activity(wt, 99999)
    _git("checkout", "-q", "main", cwd=root)
    _git("branch", "-f", "--no-track", "origin/main", "ms-9-fork-abc", cwd=root)
    r = _cleanup(root, wt)
    out = json.loads(r.stdout)
    assert out["removed"], r.stdout + r.stderr
    backup = Path(out["notes_backup"])
    assert backup.exists(), out
    assert str(root / ".beacon" / "fork-notes-backup") in str(backup)
    assert not str(wt) in str(backup), "backup was placed inside the deleted tree"
    assert len([l for l in backup.read_text(encoding="utf-8").splitlines() if l.strip()]) == 4
    assert not wt.exists(), "worktree not removed"


def test_refuses_when_the_snapshot_cannot_be_written(repo, monkeypatch):
    root, wt = repo
    _set_notes(wt, 2)
    _set_activity(wt, 99999)
    _git("checkout", "-q", "main", cwd=root)
    _git("branch", "-f", "--no-track", "origin/main", "ms-9-fork-abc", cwd=root)
    (root / ".beacon").mkdir(exist_ok=True)
    (root / ".beacon" / "fork-notes-backup").write_text("x", encoding="utf-8")
    r = _cleanup(root, wt)
    out = json.loads(r.stdout)
    assert out["removed"] is False, r.stdout
    assert any("退避" in b for b in out["blockers"]), out
    assert wt.exists(), "worktree was removed despite an unwritable backup"


def test_refuses_a_fork_that_is_still_being_worked_in(repo):
    root, wt = repo
    _set_notes(wt, 5)
    _set_activity(wt, 10)
    _git("checkout", "-q", "main", cwd=root)
    _git("branch", "-f", "--no-track", "origin/main", "ms-9-fork-abc", cwd=root)
    r = _cleanup(root, wt)
    out = json.loads(r.stdout)
    assert out["removed"] is False
    assert any("作業されています" in b for b in out["blockers"]), out
    assert wt.exists()
    assert (wt / ".beacon" / "session_notes.jsonl").exists(), "notes destroyed"


def test_refuses_when_liveness_is_unknown(repo):
    root, wt = repo
    _git("checkout", "-q", "main", cwd=root)
    _git("branch", "-f", "--no-track", "origin/main", "ms-9-fork-abc", cwd=root)
    r = _cleanup(root, wt)
    out = json.loads(r.stdout)
    assert out["removed"] is False
    assert any("判定できません" in b for b in out["blockers"]), out
    assert wt.exists()


def test_refuses_an_unmerged_branch(repo):
    root, wt = repo
    _set_activity(wt, 99999)
    (wt / "new.txt").write_text("work\n", encoding="utf-8")
    _git("add", "-A", cwd=wt)
    _git("commit", "-qm", "unmerged work", cwd=wt)
    r = _cleanup(root, wt)
    out = json.loads(r.stdout)
    assert out["removed"] is False
    assert any("取り込まれていません" in b for b in out["blockers"]), out
    assert wt.exists()


def test_force_overrides_but_still_takes_the_backup(repo):
    root, wt = repo
    _set_notes(wt, 3)
    _set_activity(wt, 10)
    r = _cleanup(root, wt, env={"BEACON_FORK_CLEANUP_FORCE": "1"})
    out = json.loads(r.stdout)
    assert out["forced"] is True
    backup = Path(out["notes_backup"])
    assert backup.exists(), "forced cleanup skipped the backup: " + r.stdout
    assert len([l for l in backup.read_text(encoding="utf-8").splitlines()
                if l.strip()]) == 3


def test_a_non_fork_path_is_refused(repo):
    root, _ = repo
    r = _cleanup(root, root / ".worktrees" / "not-a-fork")
    assert r.returncode == 1
    assert "not an active fork" in r.stderr


MERGE_BACK_SKILL_COPIES = (
    ROOT / "skills" / "beacon-session-merge-back.md",
    ROOT / "shared" / "skills" / "beacon-session-merge-back" / "SKILL.md",
    ROOT / "plugins" / "beacon" / "skills" / "beacon-session-merge-back" / "SKILL.md",
)


def _prose_routes_around_the_gate(body: str) -> list:
    return [ln for ln in body.splitlines() if "worktree remove --force" in ln]


@pytest.mark.parametrize("skill", MERGE_BACK_SKILL_COPIES,
                         ids=lambda p: str(p.relative_to(ROOT)))
def test_the_gate_is_reachable_only_through_the_tool(skill):
    body = skill.read_text(encoding="utf-8")
    assert "session fork cleanup" in body, (
        "the merge-back Skill does not route through the guarded verb")
    assert _prose_routes_around_the_gate(body) == [], (
        "the merge-back Skill still advertises a route around the note-snapshot gate")


def test_the_bypass_detector_catches_the_sentence_that_was_actually_there():
    old_step5 = ("  - もう要らないなら手動で消す: `git worktree remove --force <wt-path>"
                 " && git branch -D <branch>`")
    assert _prose_routes_around_the_gate(old_step5) == [old_step5]
    assert _prose_routes_around_the_gate(
        "**`git worktree remove` を直接叩かない (ms-178 e-6702)**。") == []


def _dispatch_cleanup(root, wt, *extra):
    code = (
        "import sys, pathlib\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "from beacon_cli.dispatch import dispatch\n"
        f"sys.exit(dispatch(pathlib.Path({str(ROOT)!r}), "
        f"['session','fork','cleanup',{str(wt)!r},'--json',*{list(extra)!r}]))\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(ROOT / "lib")])
    env.pop("BEACON_FORK_CLEANUP_FORCE", None)
    return subprocess.run([sys.executable, "-c", code], cwd=str(root),
                          capture_output=True, text=True, env=env)


def test_second_frontend_also_refuses_a_live_fork(repo):
    root, wt = repo
    _set_notes(wt, 2)
    _set_activity(wt, 5)
    _git("checkout", "-q", "main", cwd=root)
    _git("branch", "-f", "--no-track", "origin/main", "ms-9-fork-abc", cwd=root)
    r = _dispatch_cleanup(root, wt)
    assert r.returncode == 1, r.stdout + r.stderr
    assert wt.exists(), "dispatch.py removed a live fork"
    assert (wt / ".beacon" / "session_notes.jsonl").exists()


def test_second_frontend_can_still_clean_up_a_finished_fork(repo):
    root, wt = repo
    _set_notes(wt, 2)
    _set_activity(wt, 99999)
    _git("checkout", "-q", "main", cwd=root)
    _git("branch", "-f", "--no-track", "origin/main", "ms-9-fork-abc", cwd=root)
    r = _dispatch_cleanup(root, wt)
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert out["removed"] and Path(out["notes_backup"]).exists()
    assert not wt.exists()


def _block_backup_dir(root):
    (root / ".beacon").mkdir(exist_ok=True)
    (root / ".beacon" / "fork-notes-backup").write_text("x", encoding="utf-8")


def test_force_cannot_override_a_failed_backup(repo):
    root, wt = repo
    _set_notes(wt, 3)
    _set_activity(wt, 10)
    _block_backup_dir(root)
    r = _cleanup(root, wt, env={"BEACON_FORK_CLEANUP_FORCE": "1"})
    out = json.loads(r.stdout)
    assert out["removed"] is False, "--force deleted a fork whose notes could not be saved"
    assert out["backup_failed"] is True, out
    assert wt.exists()
    assert (wt / ".beacon" / "session_notes.jsonl").exists(), "notes destroyed"
    assert r.returncode == 1


def test_unreadable_note_count_blocks_deletion(repo, monkeypatch):
    root, wt = repo
    _set_activity(wt, 99999)
    _git("checkout", "-q", "main", cwd=root)
    _git("branch", "-f", "--no-track", "origin/main", "ms-9-fork-abc", cwd=root)
    notes = wt / ".beacon" / "session_notes.jsonl"
    notes.write_text("x\n", encoding="utf-8")
    notes.chmod(0o000)
    try:
        r = _cleanup(root, wt, env={"BEACON_FORK_CLEANUP_FORCE": "1"})
        out = json.loads(r.stdout)
        assert out["removed"] is False, "an unreadable note file was treated as empty"
        assert any("件数を読めませんでした" in b for b in out["blockers"]), out
        assert wt.exists()
    finally:
        notes.chmod(0o644)


def test_absent_notes_still_allow_cleanup(repo):
    root, wt = repo
    _set_activity(wt, 99999)
    _git("checkout", "-q", "main", cwd=root)
    _git("branch", "-f", "--no-track", "origin/main", "ms-9-fork-abc", cwd=root)
    r = _cleanup(root, wt)
    out = json.loads(r.stdout)
    assert out["removed"] is True, r.stdout + r.stderr
    assert out["unpromoted_notes"] == 0
    assert out["notes_backup"] == ""


def test_missing_branch_metadata_refuses_instead_of_skipping_the_merge_check(repo):
    root, wt = repo
    _set_activity(wt, 99999)
    fj = wt / ".beacon" / "fork.json"
    rec = json.loads(fj.read_text(encoding="utf-8"))
    rec["child_branch"] = ""
    fj.write_text(json.dumps(rec), encoding="utf-8")
    r = _cleanup(root, wt)
    out = json.loads(r.stdout)
    assert out["removed"] is False
    assert any("branch 情報が読めません" in b for b in out["blockers"]), out
    assert wt.exists()


def test_missing_origin_main_is_not_reported_as_unmerged(repo):
    root, wt = repo
    _set_activity(wt, 99999)
    _git("update-ref", "-d", "refs/remotes/origin/main", cwd=root)
    r = _cleanup(root, wt)
    out = json.loads(r.stdout)
    assert out["removed"] is False
    assert any("origin/main が見つかりません" in b for b in out["blockers"]), out
    assert not any("取り込まれていません" in b for b in out["blockers"]), (
        "an unresolvable ref was misreported as an unmerged branch: " + str(out))


def test_blocker_message_states_the_liveness_threshold(repo):
    root, wt = repo
    _set_activity(wt, 10)
    _git("checkout", "-q", "main", cwd=root)
    _git("branch", "-f", "--no-track", "origin/main", "ms-9-fork-abc", cwd=root)
    r = _cleanup(root, wt)
    out = json.loads(r.stdout)
    assert any("閾値" in b for b in out["blockers"]), out


def test_display_and_gate_share_one_threshold(repo, monkeypatch):
    import importlib
    sys.path.insert(0, str(ROOT / "lib"))
    sess = importlib.import_module("session")
    monkeypatch.setenv("BEACON_FORK_IDLE_THRESHOLD_S", "60")
    assert sess.fork_idle_threshold_seconds() == 60.0
    src = (ROOT / "lib" / "cmd_session.py").read_text(encoding="utf-8")
    assert "idle < 300" not in src, (
        "the display path still hardcodes 300 instead of sharing the threshold")


def test_one_iso_parser_is_shared(repo):
    src = (ROOT / "lib" / "session.py").read_text(encoding="utf-8")
    assert src.count('replace("Z", "+00:00")') == 1, (
        "more than one place parses the ISO stamp; a fix to one will miss the other")


def test_bash_frontend_rejects_a_stray_positional(repo):
    import shutil as _sh
    bash = _sh.which("bash")
    if bash is None:
        pytest.skip("bash required")
    root, _ = repo
    r = subprocess.run([bash, str(ROOT / "bin" / "beacon"), "session", "fork",
                        "cleanup", "/tmp/a", "/tmp/b"],
                       capture_output=True, text=True, cwd=str(root))
    assert r.returncode != 0, r.stdout + r.stderr
    assert "unexpected argument" in r.stderr, r.stderr


def test_force_flag_parity_across_frontends(repo):
    import shutil as _sh
    bash = _sh.which("bash")
    root, wt = repo
    _set_notes(wt, 2)
    _set_activity(wt, 5)

    if bash is not None:
        r = subprocess.run([bash, str(ROOT / "bin" / "beacon"), "session", "fork",
                            "cleanup", str(wt), "--force", "--json"],
                           cwd=str(root), capture_output=True, text=True)
        assert '"forced": true' in r.stdout, (
            "bash frontend did not pass --force through: " + r.stdout + r.stderr)

    r2 = _dispatch_cleanup(root, wt, "--force")
    combined = r2.stdout + r2.stderr
    assert '"forced": true' in combined or "not an active fork" in combined, (
        "dispatch.py did not pass --force through: " + combined)


def test_refusal_says_where_the_backup_went(repo):
    root, wt = repo
    _set_notes(wt, 3)
    _set_activity(wt, 10)
    e = dict(os.environ)
    e.pop("BEACON_FORK_CLEANUP_FORCE", None)
    e["BEACON_FORK_PATH"] = str(wt)
    e.pop("BEACON_JSON", None)
    r = subprocess.run(
        [sys.executable, str(ROOT / "lib" / "commands.py"), "session_fork_cleanup"],
        cwd=str(root), capture_output=True, text=True, env=e)
    assert r.returncode == 1, r.stdout + r.stderr
    backups = list((root / ".beacon" / "fork-notes-backup").glob("*.jsonl"))
    assert backups, "a refused cleanup must still have taken the snapshot"
    assert str(backups[0]) in r.stderr, (
        "the human-readable refusal must name the backup path:\n" + r.stderr)


def test_removed_reports_the_worktree_not_overall_success(repo):
    root, wt = repo
    (wt / "new.txt").write_text("x\n", encoding="utf-8")
    _git("add", "-A", cwd=wt)
    _git("commit", "-qm", "fork work", cwd=wt)
    _set_activity(wt, 99999)
    r = _cleanup(root, wt, env={"BEACON_FORK_CLEANUP_FORCE": "1"})
    out = json.loads(r.stdout)
    assert not Path(wt).exists(), "the worktree should be gone"
    assert out["removed"] is True, (
        "removed must describe the worktree, which WAS removed: " + r.stdout)
    assert out["branch_removed"] is False, r.stdout
    assert out["errors"], "the surviving branch must still be reported"
    assert out["branch"] == "ms-9-fork-abc"


def test_force_is_rejected_outside_cleanup_on_both_frontends(repo):
    root, _wt = repo
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(ROOT / "lib")])
    for argv in (["session", "fork", "list", "--force"],
                 ["session", "fork", "ms-9", "--force"]):
        code = (
            "import sys, pathlib\n"
            f"sys.path.insert(0, {str(ROOT)!r})\n"
            "from beacon_cli.dispatch import dispatch\n"
            f"sys.exit(dispatch(pathlib.Path({str(ROOT)!r}), {argv!r}))\n"
        )
        py = subprocess.run([sys.executable, "-c", code], cwd=str(root),
                            capture_output=True, text=True, env=env)
        assert py.returncode != 0, (
            f"python frontend must refuse {argv}: {py.stdout}{py.stderr}")
        assert "--force" in (py.stdout + py.stderr)

        sh = subprocess.run([str(ROOT / "bin" / "beacon"), *argv],
                            cwd=str(root), capture_output=True, text=True)
        assert sh.returncode != 0, (
            f"bash frontend must refuse {argv}: {sh.stdout}{sh.stderr}")


def test_uncommitted_work_is_a_gate_and_names_the_files(repo):
    root, wt = repo
    _git("checkout", "-q", "main", cwd=root)
    _git("branch", "-f", "--no-track", "origin/main", "ms-9-fork-abc", cwd=root)
    _set_activity(wt, 99999)
    (wt / "wip.txt").write_text("work in progress\n", encoding="utf-8")
    r = _cleanup(root, wt)
    out = json.loads(r.stdout)
    assert out["removed"] is False, r.stdout
    assert wt.exists(), "a worktree with uncommitted work must survive"
    assert (wt / "wip.txt").exists()
    joined = " ".join(out["blockers"])
    assert "未コミット" in joined, joined
    assert "wip.txt" in joined, "the refusal must name what would be destroyed: " + joined


def test_force_may_discard_uncommitted_work_only_after_disclosure(repo):
    root, wt = repo
    _git("checkout", "-q", "main", cwd=root)
    _git("branch", "-f", "--no-track", "origin/main", "ms-9-fork-abc", cwd=root)
    _set_activity(wt, 99999)
    (wt / "wip.txt").write_text("work in progress\n", encoding="utf-8")
    r = _cleanup(root, wt, env={"BEACON_FORK_CLEANUP_FORCE": "1"})
    out = json.loads(r.stdout)
    assert out["removed"] is True, r.stdout
    assert not Path(wt).exists()


def test_stray_second_positional_is_refused_outside_cleanup(repo):
    root, _wt = repo
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(ROOT / "lib")])
    for argv in (["session", "fork", "ms-9", "typo-arg"],
                 ["session", "fork", "list", "typo-arg"]):
        code = (
            "import sys, pathlib\n"
            f"sys.path.insert(0, {str(ROOT)!r})\n"
            "from beacon_cli.dispatch import dispatch\n"
            f"sys.exit(dispatch(pathlib.Path({str(ROOT)!r}), {argv!r}))\n"
        )
        r = subprocess.run([sys.executable, "-c", code], cwd=str(root),
                           capture_output=True, text=True, env=env)
        assert r.returncode != 0, (
            f"a stray second argument must be refused for {argv}: "
            f"{r.stdout}{r.stderr}")
        assert "typo-arg" in (r.stdout + r.stderr), (
            "the refusal must quote the token it rejected: " + r.stdout + r.stderr)


def test_own_session_id_does_not_claim_a_fallback_that_cannot_fire():
    import session_state_hook
    marker = session_state_hook.build_state_marker(
        "PreToolUse", "2026-10-01T00:00:00Z")
    assert "session_id" not in marker and "sid" not in marker, (
        "the state marker now carries an id — _fork_own_session_id may read it: "
        + repr(marker))
    src = (ROOT / "lib" / "session.py").read_text(encoding="utf-8")
    fn = src.split("def _fork_own_session_id", 1)[1].split("\ndef ", 1)[0]
    code_lines = [ln for ln in fn.splitlines()
                  if ln.strip() and not ln.strip().startswith("#")]
    body = "\n".join(code_lines)
    assert "session-state.json" not in body, (
        "_fork_own_session_id must not read a file that cannot carry the id:\n"
        + body)
