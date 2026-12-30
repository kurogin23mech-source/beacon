import io
import os
import json
from contextlib import redirect_stdout, redirect_stderr

import pytest

import commands
import commands_shared as cs
import review_spine as rs

ISSUED = "3333333333333333333333333333333333333333"
CUR_HEAD = "4444444444444444444444444444444444444444"
EXPLICIT = "5555555555555555555555555555555555555555"


def _triggers(tmp_path, monkeypatch):
    tdir = tmp_path / "triggers"
    tdir.mkdir(exist_ok=True)
    monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(tdir))
    monkeypatch.setattr(commands, "_get_triggers_dir", lambda: str(tdir))
    return tdir


def test_the_issued_sha_round_trips(tmp_path, monkeypatch):
    _triggers(tmp_path, monkeypatch)
    cs.write_issued_bundle_sha("838", "o/r", "ax", ISSUED)
    assert cs.issued_bundle_sha("838", "o/r", "ax") == ISSUED


def test_the_issued_sha_is_per_review_type(tmp_path, monkeypatch):
    _triggers(tmp_path, monkeypatch)
    cs.write_issued_bundle_sha("838", "o/r", "ax", ISSUED)
    assert cs.issued_bundle_sha("838", "o/r", "maintainability") is None, (
        "ax の印を maintainability が拾っている (種別で分かれていない)")


def test_a_repoless_stamp_is_still_read(tmp_path, monkeypatch):
    _triggers(tmp_path, monkeypatch)
    cs.write_issued_bundle_sha("838", "", "ax", ISSUED)
    assert cs.issued_bundle_sha("838", "o/r", "ax") == ISSUED


def test_a_malformed_stamp_is_not_used(tmp_path, monkeypatch):
    tdir = _triggers(tmp_path, monkeypatch)
    path = cs._issued_bundle_sha_path("838", "o/r", "ax")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("not-a-sha\n")
    assert cs.issued_bundle_sha("838", "o/r", "ax") is None
    assert tdir.exists()


def _run_done(tmp_path, monkeypatch, *, stamp=None, explicit=None,
              gh_heads=None):
    tdir = _triggers(tmp_path, monkeypatch)
    monkeypatch.setattr(cs, "_review_done_dir",
                        lambda: (str(tmp_path / "ledger"), True))
    monkeypatch.setattr(commands, "_record_review_adjudication_decision",
                        lambda *a, **k: None)
    monkeypatch.setattr(commands, "_ci_flip_review_gate_success",
                        lambda *a, **k: None)
    monkeypatch.setattr(cs, "resolve_full_commit_sha", lambda v: (v, ""))

    import _gh_head_stub
    fake = _gh_head_stub.install(monkeypatch, gh_heads or {})

    if stamp:
        cs.write_issued_bundle_sha("838", "o/r", "ax", stamp)
    (tdir / cs.review_due_filename("ax", "838", "o/r")).write_text(
        json.dumps({"review": "ax", "pr_repo": "o/r"}), encoding="utf-8")

    monkeypatch.setenv("BEACON_REVIEW_TYPE", "ax")
    monkeypatch.setenv("BEACON_PR_NUMBER", "838")
    monkeypatch.setenv("BEACON_PR_REPO", "o/r")
    monkeypatch.setenv("BEACON_REVIEW_NO_FINDINGS", "1")
    monkeypatch.delenv("BEACON_REVIEWED_SHA", raising=False)
    if explicit:
        monkeypatch.setenv("BEACON_REVIEWED_SHA", explicit)

    out, err = io.StringIO(), io.StringIO()
    try:
        with redirect_stdout(out), redirect_stderr(err):
            commands.cmd_review_done()
    except SystemExit:
        pass
    return out.getvalue() + err.getvalue(), fake


def test_done_records_the_issued_diff_not_the_current_head(tmp_path, monkeypatch):
    combined, fake = _run_done(tmp_path, monkeypatch, stamp=ISSUED,
                               gh_heads={"838": CUR_HEAD})
    assert ISSUED[:12] in combined, (
        "印の sha を記録していない (いまの head を拾っている):\n" + combined)
    assert CUR_HEAD[:12] not in combined.split("関門がまだ")[0], (
        "記録した差分として、judge が見ていない head を名乗っている:\n" + combined)
    assert "judge に渡した bundle の差分" in combined, (
        "供給源を正しく名乗っていない (『いまの PR head』と誤って呼んでいる):\n"
        + combined)


def test_the_recorded_sha_does_not_depend_on_gh_being_reachable(tmp_path,
                                                               monkeypatch):
    combined, fake = _run_done(tmp_path, monkeypatch, stamp=ISSUED,
                               gh_heads={})
    assert ISSUED[:12] in combined, (
        "gh が答えられないと印の sha を記録できていない "
        "(記録が外部状態に依存している):\n" + combined)
    assert "judge に渡した bundle の差分" in combined, combined


def test_explicit_reviewed_sha_still_wins_over_the_stamp(tmp_path, monkeypatch):
    combined, _fake = _run_done(tmp_path, monkeypatch, stamp=ISSUED,
                                explicit=EXPLICIT,
                                gh_heads={"838": CUR_HEAD})
    assert EXPLICIT[:12] in combined, combined
    assert "--reviewed-sha で明示" in combined, combined


def test_without_a_stamp_it_falls_back_to_gh(tmp_path, monkeypatch):
    combined, fake = _run_done(tmp_path, monkeypatch, stamp=None,
                               gh_heads={"838": CUR_HEAD})
    assert CUR_HEAD[:12] in combined, combined
    assert fake.calls, "印が無いのに gh を聞いていない (fallback が死んでいる)"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))


