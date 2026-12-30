import json

import pytest

import cmd_trigger
import commands_shared as cs
import review_spine as rs

HEAD = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
NEXT = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
PR, REPO = "838", "o/r"


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    tdir = tmp_path / "triggers"
    tdir.mkdir()
    monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(tdir))
    monkeypatch.setattr(cmd_trigger, "_get_triggers_dir", lambda: str(tdir))
    monkeypatch.setattr(cs, "_review_done_dir",
                        lambda: (str(tmp_path / "ledger"), True))
    return tdir


def _required():
    return list(rs.required_pr_open_review_types())


def _record(review_type, sha):
    cs.record_review_done_across_worktrees(
        review_type, PR, REPO, reviewed_sha=sha)


def _fired(tdir):
    out = set()
    for fn in tdir.iterdir():
        p = cs.parse_review_due_filename(fn.name)
        if p is not None and p[1] == PR and p[2] == REPO:
            out.add(p[0])
    return out


def _write_nudge(tdir, review_type):
    (tdir / cs.review_due_filename(review_type, PR, REPO)).write_text(
        json.dumps({"review": review_type, "pr_repo": REPO}), encoding="utf-8")


def test_a_type_reviewed_at_an_old_head_is_raised_again(_isolated):
    required = _required()
    assert len(required) >= 2, "この試験は必須種別が 2 つ以上あることを前提にする"
    done_type, pending_type = required[0], required[1]

    _record(done_type, HEAD)
    _write_nudge(_isolated, pending_type)

    to_fire = cmd_trigger.nudge_types_to_fire_for_pr(
        PR, REPO, NEXT, {pending_type})

    assert to_fire is not None, "導出が使えずに旧経路へ退いた (前提が崩れている)"
    fired_types = {t for t, _label in to_fire}
    assert done_type in fired_types, (
        "古い head に対する実施しかないのに、その種別の促しが復活していない "
        "(全か無かの判定が残っている): %r" % (fired_types,))
    assert pending_type not in fired_types, (
        "まだ促しが残っている種別を二重に発火しようとしている: %r" % (fired_types,))


def test_nothing_is_raised_when_every_type_covers_the_current_head(_isolated):
    for t in _required():
        _record(t, NEXT)
    to_fire = cmd_trigger.nudge_types_to_fire_for_pr(PR, REPO, NEXT, set())
    assert to_fire == [], (
        "いまの head に対して充足しているのに促しを足そうとしている: %r" % (to_fire,))


def test_a_fresh_pr_raises_every_required_type(_isolated):
    to_fire = cmd_trigger.nudge_types_to_fire_for_pr(PR, REPO, NEXT, set())
    assert to_fire is not None
    assert {t for t, _l in to_fire} == set(_required())


def test_an_unknown_head_still_raises(_isolated):
    for t in _required():
        _record(t, NEXT)
    to_fire = cmd_trigger.nudge_types_to_fire_for_pr(PR, REPO, "", set())
    assert to_fire, (
        "head 不明なのに促しを 1 件も足さなかった (沈黙する側に倒れている)")


def test_a_broken_derivation_falls_back_instead_of_going_silent(monkeypatch,
                                                                _isolated):
    def _boom(*a, **k):
        raise RuntimeError("derivation unavailable")
    monkeypatch.setattr(cmd_trigger, "pr_review_obligations", _boom)
    assert cmd_trigger.nudge_types_to_fire_for_pr(PR, REPO, NEXT, set()) is None


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
