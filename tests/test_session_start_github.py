"""scripts/session-start-github.py — PR と Issue の見落としを、黙らずに知らせる (ms-67 e-7599)。"""

import importlib.util
import os

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SPEC = importlib.util.spec_from_file_location(
    "ss_github", os.path.join(REPO, "scripts", "session-start-github.py"))
mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(mod)


def _entry(eid, number, status="in_review", review="pending", repo="o/r"):
    url = f"https://github.com/{repo}/pull/{number}" if repo else str(number)
    return {"id": eid, "type": "pr", "status": status, "description": f"d-{eid}",
            "meta": {"url": url, "pr_number": number, "review_status": review}}


def _data(*entries):
    # PR の記録はタスクの下に入ることもある
    return {"milestones": [{"id": "ms-1", "entries": [{"id": "e-0", "type": "task", "entries": list(entries)}]}]}


def _pr(number, state="OPEN", repo="o/r"):
    return {"number": number, "title": f"t{number}", "state": state, "author": {"login": "u"},
            "url": f"https://github.com/{repo}/pull/{number}"}


def _text(data, prs):
    return "\n".join(line for section in mod.pr_sections(data, prs) for line in section)


def test_unrecorded_open_pr():
    text = _text(_data(_entry("e-1", 1, review="approved")), [_pr(1), _pr(2)])
    assert "未記録のPR" in text and "PR#2" in text and "PR#1:" not in text


def test_same_number_in_another_repository_is_not_recorded():
    assert "未記録のPR" in _text(_data(_entry("e-1", 1, repo="o/other")), [_pr(1)])
    assert "未記録のPR" not in _text(_data(_entry("e-1", 1, repo="")), [_pr(1)])


def test_finished_on_github_is_reported_and_not_sent_to_review():
    text = _text(_data(_entry("e-1", 1), _entry("e-2", 2), _entry("e-3", 3, status="done")),
                 [_pr(1, "MERGED"), _pr(2, "CLOSED"), _pr(3, "MERGED")])
    assert "[e-1]" in text and "merged" in text and "[e-2]" in text and "closed" in text
    assert "e-3" not in text and "レビュー待ち" not in text


def test_waiting_for_review_only_when_open_on_github():
    broken = _entry("e-9", None)
    data = _data(_entry("e-1", 1), _entry("e-2", 999), broken, _entry("e-3", 3, status="cancelled"))
    text = _text(data, [_pr(1), _pr(3)])
    assert "レビュー待ち" in text and "[e-1]" in text
    listed = text.split("⚠")[0]
    assert not any(eid in listed for eid in ("e-2", "e-9", "e-3"))
    # 確かめられない途中の記録は、消さずに件数と id で知らせる
    assert "2 件" in text and "e-2" in text and "e-9" in text and "e-3" not in text


def test_waiting_is_still_shown_when_github_could_not_be_asked():
    text = _text(_data(_entry("e-1", 1), _entry("e-9", None)), None)
    assert "未確認" in text and "[e-1]" in text and "e-9" not in text and "未記録" not in text


def test_another_repository_is_kept_as_unchecked():
    """今のリポジトリの一覧に無いだけの記録を、消したり、終わった扱いにしたりしない。"""
    text = _text(_data(_entry("e-1", 1, repo="o/other")), [_pr(1, "MERGED")])
    assert "未確認" in text and "[e-1]" in text and "(o/other)" in text
    assert "クローズ/マージ済み" not in text and mod.WAITING_HEADING not in text


def test_finished_section_lists_exactly_what_pr_sync_moves():
    data = _data(_entry("e-1", 1), _entry("e-2", 2, status="done"), _entry("e-3", 3, repo="o/other"),
                 _entry("e-4", 4), _entry("e-5", 4))
    prs = [_pr(1, "MERGED"), _pr(2, "CLOSED"), _pr(3, "MERGED"), _pr(4, "MERGED")]
    moves = {a["entry_id"] for a in mod.core.plan_pr_sync(data, prs) if a["action"] in ("merge", "close")}
    shown = [line for sec in mod.pr_sections(data, prs) if sec[0].startswith("クローズ") for line in sec]
    assert moves == {eid for eid in ("e-1", "e-2", "e-3", "e-4", "e-5") if any(f"[{eid}]" in x for x in shown)}
    assert "e-1" in moves and "e-3" not in moves


