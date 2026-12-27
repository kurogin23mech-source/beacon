"""GraphQL を通さない環境でも、PR の head を確かめて取り込めること。

クラウドの Claude Code は GitHub の GraphQL を断り、REST だけを通す。``gh pr view`` / ``gh pr merge`` は GraphQL を使うので、
独立レビューの関門が「head を確かめられない」で閉じたままになり、レビュー済みの PR も ``beacon pr merge`` で取り込めなかった。

固定する契約:
1. 断りの理由が GraphQL のときだけ REST に替える。ほかの失敗は言い換えない
2. 取り込む版 (sha) の固定は、どちらの経路でも外れない。``--auto`` は付けない
3. GitHub の側の守り (必須の試験・承認) を REST で飛び越えない。管理者の鍵だと、REST の取り込みは揃っていなくても通る
"""

import json
import types

import pytest

import gh_port

SHA = "a" * 40
REFUSED = "HTTP 403: GitHub GraphQL is not available from Claude Code sessions; use the REST API"
# gh pr merge の断りは、gh pr view と書き出しが違う (2026-12-25 の実物の頭)
REFUSED_MERGE = ('non-200 OK status code: 403 Forbidden body: "{\\"message\\":\\"GitHub GraphQL is not available from '
                 'Claude Code sessions; use the REST API (gh api repos/{owner}/{repo}/...)')
MERGE = ["gh", "pr", "merge", "7", "--merge", "--match-head-commit", SHA, "--repo", "o/r"]


@pytest.fixture
def gh(monkeypatch):
    """subprocess.run を差し替える。答えは (rc, stdout, stderr) を順に。頼まれた argv を返す。"""
    asked = []

    def answers(*todo):
        todo = list(todo)

        def run(argv, **_kw):
            asked.append(list(argv))
            rc, out, err = todo.pop(0)
            return types.SimpleNamespace(returncode=rc, stdout=out, stderr=err)
        monkeypatch.setattr(gh_port.subprocess, "run", run)
        return asked
    return answers


def _pull(**over):
    return json.dumps({"head": {"sha": SHA}, "state": "open", "merged": False,
                       "html_url": "https://github.com/o/r/pull/7", **over})


@pytest.mark.parametrize("over,state", [({}, "OPEN"), ({"state": "closed"}, "CLOSED"),
                                        ({"state": "closed", "merged": True}, "MERGED")])
def test_head_falls_back_to_rest(gh, over, state):
    asked = gh((1, "", REFUSED), (0, _pull(**over), ""))
    got = gh_port.SubprocessGhAdapter().pr_head("7", "o/r")
    assert got == {"headRefOid": SHA, "state": state, "url": "https://github.com/o/r/pull/7"}
    assert asked[1] == ["gh", "api", "repos/o/r/pulls/7"]
    # 片方の経路にだけ鍵を足すと、GraphQL が使えない環境でだけ黙って空になる
    assert set(got) == set(gh_port.PR_HEAD_FIELDS) == set(asked[0][-3].split(","))


def test_empty_repo_means_the_current_folder(gh):
    asked = gh((1, "", REFUSED), (0, _pull(), ""))
    gh_port.SubprocessGhAdapter().pr_head("7")
    assert asked[1][-1] == "repos/{owner}/{repo}/pulls/7"


def test_head_wants_a_number_when_graphql_is_gone(gh):
    asked = gh((1, "", REFUSED))
    with pytest.raises(RuntimeError, match="番号で渡して"):
        gh_port.SubprocessGhAdapter().pr_head("https://github.com/o/r/pull/7")
    assert len(asked) == 1


def test_graphql_answer_is_used_as_is(gh):
    asked = gh((0, json.dumps({"headRefOid": SHA, "state": "OPEN", "url": "u"}), ""))
    assert gh_port.SubprocessGhAdapter().pr_head("7", "o/r")["state"] == "OPEN"
    assert len(asked) == 1


