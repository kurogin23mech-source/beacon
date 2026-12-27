"""クラウドの Claude Code から、PR を作って取り込むまでを終えられること (ms-67 e-7606)。

クラウドの中継は GitHub の GraphQL と commit status への書き込みを断る。固定する契約:
1. ``gh pr create`` が GraphQL で断られたら REST で作る。REST でできない旗は、落とさずに断る
2. PR の題名とコミットが取れなかったら、そう言う
3. 印を直に付けられなければ Actions に頼む。受け手は、いまの PR の先頭にだけ印を付ける
4. 関門を通った PR だけ、取り込む前に印を付ける
5. レビューの免除は、人間の合図が無ければ何も書かずに止まる
"""
import importlib.util
import json
import types
from pathlib import Path

import pytest

import cmd_pr
import gh_port

ROOT = Path(__file__).resolve().parent.parent
SHA = "a" * 40
URL = "https://github.com/o/r/pull/7"
REFUSED = "HTTP 403: GitHub GraphQL is not available from Claude Code sessions; use the REST API"
PROXY_403 = "gh: Write access to this GitHub API path is not permitted through this proxy. (HTTP 403)"

_spec = importlib.util.spec_from_file_location("review_gate_ci", ROOT / "scripts" / "review-gate-ci.py")
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)


@pytest.fixture
def gh(monkeypatch):
    """subprocess.run を差し替える。答えは (rc, stdout, stderr) を順に。頼みは (argv, input) で残す。"""
    asked = []

    def answers(*todo):
        todo = list(todo)

        def run(argv, **kw):
            asked.append((list(argv), kw.get("input")))
            rc, out, err = todo.pop(0)
            return types.SimpleNamespace(returncode=rc, stdout=out, stderr=err)
        monkeypatch.setattr(gh_port.subprocess, "run", run)
        return asked
    return answers


# --- 1. 作成 ---------------------------------------------------------------

CREATE = ["gh", "pr", "create"]


def test_create_falls_back_to_rest(gh, tmp_path):
    body = tmp_path / "b.md"
    body.write_text("本文\n2 行目", encoding="utf-8")
    asked = gh((1, "", REFUSED), (0, "feat\n", ""), (0, "main\n", ""), (0, json.dumps({"html_url": URL}), ""))
    got = gh_port.SubprocessGhAdapter().run(CREATE + ["--title", "題名", "--body-file", str(body)])
    assert (got.returncode, got.stdout) == (0, URL + "\n")
    argv, sent = asked[-1]
    assert argv[:5] == ["gh", "api", "-X", "POST", "repos/{owner}/{repo}/pulls"]
    assert json.loads(sent) == {"title": "題名", "body": "本文\n2 行目", "head": "feat", "base": "main",
                                "draft": False}


@pytest.mark.parametrize("flags,why", [(["--title", "t", "--body", "b", "--reviewer", "x"], "--reviewer"),
                                       (["--fill"], "--fill"), (["--title", "t"], "--body")])
def test_create_refuses_what_rest_cannot_do(gh, flags, why):
    asked = gh((1, "", REFUSED))
    got = gh_port.SubprocessGhAdapter().run(CREATE + flags)
    assert got.returncode == 1 and why in got.stderr
    assert len(asked) == 1


def test_create_shows_why_github_refused(gh):
    gh((1, "", REFUSED), (1, '{"message":"Validation Failed","errors":["already exists"]}', "gh: HTTP 422"))
    got = gh_port.SubprocessGhAdapter().run(
        CREATE + ["-t", "t", "-b", "b", "-B", "main", "-H", "feat", "-R", "o/r"])
    assert got.returncode == 1 and "already exists" in got.stderr


def test_other_commands_and_other_failures_are_left_alone(gh):
    asked = gh((1, "", REFUSED), (1, "", "HTTP 401: Bad credentials"))
    adapter = gh_port.SubprocessGhAdapter()
    assert adapter.run(["gh", "pr", "edit", "7"]).stderr == REFUSED
    assert "401" in adapter.run(CREATE + ["-t", "t", "-b", "b"]).stderr
    assert len(asked) == 2


def test_the_separator_is_not_passed_to_gh(monkeypatch):
    """案内している ``beacon pr create … -- --title t`` の区切りは、gh に渡さない。"""
    sent = []
    monkeypatch.setattr(cmd_pr.gh_port, "run", lambda argv: sent.append(argv) or types.SimpleNamespace(
        returncode=1, stdout="", stderr=""))
    monkeypatch.setenv("BEACON_MS_ID", "ms-1")
    monkeypatch.setenv("BEACON_GH_ARGS_JSON", json.dumps(["--", "--title", "t"]))
    with pytest.raises(SystemExit):
        cmd_pr.cmd_pr_create()
    assert sent == [CREATE + ["--title", "t"]]