def test_pr_sync_does_not_apply_another_repositorys_state():
    data = _data(_entry("e-1", 7, repo="O/Plugin"), _entry("e-2", 8, repo="O/R"), _entry("e-3", 9, repo=""))
    plan = {a["entry_id"]: a for a in mod.core.plan_pr_sync(
        data, [_pr(7, "MERGED"), _pr(8, "MERGED"), _pr(9, "MERGED")])}
    assert plan["e-1"]["action"] == "other_repo" and "O/Plugin" in plan["e-1"]["reason"]
    # 大文字小文字の違いと、リポジトリが分からない記録は、これまでどおり合わせる
    assert plan["e-2"]["action"] == plan["e-3"]["action"] == "merge"


def test_another_repository_is_never_called_aligned(capsys):
    import cmd_pr
    data = _data(_entry("e-1", 7, repo="o/plugin"))
    plan = mod.core.plan_pr_sync(data, [_pr(8)])
    cmd_pr._print_pr_sync_outcome(plan, mod.core.apply_pr_sync(data, plan))
    cmd_pr._print_pr_sync_plan(plan)
    out = capsys.readouterr().out
    assert "aligned" not in out and "整合しています" not in out and "取得件数" not in out
    assert out.count("[e-1]") == 2


def test_every_unmatched_kind_can_still_repair_the_record_shape():
    """別リポジトリの URL を当てずに、番号の形だけを揃える。"""
    entry = _entry("e-1", 7, repo="o/plugin")
    entry["meta"].update(url="7", pr_repo="o/plugin")
    act = mod.core.plan_pr_sync(_data(entry), [_pr(7, "MERGED")])[0]
    assert act["action"] == "other_repo" and act["needs_repair"] and act["canonical_url"] is None


def test_duplicates_that_sync_will_not_move_are_not_dropped():
    text = _text(_data(_entry("e-1", 7), _entry("e-2", 7)), [_pr(7, "MERGED")])
    assert "2 件" in text and "e-1" in text and "e-2" in text and "クローズ/マージ済み" not in text


def test_waiting_older_than_the_fetched_list_is_unchecked():
    assert mod.UNCHECKED_HEADING in _text(_data(_entry("e-1", 1)), [_pr(5)])


def test_issues_are_capped():
    data = {"milestones": [{"entries": [{"id": "e-1", "type": "task", "meta": {"issue_number": 1}}]}]}
    lines = mod.issue_section(data, [{"number": n, "title": "x"} for n in range(1, 6)])
    assert len(lines) == 4 and "#2" in lines[1] and "他2件" in lines[-1]
    assert mod.issue_section(data, [{"number": 1, "title": "x"}]) == []


@pytest.fixture
def project(tmp_path, monkeypatch):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text("{}")
    (tmp_path / "sub").mkdir()
    monkeypatch.chdir(tmp_path / "sub")
    monkeypatch.setattr(mod, "_find_root", lambda: str(tmp_path))
    monkeypatch.setattr(mod, "_load_project", lambda: _data())
    monkeypatch.setattr(mod, "_remote_urls", lambda: ["https://github.com/o/r"])
    monkeypatch.setattr(mod.gh_port, "pr_list_all", lambda: [])
    monkeypatch.setattr(mod.gh_port, "issue_list", lambda _state: [])
    return monkeypatch


def _raise(exc):
    def fail(*_a):
        raise exc
    return fail


def test_nothing_missed_prints_nothing(project, capsys):
    assert mod.main() == 0 and capsys.readouterr().out == ""


@pytest.mark.parametrize("name,what", [("pr_list_all", "PR"), ("issue_list", "Issue")])
def test_a_failure_is_said_not_hidden(project, capsys, name, what):
    project.setattr(mod.gh_port, name, _raise(RuntimeError("HTTP 502\nsecond line")))
    assert mod.main() == 0
    out = capsys.readouterr().out
    assert f"GitHub の {what} を確認できませんでした" in out and "HTTP 502 second line" in out


def test_missing_gh_is_said(project, capsys):
    project.setattr(mod.gh_port, "pr_list_all", _raise(FileNotFoundError("gh")))
    mod.main()
    assert "gh コマンドが見つかりません" in capsys.readouterr().out


def test_unreadable_project_is_said(project, capsys):
    project.setattr(mod, "_load_project", _raise(ValueError("boom")))
    assert mod.main() == 0 and "boom" in capsys.readouterr().out


@pytest.mark.parametrize("urls", [[], ["https://gitlab.com/a/b.git", "git@bitbucket.org:a/b.git"]])
def test_github_is_not_asked_where_it_is_not_used(project, capsys, urls):
    project.setattr(mod, "_remote_urls", lambda: urls)
    project.setattr(mod.gh_port, "pr_list_all", _raise(AssertionError("聞いた")))
    project.setattr(mod.gh_port, "issue_list", _raise(AssertionError("聞いた")))
    mod.main()
    assert capsys.readouterr().out == ""
    # 記録で分かるレビュー待ちは、それでも出す
    project.setattr(mod, "_load_project", lambda: _data(_entry("e-1", 1)))
    mod.main()
    out = capsys.readouterr().out
    assert "[e-1]" in out and "確認していません" in out