@pytest.mark.parametrize("err", ["HTTP 401: Bad credentials", "HTTP 403: Resource not accessible by integration",
                                 # gh は、別の理由の 403 にも頼んだ先の URL を付ける
                                 "HTTP 403: Resource protected by organization SAML enforcement. (https://api.github.com/graphql)",
                                 "HTTP 403: API rate limit exceeded for user ID 1. (https://api.github.com/graphql)",
                                 "GraphQL: Could not resolve to a PullRequest with the number of 7."])
def test_other_failures_are_not_retried(gh, err):
    asked = gh((1, "", err), (1, "", err))
    with pytest.raises(RuntimeError, match=err[:20]):
        gh_port.SubprocessGhAdapter().pr_head("7", "o/r")
    assert gh_port.SubprocessGhAdapter().pr_merge("7", "o/r", SHA).stderr == err
    assert len(asked) == 2


PUT = ["gh", "api", "-X", "PUT", "repos/o/r/pulls/7/merge", "-f", "merge_method=merge", "-f", f"sha={SHA}"]
ASK = ["gh", "api", "repos/o/r/pulls/7"]


@pytest.mark.parametrize("state", ["clean", "unstable", "has_hooks"])
def test_merge_keeps_the_reviewed_version_pinned(gh, state):
    asked = gh((1, "", REFUSED_MERGE), (0, _pull(mergeable_state=state), ""), (0, "{}", ""))
    assert gh_port.SubprocessGhAdapter().pr_merge("7", "o/r", SHA).returncode == 0
    assert asked == [MERGE, ASK, PUT]


@pytest.mark.parametrize("state", ["blocked", "behind", "dirty", "draft", "something_new"])
def test_rest_does_not_jump_over_branch_protection(gh, state):
    asked = gh((1, "", REFUSED_MERGE), (0, _pull(mergeable_state=state), ""))
    got = gh_port.SubprocessGhAdapter().pr_merge("7", "o/r", SHA)
    assert got.returncode == 1 and state in got.stderr and "\n" not in got.stderr
    assert asked == [MERGE, ASK]


def test_waits_until_github_has_decided(gh, monkeypatch):
    waited = []
    monkeypatch.setattr(gh_port.time, "sleep", waited.append)
    asked = gh((1, "", REFUSED_MERGE), (0, _pull(mergeable_state="unknown"), ""), (0, _pull(mergeable_state="clean"), ""), (0, "{}", ""))
    assert gh_port.SubprocessGhAdapter().pr_merge("7", "o/r", SHA).returncode == 0
    assert asked[-1] == PUT and waited == [1]


@pytest.mark.parametrize("answer,says,never", [((0, _pull(mergeable_state="unknown"), ""), "計算中", "確かめられませんでした"),
                                               ((1, "", "HTTP 502\ncheck your connection"), "HTTP 502 check", "揃って")])
def test_an_unknown_state_is_not_merged(gh, monkeypatch, answer, says, never):
    monkeypatch.setattr(gh_port.time, "sleep", lambda _s: None)
    asked = gh((1, "", REFUSED_MERGE), *[answer] * 4)
    got = gh_port.SubprocessGhAdapter().pr_merge("7", "o/r", SHA)
    assert got.returncode == 1 and says in got.stderr and never not in got.stderr and "\n" not in got.stderr
    assert PUT not in asked


def test_merge_does_not_ask_twice_when_it_worked(gh):
    asked = gh((0, "", ""))
    assert gh_port.SubprocessGhAdapter().pr_merge("7", "o/r", SHA).returncode == 0
    assert asked == [MERGE]


def test_moved_head_is_reported_not_hidden(gh):
    gh((1, "", REFUSED_MERGE), (0, _pull(mergeable_state="clean"), ""), (1, "", "gh: Head branch was modified. Review and try the merge again. (HTTP 409)"))
    got = gh_port.SubprocessGhAdapter().pr_merge("7", "o/r", SHA)
    assert got.returncode == 1 and "409" in got.stderr


@pytest.mark.parametrize("args", [("", "o/r", SHA), ("7", "", SHA), ("7", "o/r", "")])
def test_merge_never_guesses_what_is_missing(gh, args):
    asked = gh()
    with pytest.raises(ValueError):
        gh_port.pr_merge(*args)
    assert asked == []