# --- 2. 記録 ---------------------------------------------------------------

def test_view_falls_back_to_rest(gh):
    asked = gh((1, "", REFUSED), (0, json.dumps({"title": "題名", "body": None, "html_url": URL}), ""),
               (0, json.dumps([{"sha": SHA, "commit": {"message": "一行目\n\n本文"}}]), ""))
    assert gh_port.SubprocessGhAdapter().pr_view(URL) == {
        "title": "題名", "body": "", "url": URL, "commits": [{"oid": SHA, "messageHeadline": "一行目"}]}
    assert asked[1][0][-1] == "repos/o/r/pulls/7"
    assert asked[2][0][-1].startswith("repos/o/r/pulls/7/commits?")


def test_a_missing_title_is_said(monkeypatch, capsys):
    def boom(url):
        raise RuntimeError("HTTP 500")
    monkeypatch.setattr(gh_port, "pr_view", boom)
    assert cmd_pr._fetch_gh_pr_info(URL) == {}
    assert "題名とコミット" in capsys.readouterr().err


# --- 3. 印 -----------------------------------------------------------------

PAYLOAD = gate.status_payload("success", pr="7", description="独立レビュー 実施: ax")


@pytest.fixture
def no_wait(monkeypatch):
    monkeypatch.setattr(gate.time, "sleep", lambda s: None)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")


def _status(state):
    return (0, json.dumps({"statuses": [{"context": "other", "state": "success"},
                                        {"context": gate.GATE_CONTEXT, "state": state}]}), "")


def test_direct_mark_does_not_ask_actions(gh, no_wait):
    asked = gh((0, "{}", ""))
    assert gate.set_mark("success", SHA, PAYLOAD) == (True, "direct", "")
    assert len(asked) == 1


def test_refused_mark_is_asked_of_actions_and_awaited(gh, no_wait):
    asked = gh((1, "", PROXY_403), (0, "", ""), _status("pending"), _status("success"))
    assert gate.set_mark("success", SHA, PAYLOAD) == (True, "actions", "")
    sent = asked[1][0]
    assert "/repos/o/r/dispatches" in sent and f"event_type={gate.DISPATCH_EVENT}" in sent
    assert f"client_payload[sha]={SHA}" in sent and "client_payload[pr]=7" in sent


def test_a_mark_that_never_comes_is_a_failure(gh, no_wait, monkeypatch):
    clock = iter([0, 1, 1000])
    monkeypatch.setattr(gate.time, "monotonic", lambda: next(clock))
    gh((1, "", PROXY_403), (0, "", ""), _status("pending"))
    ok, via, why = gate.set_mark("success", SHA, PAYLOAD)
    assert (ok, via) == (False, "actions") and "Actions の画面" in why


@pytest.mark.parametrize("state,error,actions", [("pending", PROXY_403, ""), ("success", "HTTP 404", ""),
                                                 ("success", PROXY_403, "true")])
def test_actions_is_not_asked_otherwise(gh, no_wait, monkeypatch, state, error, actions):
    monkeypatch.setenv("GITHUB_ACTIONS", actions)
    asked = gh((1, "", error))
    ok, _via, why = gate.set_mark(state, SHA, PAYLOAD)
    assert not ok and why and len(asked) == 1


def _pull(sha=SHA, state="open"):
    return (0, json.dumps({"state": state, "head": {"sha": sha}}), "")


def test_request_marks_the_current_head(gh, no_wait, monkeypatch):
    monkeypatch.setenv("GATE_RUN_URL", "https://run")
    asked = gh(_pull(), (0, "{}", ""))
    assert gate.apply_request({"pr": "7", "sha": SHA, "description": "実施: ax"}) == ""
    argv = asked[1][0]
    assert f"/repos/o/r/statuses/{SHA}" in argv and "state=success" in argv
    assert "description=実施: ax" in argv and "target_url=https://run" in argv


@pytest.mark.parametrize("pull", [_pull(sha="b" * 40), _pull(state="closed")])
def test_request_for_another_version_is_refused(gh, no_wait, pull):
    asked = gh(pull)
    assert "違います" in gate.apply_request({"pr": "7", "sha": SHA})
    assert len(asked) == 1


@pytest.mark.parametrize("request_", [{}, {"pr": "7/../8", "sha": SHA}, {"pr": "7", "sha": "main"}])
def test_malformed_request_is_refused(gh, no_wait, request_):
    asked = gh()
    assert "形が違います" in gate.apply_request(request_)
    assert not asked