class _FakeRun:
    def __init__(self, code):
        self.code = code

    def __call__(self, argv, **kw):
        import types
        return types.SimpleNamespace(returncode=self.code, stdout="", stderr="")


@pytest.mark.parametrize("code,expected", [
    (0, True),
    (1, False),
    (128, None),
    (2, None),
])
def test_is_ancestor_translates_exit_codes_into_three_values(monkeypatch, code,
                                                             expected):
    import subprocess as _sp
    monkeypatch.setattr(_sp, "run", _FakeRun(code))
    assert cs.sha_is_ancestor_of("a" * 40, "b" * 40) is expected


def test_an_unreachable_explicit_sha_is_disclosed_not_refused(monkeypatch,
                                                              tmp_path):
    monkeypatch.setattr(cs, "resolve_full_commit_sha", lambda v: (v, ""))
    monkeypatch.setattr(cs, "resolve_pr_head",
                        lambda *a, **k: ("c" * 40, "OPEN", ""))
    monkeypatch.setattr(cs, "sha_is_ancestor_of", lambda *a, **k: False)
    out = cs.resolve_reviewed_sha_for_done(
        explicit=EXPLICIT, pr_number="838", pr_repo="o/r", review_type="ax")
    assert not out["fatal"], "辿れないだけで拒否している: %r" % (out["fatal"],)
    assert out["sha"] == EXPLICIT and out["source"] == "explicit"
    assert any("辿れません" in n for n in out["notes"]), out["notes"]


def test_an_undeterminable_ancestry_says_nothing(monkeypatch):
    monkeypatch.setattr(cs, "resolve_full_commit_sha", lambda v: (v, ""))
    monkeypatch.setattr(cs, "resolve_pr_head",
                        lambda *a, **k: ("c" * 40, "OPEN", ""))
    monkeypatch.setattr(cs, "sha_is_ancestor_of", lambda *a, **k: None)
    out = cs.resolve_reviewed_sha_for_done(
        explicit=EXPLICIT, pr_number="838", pr_repo="o/r", review_type="ax")
    assert not any("辿れません" in n for n in out["notes"]), (
        "比較できていないのに「辿れません」と断定した: %r" % (out["notes"],))


def test_the_stamps_are_cleared_when_the_pr_is_resolved(tmp_path, monkeypatch):
    tdir = _triggers(tmp_path, monkeypatch)
    monkeypatch.setattr(cs, "forget_review_done_across_worktrees",
                        lambda *a, **k: None)
    cs.write_issued_bundle_sha("838", "o/r", "ax", ISSUED)
    cs.write_issued_bundle_sha("838", "o/r", "maintainability", ISSUED)
    cs.write_reviewed_marker("838", "o/r", ISSUED)
    assert cs.issued_bundle_sha_paths("838"), "前提: 印が在る"

    cs._clear_pr_open_review_triggers("838", "o/r")

    leftover = {p for p in cs.issued_bundle_sha_paths("838")}
    assert not leftover, (
        "PR が解決したのに印が残っている (trigger dir が育ち続ける): %r"
        % (sorted(leftover),))


def test_the_stamp_sweep_covers_retired_review_types(tmp_path, monkeypatch):
    tdir = _triggers(tmp_path, monkeypatch)
    monkeypatch.setattr(cs, "forget_review_done_across_worktrees",
                        lambda *a, **k: None)
    cs.write_issued_bundle_sha("838", "o/r", "a-retired-review-type", ISSUED)
    assert cs.issued_bundle_sha_paths("838"), "前提: 引退種別の印が在る"

    cs._clear_pr_open_review_triggers("838", "o/r")

    assert not cs.issued_bundle_sha_paths("838"), (
        "引退した種別の印が取り残された (registry から組み立てている)")


def test_issuing_a_pr_bundle_carries_the_head_and_writes_the_stamp(tmp_path,
                                                                   monkeypatch):
    import io
    from contextlib import redirect_stdout

    tdir = _triggers(tmp_path, monkeypatch)
    head = "7" * 40
    monkeypatch.setattr(
        commands, "_pr_diff_collection",
        lambda pr, pr_repo, gaps: (["git", "diff"], "o/r#838", "o/r", head))
    monkeypatch.setattr(commands, "_collect_change_diff",
                        lambda *a, **k: "diff --git a/x b/x\n")
    monkeypatch.setenv("BEACON_REVIEW_TYPE", "ax")
    monkeypatch.setenv("BEACON_PR", "838")
    monkeypatch.setenv("BEACON_PR_REPO", "o/r")
    monkeypatch.delenv("BEACON_DIFF_REF", raising=False)
    monkeypatch.delenv("BEACON_TARGET_ID", raising=False)
    monkeypatch.delenv("BEACON_MODE", raising=False)

    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            commands.cmd_review_context()
    except SystemExit:
        pass
    raw = buf.getvalue().strip()
    assert raw, "bundle が出ていない"
    bundle = json.loads(raw.splitlines()[-1])

    assert bundle.get("head_sha") == head, (
        "bundle が head を載せていない (収集分岐の束縛が届いていない): %r"
        % (bundle.get("head_sha"),))
    assert cs.issued_bundle_sha("838", "o/r", "ax") == head, (
        "発行したのに印が書かれていない (review done が既定で gh に戻る)")
    assert tdir.exists()
