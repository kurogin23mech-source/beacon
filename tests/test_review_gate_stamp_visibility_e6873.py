from __future__ import annotations

import os
import subprocess
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands
import _pr_obligations_stub


def _all_types_done_at(monkeypatch, sha):
    return _pr_obligations_stub.install_satisfied_at(monkeypatch, commands, sha)


def _run_flip(monkeypatch, capsys, *, env_on=True, remote_sha="aaaa111",
              local_sha="aaaa111", script_rc=0, raise_on=None):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "1" if env_on else "0")
    _all_types_done_at(monkeypatch, remote_sha)

    def fake_run(argv, **kw):
        if raise_on and raise_on in " ".join(argv):
            raise OSError("boom")
        if argv[:2] == ["git", "rev-parse"]:
            return types.SimpleNamespace(stdout=local_sha, stderr="", returncode=0)
        return types.SimpleNamespace(
            stdout="", stderr="" if script_rc == 0 else "403 forbidden",
            returncode=script_rc)

    monkeypatch.setattr(commands.subprocess, "run", fake_run)
    commands._ci_flip_review_gate_success("786", "o/r", remote_sha)
    cap = capsys.readouterr()
    return cap.out + cap.err


def _run_done_with_unresolvable_head(monkeypatch, capsys, *, gh_error):
    import commands_shared as cs
    monkeypatch.setattr(cs, "resolve_pr_head",
                        lambda pr, repo="": ("", "", gh_error))
    monkeypatch.setattr(commands, "resolve_pr_head",
                        lambda pr, repo="": ("", "", gh_error))
    monkeypatch.setattr(commands, "_pr_open_review_nudge_pending_types",
                        lambda pr, repo="": ["ax"])
    monkeypatch.setattr(commands, "_clear_review_due_for_pr",
                        lambda *a, **k: None)
    monkeypatch.setattr(commands, "_record_review_adjudication_decision",
                        lambda *a, **k: None)
    monkeypatch.setattr(commands, "record_review_done_across_worktrees",
                        lambda *a, **k: cs.RECORDED_SHARED)
    monkeypatch.setattr(commands, "_read_review_done_ledger", lambda: {})
    monkeypatch.setenv("BEACON_REVIEW_TYPE", "ax")
    monkeypatch.setenv("BEACON_PR_NUMBER", "786")
    monkeypatch.setenv("BEACON_PR_REPO", "o/r")
    monkeypatch.setenv("BEACON_REVIEW_NO_FINDINGS", "1")
    monkeypatch.delenv("BEACON_REVIEWED_SHA", raising=False)
    try:
        commands.cmd_review_done()
    except SystemExit:
        pass
    cap = capsys.readouterr()
    return cap.out + cap.err


def test_the_stamp_says_which_sha_it_stamped(monkeypatch, capsys):
    out = _run_flip(monkeypatch, capsys)
    assert "✓" in out and "aaaa111" in out, (
        "押せたことと対象の sha を言っていない:\n" + out)


def test_an_unpushed_head_is_refused_not_stamped_on_the_stale_sha(monkeypatch, capsys):
    out = _run_flip(monkeypatch, capsys, remote_sha="old1111", local_sha="new2222")
    assert "押していません" in out, "押さずに断っていない:\n" + out
    assert "old1111" in out and "new2222" in out, (
        "どちらが手元でどちらが GitHub かを示していない:\n" + out)
    assert "git push" in out and "review-gate-ci.py" in out, (
        "回復の手順を出していない:\n" + out)
    assert "二重" in out, "review done の再実行が二重記録になる旨を言っていない:\n" + out


def test_the_opt_out_path_still_says_the_gate_was_not_touched(monkeypatch, capsys):
    out = _run_flip(monkeypatch, capsys, env_on=False)
    assert "触っていません" in out, out
    assert "BEACON_REVIEW_GATE_CI" in out, "どうすれば押せるかを言っていない:\n" + out


def test_a_failing_stamp_script_is_reported_with_a_recovery_command(monkeypatch, capsys):
    out = _run_flip(monkeypatch, capsys, script_rc=1)
    assert "⚠" in out and "押せませんでした" in out, out
    assert "403 forbidden" in out, "失敗の理由を伝えていない:\n" + out
    assert "--sha aaaa111" in out, "手で押すコマンドを出していない:\n" + out


def test_a_missing_remote_head_is_reported_upstream(monkeypatch, capsys):
    out = _run_done_with_unresolvable_head(
        monkeypatch, capsys, gh_error="gh の応答に headRefOid がありません")
    assert "pin できませんでした" in out, out
    assert "headRefOid" in out, "取れなかった理由を伝えていない:\n" + out
    assert "--reviewed-sha" in out, "回復の手段を出していない:\n" + out


def test_the_sha_lookup_blowing_up_is_reported_upstream(monkeypatch, capsys):
    out = _run_done_with_unresolvable_head(
        monkeypatch, capsys, gh_error="OSError: boom")
    assert "pin できませんでした" in out and "boom" in out, out


def test_the_stamp_refuses_and_says_so_when_no_sha_was_pinned(monkeypatch, capsys):
    out = _run_flip(monkeypatch, capsys, remote_sha="")
    assert "押していません" in out and "pin できていません" in out, out
    assert "--reviewed-sha" in out, "回復経路を出していない:\n" + out


def test_no_path_through_the_stamp_is_silent(monkeypatch, capsys):
    cases = {
        "ok": dict(),
        "env off": dict(env_on=False),
        "unpushed": dict(remote_sha="old1111", local_sha="new2222"),
        "script failed": dict(script_rc=1),
        "no remote head": dict(remote_sha=""),
        "lookup raised": dict(raise_on="gh pr"),
    }
    silent = []
    for label, kw in cases.items():
        out = _run_flip(monkeypatch, capsys, **kw)
        if not out.strip():
            silent.append(label)
    assert not silent, (
        "無言の経路があります (読み手は印が押されたか知れません): " + repr(silent))
