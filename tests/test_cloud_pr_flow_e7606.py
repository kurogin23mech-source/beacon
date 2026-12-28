"""クラウドの Claude Code から、PR を作って取り込むまでを終えられること (ms-67 e-7606)。

クラウドの中継は GitHub の GraphQL と commit status への書き込みを断る。固定する契約:
1. ``gh pr create`` が GraphQL で断られたら REST で作る。REST でできない旗は、落とさずに断る
2. PR の題名とコミットが取れなかったら、そう言う
3. 印を直に付けられなければ Actions に頼む。受け手は、いまの PR の先頭にだけ印を付ける
4. 関門を通った PR だけ、取り込む前に印を付ける
5. レビューの免除は、人間の合図が無ければ何も書かずに止まる
"""
import importlib.util
import io
import json
import types
from pathlib import Path

import pytest

import cmd_pr
import commands
import commands_shared as cs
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
    gh((1, "", REFUSED), (1, '{"message":"Validation Failed","errors":[{"field":"head","code":"invalid"}]}', "gh: HTTP 422"))
    got = gh_port.SubprocessGhAdapter().run(
        CREATE + ["-t", "t", "-b", "b", "-B", "main", "-H", "feat", "-R", "o/r"])
    assert got.returncode == 1 and "HTTP 422" in got.stderr and "feat を push して" in got.stderr


@pytest.mark.parametrize("flags", [["--body-file", "-"], ["-F", "-"], ["--body-file=-"]])
def test_a_piped_body_reaches_both_gh_and_rest(gh, monkeypatch, flags):
    """標準入力は 1 回しか読めない。gh に読ませた後で読み直すと、本文が空の PR ができる。"""
    monkeypatch.setattr(gh_port.sys, "stdin", io.StringIO("本文"))
    asked = gh((1, "", REFUSED), (0, json.dumps({"html_url": URL}), ""))
    got = gh_port.SubprocessGhAdapter().run(CREATE + ["-t", "t", "-B", "main", "-H", "feat"] + flags)
    assert got.returncode == 0
    assert asked[0][1] == json.loads(asked[1][1])["body"] == "本文"


def test_an_existing_pr_is_named_with_the_next_step(gh):
    gh((1, "", REFUSED), (1, '{"message":"Validation Failed","errors":["A pull request already exists"]}', "422"),
       (0, json.dumps([{"head": {"ref": "feat"}, "html_url": URL}]), ""))
    got = gh_port.SubprocessGhAdapter().run(CREATE + ["-t", "t", "-b", "b", "-B", "main", "-H", "feat"])
    assert f"beacon pr add {URL}" in got.stderr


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


def test_base_and_head_fall_back_to_rest(gh):
    asked = gh((1, "", REFUSED), (0, json.dumps({"baseRefOid": "x", "headRefOid": "y"}), ""))
    assert gh_port.SubprocessGhAdapter().pr_base_head("7", "o/r") == ("x", "y")
    assert "repos/o/r/pulls/7" in asked[1][0]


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
    monkeypatch.setattr(gate, "_not_reviewed", lambda pr, sha: "")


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


def test_actions_is_not_asked_for_an_unreviewed_version(gh, no_wait, monkeypatch):
    """手で ``set --state success`` を打っても、レビューしていない PR を緑にできない。"""
    monkeypatch.setattr(gate, "_not_reviewed", lambda pr, sha: "ax が済んでいません")
    asked = gh((1, "", PROXY_403))
    assert gate.set_mark("success", SHA, PAYLOAD) == (False, "actions", "ax が済んでいません")
    assert len(asked) == 1


def test_the_limits_nest():
    """内側の待ちが先に切れないと、理由を言う前に外側に殺される。"""
    longest_gh_call = 30
    assert gate._MARK_WAIT_SECONDS + longest_gh_call < cs.REVIEW_GATE_MARK_TIMEOUT
    for command in ("review_done", "review_skip", "pr_merge"):
        assert cs.REVIEW_GATE_MARK_TIMEOUT < commands._CLI_MAX_SECONDS_BY_COMMAND[command]


def test_a_forgotten_pr_number_is_pointed_out(gh, no_wait):
    gh((1, "", PROXY_403))
    ok, _via, why = gate.set_mark("success", SHA, {**PAYLOAD, "pr": ""})
    assert not ok and "--pr" in why


def _pull(sha=SHA, state="open"):
    return (0, json.dumps({"state": state, "head": {"sha": sha}}), "")


def test_request_marks_the_current_head(gh, no_wait, monkeypatch):
    monkeypatch.setenv("GATE_RUN_URL", "https://run")
    asked = gh(_pull(), (0, "{}", ""))
    assert gate.apply_request({"pr": "7", "sha": SHA, "description": "実施: ax"}) == ""
    argv = asked[1][0]
    assert f"/repos/o/r/statuses/{SHA}" in argv and "state=success" in argv
    assert "description=実施: ax" in argv and "target_url=https://run" in argv


