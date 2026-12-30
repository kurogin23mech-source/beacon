import json

import commands_shared as cs
import review_spine as rs

HEAD = "1" * 40
NEXT = "2" * 40


def _env(tmp_path, monkeypatch):
    tdir = tmp_path / "triggers"
    tdir.mkdir(exist_ok=True)
    monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(tdir))
    import cmd_trigger
    monkeypatch.setattr(cmd_trigger, "_get_triggers_dir", lambda: str(tdir),
                        raising=False)
    return tdir


def _seed_nudges(tdir, pr="838", repo="o/r"):
    for t in rs.required_pr_open_review_types():
        (tdir / cs.review_due_filename(t, pr, repo)).write_text(
            json.dumps({"review": t, "pr_repo": repo}), encoding="utf-8")
    return sorted(p.name for p in tdir.iterdir())


def _pr(head, pr="838", repo="o/r"):
    return [{"number": pr, "title": "t", "headRefOid": head,
             "url": f"https://github.com/{repo}/pull/{pr}"}]


def test_a_nudge_is_retired_once_it_no_longer_blocks(tmp_path, monkeypatch):
    import cmd_trigger
    tdir = _env(tmp_path, monkeypatch)
    _seed_nudges(tdir)
    monkeypatch.setattr(cmd_trigger, "pr_review_obligations",
                        lambda num, repo="", **kw: {
                            "resolved": True, "passed": True, "owed": [],
                            "head_sha": HEAD, "pr_state": "OPEN"})
    cmd_trigger._retire_satisfied_pr_review_nudges(_pr(HEAD))
    assert list(tdir.iterdir()) == [], (
        "関門を止めていないのに促しが残った: "
        + str(sorted(p.name for p in tdir.iterdir())))


def test_a_nudge_stays_while_it_still_blocks(tmp_path, monkeypatch):
    import cmd_trigger
    tdir = _env(tmp_path, monkeypatch)
    _seed_nudges(tdir)
    still = rs.required_pr_open_review_types()[:1]
    monkeypatch.setattr(cmd_trigger, "pr_review_obligations",
                        lambda num, repo="", **kw: {
                            "resolved": True, "passed": False,
                            "owed": list(still), "head_sha": HEAD,
                            "pr_state": "OPEN"})
    cmd_trigger._retire_satisfied_pr_review_nudges(_pr(HEAD))
    left = sorted(p.name for p in tdir.iterdir())
    assert len(left) == len(still), left
    assert still[0] in left[0], left


def test_an_unknown_head_leaves_the_nudge_alone(tmp_path, monkeypatch):
    import cmd_trigger
    tdir = _env(tmp_path, monkeypatch)
    before = _seed_nudges(tdir)
    called = {"n": 0}

    def _boom(*a, **k):
        called["n"] += 1
        raise AssertionError("head 不明なのに導出を呼んだ")

    monkeypatch.setattr(cmd_trigger, "pr_review_obligations", _boom)
    cmd_trigger._retire_satisfied_pr_review_nudges(_pr(""))
    assert sorted(p.name for p in tdir.iterdir()) == before
    assert called["n"] == 0


def test_leaving_a_nudge_for_an_unknown_head_is_disclosed(tmp_path, monkeypatch,
                                                          capsys):
    import cmd_trigger
    tdir = _env(tmp_path, monkeypatch)
    _seed_nudges(tdir)
    monkeypatch.setattr(cmd_trigger, "pr_review_obligations",
                        lambda *a, **k: {})
    cmd_trigger._retire_satisfied_pr_review_nudges(_pr(""))
    err = capsys.readouterr().err
    assert "据え置き" in err and "確かめられず" in err, err


def test_an_unresolved_obligation_leaves_the_nudge_alone(tmp_path, monkeypatch):
    import cmd_trigger
    tdir = _env(tmp_path, monkeypatch)
    before = _seed_nudges(tdir)
    monkeypatch.setattr(cmd_trigger, "pr_review_obligations",
                        lambda num, repo="", **kw: {
                            "resolved": False, "passed": False, "owed": [],
                            "head_sha": "", "pr_state": "OPEN"})
    cmd_trigger._retire_satisfied_pr_review_nudges(_pr(HEAD))
    assert sorted(p.name for p in tdir.iterdir()) == before


def test_another_repository_is_not_touched(tmp_path, monkeypatch):
    import cmd_trigger
    tdir = _env(tmp_path, monkeypatch)
    t0 = rs.required_pr_open_review_types()[0]
    (tdir / cs.review_due_filename(t0, "838", "other/app")).write_text(
        json.dumps({"review": t0, "pr_repo": "other/app"}), encoding="utf-8")
    monkeypatch.setattr(cmd_trigger, "pr_review_obligations",
                        lambda num, repo="", **kw: {
                            "resolved": True, "passed": True, "owed": [],
                            "head_sha": HEAD, "pr_state": "OPEN"})
    cmd_trigger._retire_satisfied_pr_review_nudges(_pr(HEAD))
    assert len(list(tdir.iterdir())) == 1, "別リポジトリの促しを消した"


def test_the_tick_wires_both_directions(monkeypatch):
    import inspect
    import cmd_trigger
    src = inspect.getsource(cmd_trigger.cmd_trigger_tick)
    assert "_auto_fire_pr_open_review_triggers_for_open_prs" in src
    assert "_retire_satisfied_pr_review_nudges" in src, (
        "促しを下げる側が tick に配線されていない")
    assert "_open_prs" in src, "gh の結果を共有していない (head を 2 回聞く形)"