def test_run_stays_a_plain_pass_through(gh):
    asked = gh((1, "", REFUSED))
    argv = ["gh", "pr", "edit", "7"]           # REST に替わるのは gh pr create だけ (test_cloud_pr_flow_e7606)
    assert gh_port.SubprocessGhAdapter().run(argv).stderr == REFUSED
    assert asked == [argv]


# --- 一覧と Issue (e-7599) -------------------------------------------------

def _pr_row(n, **over):
    return {"number": n, "title": f"t{n}", "html_url": f"https://github.com/o/r/pull/{n}", "state": "open",
            "merged_at": None, "head": {"sha": SHA}, "user": {"login": "u"}, **over}


def _issue_row(n, **over):
    return {"number": n, "title": f"t{n}", "body": None, "html_url": f"https://github.com/o/r/issues/{n}",
            "labels": [], "state": "open", **over}


def test_pr_list_falls_back_to_rest(gh):
    rows = [_pr_row(3), _pr_row(2, state="closed"), _pr_row(1, state="closed", merged_at="2026-01-01T00:00:00Z")]
    asked = gh((1, "", REFUSED), (0, json.dumps(rows), ""))
    got = gh_port.SubprocessGhAdapter().pr_list_all()
    assert [(p["number"], p["state"]) for p in got] == [(3, "OPEN"), (2, "CLOSED"), (1, "MERGED")]
    assert got[0]["headRefOid"] == SHA and got[0]["author"] == {"login": "u"}
    assert set(got[0]) == set(gh_port.PR_LIST_FIELDS) == set(asked[0][-1].split(","))
    assert asked[1] == ["gh", "api", "repos/{owner}/{repo}/pulls?state=all&per_page=100&page=1"]


def test_open_pr_list_asks_only_for_open_ones(gh):
    asked = gh((1, "", REFUSED), (0, "[]", ""))
    assert gh_port.SubprocessGhAdapter().pr_list_open() == []
    assert "state=open" in asked[1][-1] and asked[0][asked[0].index("--state") + 1] == "open"


def test_rest_list_reads_every_page(gh):
    asked = gh((1, "", REFUSED), (0, json.dumps([_pr_row(n) for n in range(150, 50, -1)]), ""),
               (0, json.dumps([_pr_row(n) for n in range(50, 0, -1)]), ""))
    assert len(gh_port.SubprocessGhAdapter().pr_list_all()) == 150
    assert asked[2][-1].endswith("page=2") and len(asked) == 3


def test_a_page_that_fails_fails_the_whole_list(gh):
    """読めた分だけを返すと、欠けた PR が「GitHub に無い」に見える。"""
    gh((1, "", REFUSED), (0, json.dumps([_pr_row(n) for n in range(100)]), ""), (1, "", "HTTP 502"))
    with pytest.raises(RuntimeError, match="502"):
        gh_port.SubprocessGhAdapter().pr_list_all()


def test_issue_list_leaves_out_pull_requests(gh):
    asked = gh((1, "", REFUSED), (0, json.dumps([_issue_row(5), _issue_row(4, pull_request={"url": "x"})]), ""))
    got = gh_port.SubprocessGhAdapter().issue_list("open")
    assert [i["number"] for i in got] == [5]
    assert got[0]["state"] == "OPEN" and got[0]["body"] == ""
    assert set(got[0]) == set(gh_port.ISSUE_FIELDS) == set(asked[0][-1].split(","))


def test_issue_view_falls_back_to_rest(gh):
    asked = gh((1, "", REFUSED), (0, json.dumps(_issue_row(5, state="closed")), ""))
    assert gh_port.SubprocessGhAdapter().issue_view(5)["state"] == "CLOSED"
    assert asked[1][-1] == "repos/{owner}/{repo}/issues/5"


@pytest.mark.parametrize("call", [lambda a: a.pr_list_all(), lambda a: a.pr_list_open(),
                                  lambda a: a.issue_list(), lambda a: a.issue_view(5)])
def test_lists_do_not_retry_other_failures(gh, call):
    asked = gh((1, "", "HTTP 401: Bad credentials"))
    with pytest.raises(RuntimeError, match="401"):
        call(gh_port.SubprocessGhAdapter())
    assert len(asked) == 1