@pytest.mark.parametrize("pull,why", [(_pull(sha="b" * 40), "違います"), (_pull(state="closed"), "開いていません")])
def test_request_for_another_version_is_refused(gh, no_wait, pull, why):
    asked = gh(pull)
    assert why in gate.apply_request({"pr": "7", "sha": SHA})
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


# --- 4 と 5. 取り込む前の印と、免除 (記録は本物を通す) -------------------------

NEW = "b" * 40


@pytest.fixture
def pr(monkeypatch, tmp_path):
    """PR #7 (o/r)。レビューは 1 つもしていない。差し替えるのは GitHub と git だけ。"""
    triggers = tmp_path / "triggers"
    triggers.mkdir()
    state = types.SimpleNamespace(head=SHA, mark="pending", posted=[], pr_state="OPEN")
    for mod in (cs, commands):
        monkeypatch.setattr(mod, "_get_triggers_dir", lambda: str(triggers), raising=False)
        monkeypatch.setattr(mod, "_review_skips_log_path", lambda: str(tmp_path / "skips.jsonl"), raising=False)
        monkeypatch.setattr(mod, "resolve_pr_head", lambda *a, **k: (state.head, state.pr_state, ""), raising=False)
    monkeypatch.setattr(cs, "_review_done_dir", lambda: (str(tmp_path / "ledger"), True))
    monkeypatch.setattr(gh_port, "commit_status", lambda *a: state.mark)
    monkeypatch.setattr(cmd_pr, "post_review_gate_mark", lambda *a: state.posted.append(a) or "")
    for name in ("BEACON_SESSION_KIND", "BEACON_REVIEW_SKIP_USER_OVERRIDE", "BEACON_JSON", "BEACON_TARGET_ID"):
        monkeypatch.setenv(name, "")

    def review_skip(argv, env=None, **_kw):
        """別プロセスの代わりに、同じ環境変数で本物の ``beacon review skip`` を呼ぶ。"""
        assert argv[-1] == "review_skip" and Path(argv[-2]).is_file()
        with pytest.MonkeyPatch.context() as m:
            for key, value in env.items():
                if key.startswith("BEACON_"):
                    m.setenv(key, value)
            try:
                commands.cmd_review_skip()
            except SystemExit as e:
                return types.SimpleNamespace(returncode=e.code or 0, stdout="", stderr="")
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(cmd_pr.subprocess, "run", review_skip)

    state.waived = lambda: {r["review_type"]: r for r in cs.read_pr_review_skips("7", "o/r")}
    state.skip = lambda: cmd_pr._skip_owed_reviews("7", "o/r", {"meta": {"url": URL}}, "小さな修正")
    state.ensure_mark = lambda: cmd_pr._ensure_review_gate_mark("7", "o/r", state.head)
    state.review = lambda kind: cs.record_review_done_across_worktrees(kind, "7", "o/r", reviewed_sha=state.head)
    return state


def test_a_reviewed_pr_gets_its_mark(pr):
    pr.review("ax"), pr.review("maintainability")
    pr.ensure_mark()
    assert pr.posted == [("7", "o/r", SHA, "独立レビュー 実施: ax, maintainability")]


@pytest.mark.parametrize("mark", ["success", ""])            # "" = 関門を GitHub に置いていない
def test_no_mark_when_it_is_there_or_unused(pr, mark):
    pr.review("ax"), pr.review("maintainability")
    pr.mark = mark
    pr.ensure_mark()
    assert pr.posted == []


def test_no_mark_for_an_unreviewed_pr(pr, capsys):
    pr.review("ax")
    pr.ensure_mark()
    err = capsys.readouterr().err
    assert pr.posted == [] and "maintainability のレビューが" in err and "--skip-reviews" in err


def test_no_mark_for_a_merged_pr(pr):
    """取り込み済みの PR に印を頼むと、付かない印を 90 秒待つ (PR #863 の取り込みで起きた)。"""
    pr.review("ax"), pr.review("maintainability")
    pr.pr_state = "MERGED"
    pr.ensure_mark()
    assert pr.posted == []


def test_one_type_can_be_waived_without_its_nudge(pr, monkeypatch, capsys):
    """別のコンテナで作った PR には review-due の印が無い。1 種別だけの省略を失敗に見せない。"""
    for name, value in {"BEACON_REVIEW_TYPE": "maintainability", "BEACON_PR_NUMBER": "7", "BEACON_PR_REPO": "o/r",
                        "BEACON_REASON": "x", "BEACON_REVIEW_SKIP_USER_OVERRIDE": "1",
                        "BEACON_REVIEW_GATE_CI": ""}.items():
        monkeypatch.setenv(name, value)
    commands.cmd_review_skip()                               # SystemExit(3) にならない
    assert set(pr.waived()) == {"maintainability"}