@pytest.mark.parametrize("url", ["git@github-work:o/r.git", "https://git.example.com/o/r", "ssh://git@ghe.corp:22/o/r"])
def test_a_host_we_cannot_rule_out_is_asked_and_its_failure_is_said(project, capsys, url):
    """SSH の別名でも gh は「GitHub ではない」と同じ文言で断る。黙ると見落としが無いように読める。"""
    project.setattr(mod, "_remote_urls", lambda: [url])
    project.setattr(mod.gh_port, "pr_list_all", _raise(RuntimeError(
        "none of the git remotes configured for this repository point to a known GitHub host")))
    mod.main()
    assert "確認できませんでした" in capsys.readouterr().out


def test_gh_runs_at_the_project_root_like_the_commands_it_suggests(project, capsys, tmp_path):
    """beacon issue import などはルートで動く。別のフォルダのリポジトリの番号を案内しない。"""
    seen = []
    project.setattr(mod.gh_port, "pr_list_all", lambda: seen.append(os.getcwd()) or [])
    mod.main()
    assert seen == [str(tmp_path)]


def test_every_sync_kind_has_a_decided_treatment():
    assert mod.HANDLED_KINDS == set(mod.core.PR_SYNC_ACTION_KINDS) - {"duplicate"}


def test_a_renamed_repository_does_not_invite_a_second_record():
    text = _text(_data(_entry("e-1", 1, repo="o/old-name")), [_pr(1)])
    assert "[e-1]" in text and "改名" in text and "beacon pr add" not in text


def test_repository_names_ignore_case_everywhere():
    import cmd_pr
    assert mod.core.same_repo("O/R", "o/r") and not mod.core.same_repo("", "")
    assert cmd_pr._classify_repo_match("O/R", "o/r") == cmd_pr.REPO_SAME
    plan = mod.core.plan_pr_sync(_data(_entry("e-1", 7, repo="O/R"), _entry("e-2", 7)), [_pr(7, "MERGED")])
    assert "duplicate" in {a["action"] for a in plan} and "merge" not in {a["action"] for a in plan}


@pytest.mark.parametrize("path", ["skills/beacon-session-start.md", "shared/skills/beacon-session-start/SKILL.md"])
def test_skill_calls_the_script_and_never_gh_directly(path):
    with open(os.path.join(REPO, path), encoding="utf-8") as f:
        text = f.read()
    assert "scripts/session-start-github.py" in text
    assert "\ngh pr list" not in text and "\ngh issue list" not in text


def test_review_nudges_read_open_prs_through_the_port(monkeypatch):
    """促しの側も同じ port を通るので、GraphQL が使えない環境でも動く。"""
    import cmd_trigger
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BEACON_TEST_MODE", raising=False)
    monkeypatch.setattr(cmd_trigger.shutil, "which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(mod.gh_port, "pr_list_open", lambda: [{**_pr(7), "headRefOid": "a" * 40}])
    monkeypatch.setattr(cmd_trigger, "_get_triggers_dir", lambda: "/nonexistent")
    monkeypatch.setattr(cmd_trigger, "nudge_types_to_fire_for_pr", lambda *_a: [("ax", "AX")])
    fired = []
    monkeypatch.setattr(cmd_trigger, "_fire_review_due_for_pr",
                        lambda tid, _label, num, *_a, pr_repo: fired.append((tid, num, pr_repo)))
    cmd_trigger._auto_fire_pr_open_review_triggers_for_open_prs()
    assert fired == [("ax", "7", "o/r")]


@pytest.mark.parametrize("fetch,says", [(_raise(RuntimeError("HTTP 502")), "HTTP 502"), (lambda: [], "no PRs")])
def test_pr_sync_tells_a_failure_from_an_empty_list(monkeypatch, capsys, fetch, says):
    import cmd_pr
    monkeypatch.delenv("BEACON_JSON", raising=False)
    monkeypatch.setattr(mod.gh_port, "pr_list_all", fetch)
    cmd_pr.cmd_pr_sync()
    assert says in capsys.readouterr().err


@pytest.mark.parametrize("path", ["skills/beacon-session-start.md", "shared/skills/beacon-session-start/SKILL.md"])
def test_skill_names_the_headings_it_acts_on(path):
    with open(os.path.join(REPO, path), encoding="utf-8") as f:
        text = f.read()
    assert f"`{mod.WAITING_HEADING}`" in text and f"`{mod.UNCHECKED_HEADING}`" in text
