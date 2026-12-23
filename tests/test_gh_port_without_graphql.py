"""GraphQL を通さない環境でも、PR の head を確かめて取り込めること。

クラウドの Claude Code は GitHub の GraphQL を断り、REST だけを通す。``gh pr view`` / ``gh pr merge`` は GraphQL を使うので、
独立レビューの関門が「head を確かめられない」で閉じたままになり、レビュー済みの PR も ``beacon pr merge`` で取り込めなかった。

固定する契約:
1. 断りの理由が GraphQL のときだけ REST に替える。ほかの失敗は言い換えない
2. 取り込む版 (sha) の固定は REST でも外れない。知らない旗が在る頼みは REST に替えない
"""

import json
import types

import pytest

import gh_port

SHA = "a" * 40
REFUSED = "HTTP 403: GitHub GraphQL is not available from Claude Code sessions; use the REST API"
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


@pytest.mark.parametrize("ref,repo,path", [("7", "", "repos/{owner}/{repo}/pulls/7"),
                                           ("https://github.com/x/y/pull/9", "", "repos/x/y/pulls/9")])
def test_head_names_the_same_pr(gh, ref, repo, path):
    asked = gh((1, "", REFUSED), (0, _pull(), ""))
    gh_port.SubprocessGhAdapter().pr_head(ref, repo)
    assert asked[1][-1] == path


def test_graphql_answer_is_used_as_is(gh):
    asked = gh((0, json.dumps({"headRefOid": SHA, "state": "OPEN", "url": "u"}), ""))
    assert gh_port.SubprocessGhAdapter().pr_head("7", "o/r")["state"] == "OPEN"
    assert len(asked) == 1


@pytest.mark.parametrize("err", ["HTTP 401: Bad credentials", "HTTP 403: Resource not accessible by integration",
                                 "GraphQL: Could not resolve to a PullRequest with the number of 7."])
def test_other_failures_are_not_retried(gh, err):
    asked = gh((1, "", err), (1, "", err))
    with pytest.raises(RuntimeError, match=err[:20]):
        gh_port.SubprocessGhAdapter().pr_head("7", "o/r")
    assert gh_port.SubprocessGhAdapter().run(MERGE).stderr == err
    assert len(asked) == 2


def test_merge_keeps_the_reviewed_version_pinned(gh):
    asked = gh((1, "", REFUSED), (0, "{}", ""))
    assert gh_port.SubprocessGhAdapter().run(MERGE).returncode == 0
    assert asked[1] == ["gh", "api", "-X", "PUT", "repos/o/r/pulls/7/merge", "-f", "merge_method=merge", "-f", f"sha={SHA}"]


def test_moved_head_is_reported_not_hidden(gh):
    gh((1, "", REFUSED), (1, "", "gh: Head branch was modified. Review and try the merge again. (HTTP 409)"))
    got = gh_port.SubprocessGhAdapter().run(MERGE)
    assert got.returncode == 1 and "409" in got.stderr


@pytest.mark.parametrize("argv", [MERGE + ["--auto"], MERGE[:5] + ["--repo", "o/r"],
                                  [*MERGE[:4], "--squash", *MERGE[5:]], [*MERGE[:6], "", *MERGE[7:]],
                                  ["gh", "pr", "create", "--title", "t"]])
def test_unknown_shapes_are_left_refused(gh, argv):
    asked = gh((1, "", REFUSED))
    assert gh_port.SubprocessGhAdapter().run(argv).stderr == REFUSED
    assert asked == [argv]