@pytest.mark.parametrize("reason", ["", "  ", "--json"])
def test_a_missing_reason_records_nothing(pr, monkeypatch, capsys, reason):
    monkeypatch.setenv("BEACON_ENTRY_ID", "e-1")
    monkeypatch.setenv("BEACON_PR_MERGE_USER_OVERRIDE", "1")
    monkeypatch.setenv("BEACON_REVIEW_SKIP_USER_OVERRIDE", "1")
    monkeypatch.setenv("BEACON_SKIP_REVIEWS", "1")
    monkeypatch.setenv("BEACON_SKIP_REVIEWS_REASON", reason)
    monkeypatch.setattr(cmd_pr, "load_project", lambda: pytest.fail("読む前に止まる"))
    with pytest.raises(SystemExit) as e:
        cmd_pr.cmd_pr_merge()
    assert e.value.code == 2 and pr.waived() == {} and "理由が要ります" in capsys.readouterr().err


def test_a_human_waiver_gets_the_mark(pr, monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_SKIP_USER_OVERRIDE", "1")
    pr.skip()
    assert set(pr.waived()) == {"ax", "maintainability"}
    assert all((r["reason"], r["signal"]) == ("小さな修正", "user-override") for r in pr.waived().values())
    pr.ensure_mark()
    assert [p[3] for p in pr.posted] == ["独立レビュー 人間の理由付き免除 (未実施): ax, maintainability"]


def _waive_alone(monkeypatch):
    """AI が、だれにも言われずに ``beacon review skip`` を打つ。"""
    for kind in ("ax", "maintainability"):
        cs._fire_review_due_for_pr(kind, kind, "7", "", URL, pr_repo="o/r")
        for name, value in {"BEACON_REVIEW_TYPE": kind, "BEACON_PR_NUMBER": "7", "BEACON_PR_REPO": "o/r",
                            "BEACON_REASON": "x", "BEACON_REVIEW_GATE_CI": ""}.items():
            monkeypatch.setenv(name, value)
        try:
            commands.cmd_review_skip()
        except SystemExit:
            pass                                             # PR #858 の後は、ここで断られる


def test_an_ai_waiver_never_turns_github_green(pr, monkeypatch):
    _waive_alone(monkeypatch)
    pr.ensure_mark()
    assert pr.posted == []


def test_a_waiver_does_not_cover_a_later_version(pr, monkeypatch, capsys):
    """「省略して取り込んで」の後に取り込みが失敗し、直して push した版は、だれも見ていない。"""
    monkeypatch.setenv("BEACON_REVIEW_SKIP_USER_OVERRIDE", "1")
    pr.skip()
    pr.head = NEW
    pr.ensure_mark()
    assert pr.posted == []
    pr.skip()                                                # 人間がもう一度決めれば通る
    assert {r["skipped_at_sha"] for r in pr.waived().values()} == {NEW}
    pr.ensure_mark()
    assert len(pr.posted) == 1


@pytest.mark.parametrize("kind", ["", "ai", "human"])        # human の申告だけ (端末でない) も断る
def test_skip_without_a_human_signal_writes_nothing(pr, monkeypatch, kind):
    monkeypatch.setenv("BEACON_SESSION_KIND", kind)
    monkeypatch.setattr(cs, "_stdin_is_a_terminal", lambda: False)
    monkeypatch.setenv("BEACON_PR_MERGE_USER_OVERRIDE", "1")  # 取り込みの許可は、免除の許可ではない
    with pytest.raises(SystemExit) as e:
        pr.skip()
    assert e.value.code == 2 and pr.waived() == {}


def test_a_failed_waiver_stops_the_merge(pr, monkeypatch, capsys):
    monkeypatch.setenv("BEACON_REVIEW_SKIP_USER_OVERRIDE", "1")
    real = cmd_pr.subprocess.run
    monkeypatch.setattr(cmd_pr.subprocess, "run", lambda argv, env=None, **k: (
        real(argv, env=env) if env["BEACON_REVIEW_TYPE"] == "ax"
        else types.SimpleNamespace(returncode=3, stdout="", stderr="")))
    with pytest.raises(SystemExit) as e:
        pr.skip()
    assert e.value.code == 3 and "先に記録した ax の免除は残っています" in capsys.readouterr().err


@pytest.mark.parametrize("words,given,reason", [([], "", ""), (["--skip-reviews", "小さな修正"], "1", "小さな修正"),
                                                (["--skip-reviews", ""], "1", "")])
def test_both_entrypoints_pass_the_same_values(monkeypatch, tmp_path, words, given, reason):
    """bash と Python の入口が、同じ値を渡す。"""
    import dispatch_probe_e7612 as probe
    want = {"BEACON_ENTRY_ID": "e-1", "BEACON_SKIP_REVIEWS": given, "BEACON_SKIP_REVIEWS_REASON": reason}
    assert probe.by_python(monkeypatch, ["pr", "merge", "e-1", *words], want) == want
    assert probe.by_bash(tmp_path, ["merge", "e-1", *words], want) == want