def test_workflow_and_script_use_the_same_event_name():
    text = (ROOT / ".github/workflows/review-gate.yml").read_text(encoding="utf-8")
    assert f"types: [{gate.DISPATCH_EVENT}]" in text
    # 合図の中身は環境変数で渡す。run の行に展開すると、中身がコマンドとして動く
    assert "client_payload" not in text.split("run: python3 scripts/review-gate-ci.py apply-request")[-1]
    assert "GATE_REQUEST: ${{ toJSON(github.event.client_payload) }}" in text


def test_script_and_cli_use_the_same_context():
    assert cmd_pr.REVIEW_GATE_CONTEXT == gate.GATE_CONTEXT


# --- 4. 取り込む前の印 ------------------------------------------------------

@pytest.fixture
def mark(monkeypatch):
    posted = []

    def run(owed, state):
        monkeypatch.setattr(cmd_pr, "pr_review_obligations",
                            lambda *a, **k: {"passed": not owed, "owed": owed, "satisfied": ["ax"]})
        monkeypatch.setattr(cmd_pr.gh_port, "commit_status", lambda *a: state)
        monkeypatch.setattr(cmd_pr, "post_review_gate_mark", lambda *a: posted.append(a) or "")
        cmd_pr._ensure_review_gate_mark("7", "o/r", SHA)
        return posted
    return run


def test_a_passed_pr_gets_its_mark(mark):
    assert mark([], "pending") == [("7", "o/r", SHA, "独立レビュー 実施: ax")]


@pytest.mark.parametrize("owed,state", [(["ax"], "pending"), ([], "success"), ([], "")])
def test_no_mark_when_unreviewed_done_or_unused(mark, owed, state):
    assert mark(owed, state) == []


# --- 5. 免除 ---------------------------------------------------------------

@pytest.fixture
def skip(monkeypatch):
    ran, fired = [], []
    monkeypatch.setattr(cmd_pr, "pr_review_obligations",
                        lambda *a, **k: {"resolved": True, "passed": False, "owed": ["ax", "maintainability"]})
    monkeypatch.setattr(cmd_pr, "_fire_review_due_for_pr", lambda *a, **k: fired.append(a[0]))

    def run(argv, env=None, **_kw):
        ran.append(env)
        return types.SimpleNamespace(returncode=run.rc, stdout="", stderr="だめ")
    run.rc = 0
    monkeypatch.setattr(cmd_pr.subprocess, "run", run)
    monkeypatch.delenv("BEACON_REVIEW_SKIP_USER_OVERRIDE", raising=False)
    return types.SimpleNamespace(ran=ran, fired=fired, run=run,
                                 go=lambda: cmd_pr._skip_owed_reviews("7", "o/r", {"meta": {"url": URL}}, "小さな修正"))


@pytest.mark.parametrize("kind", ["", "ai", "human"])        # human の申告だけ (端末でない) も断る
def test_skip_without_a_human_signal_writes_nothing(skip, monkeypatch, kind):
    monkeypatch.setenv("BEACON_SESSION_KIND", kind)
    # 取り込みの許可は、免除の許可ではない
    monkeypatch.setenv("BEACON_PR_MERGE_USER_OVERRIDE", "1")
    monkeypatch.setattr(cmd_pr, "human_claim_provenance", lambda: {"signal": "human-session-unverified"})
    with pytest.raises(SystemExit) as e:
        skip.go()
    assert e.value.code == 2 and not skip.ran and not skip.fired


def test_skip_waives_every_owed_type_with_the_reason(skip, monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_SKIP_USER_OVERRIDE", "1")
    skip.go()
    assert [e["BEACON_REVIEW_TYPE"] for e in skip.ran] == skip.fired == ["ax", "maintainability"]
    assert all(e["BEACON_REASON"] == "小さな修正" and e["BEACON_REVIEW_GATE_CI"] == "" for e in skip.ran)


def test_a_failed_waiver_stops_the_merge(skip, monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_SKIP_USER_OVERRIDE", "1")
    skip.run.rc = 3
    with pytest.raises(SystemExit) as e:
        skip.go()
    assert e.value.code == 3 and len(skip.ran) == 1


def test_both_entrypoints_pass_the_reason():
    """bash と Python の入口が、同じ環境変数で理由を渡す。"""
    for path in ("bin/lib/cmd_pr.sh", "beacon_cli/dispatch.py"):
        text = (ROOT / path).read_text(encoding="utf-8")
        assert "--skip-reviews" in text and "BEACON_SKIP_REVIEWS_REASON" in text, path
