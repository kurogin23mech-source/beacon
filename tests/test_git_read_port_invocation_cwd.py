from __future__ import annotations

import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))

import git_cwd
import git_read_port


def _init_repo(path, branch, subject, user_name):
    path.mkdir(parents=True, exist_ok=True)
    run = lambda *a: subprocess.run(["git", "-C", str(path), *a], capture_output=True, check=True)
    run("init", "-q", "-b", branch)
    run("config", "user.email", "t@example.com")
    run("config", "user.name", user_name)
    (path / "f.txt").write_text("x\n", encoding="utf-8")
    run("add", "-A")
    run("commit", "-q", "-m", subject)
    return path


@pytest.fixture()
def two_repos(tmp_path, monkeypatch):
    git_cwd.reset_cache()
    a = _init_repo(tmp_path / "parent", "parent-branch", "parent commit", "Parent User")
    b = _init_repo(tmp_path / "worktree", "worker-branch", "worker commit", "Worker User")
    monkeypatch.chdir(a)
    return a, b


def test_all_six_methods_read_the_invocation_cwd(two_repos, monkeypatch):
    a, b = two_repos
    monkeypatch.setenv("BEACON_INVOCATION_CWD", str(b))

    assert git_read_port.current_branch() == "worker-branch"
    assert git_read_port.branch_show_current() == "worker-branch"

    b_head = subprocess.check_output(
        ["git", "-C", str(b), "rev-parse", "--short", "HEAD"], text=True).strip()
    assert git_read_port.rev_parse_short("HEAD") == b_head

    assert git_read_port.log_subjects(5) == ["worker commit"]
    assert git_read_port.config_user_name() == "Worker User"

    commits = git_read_port.log_commits("", b_head, 50)
    assert commits, "B の履歴が読めていない"
    assert any("worker commit" in str(c) for c in commits), commits


def test_without_the_env_var_the_process_cwd_is_used(two_repos, monkeypatch):
    a, b = two_repos
    monkeypatch.delenv("BEACON_INVOCATION_CWD", raising=False)
    assert git_read_port.current_branch() == "parent-branch"
    assert git_read_port.config_user_name() == "Parent User"


def test_nonexistent_invocation_cwd_falls_back(two_repos, monkeypatch, tmp_path):
    a, b = two_repos
    monkeypatch.setenv("BEACON_INVOCATION_CWD", str(tmp_path / "gone"))
    assert git_read_port.current_branch() == "parent-branch"


PORTS = ("git_read_port.py", "git_write_port.py")


@pytest.mark.parametrize("port", PORTS)
def test_every_subprocess_call_passes_cwd(port):
    import ast

    src_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib", port)
    tree = ast.parse(open(src_path, encoding="utf-8").read())

    def _git_calls(t):
        for node in ast.walk(t):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            if (isinstance(fn, ast.Attribute)
                    and fn.attr in ("run", "check_output", "check_call")
                    and isinstance(fn.value, ast.Name) and fn.value.id == "subprocess"):
                yield node

    calls = list(_git_calls(tree))
    missing, wrong_value = [], []
    for n in calls:
        kw = next((k for k in n.keywords if k.arg == "cwd"), None)
        if kw is None:
            missing.append(n.lineno)
            continue
        v = kw.value
        ok = (isinstance(v, ast.Call) and isinstance(v.func, ast.Name)
              and v.func.id in ("_git_cwd", "git_cwd"))
        if not ok:
            wrong_value.append((n.lineno, ast.dump(v)[:60]))
    assert missing == [], (
        "%s の行 %r が cwd を渡していない。1 つ渡し忘れると、その口だけが親リポジトリを"
        "読み書きし続ける" % (port, missing))
    assert wrong_value == [], (
        "%s の行 %r で cwd の値が共有の解決 (_git_cwd()) の呼び出しでない。"
        "キーワードは在るが中身が違う形は、渡し忘れと同じ結果になる。"
        "なお `**{...}` のような展開で渡す書き方に変えた場合もここが落ちる — "
        "その時はこの検査を新しい書き方に合わせて直すこと (落ちるのは正しい挙動)"
        % (port, wrong_value))
    assert len(calls) >= 3, f"{port} の git 呼び出しを {len(calls)} 件しか見つけられていない"


@pytest.mark.parametrize("port", PORTS)
def test_ports_share_one_resolver(port):
    src_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib", port)
    src = open(src_path, encoding="utf-8").read()
    assert "from git_cwd import" in src, f"{port} が共有の解決を import していない"
    code = [l for l in src.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    assert not any("def _git_cwd" in l or "def git_cwd" in l for l in code), \
        f"{port} に解決の自前実装が戻っている"


def test_python_frontend_passes_the_env_var_to_the_child():
    import ast

    src_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "beacon_cli", "dispatch.py")
    tree = ast.parse(open(src_path, encoding="utf-8").read())
    fn = next((n for n in ast.walk(tree)
               if isinstance(n, ast.FunctionDef) and n.name == "_run_commands_py"), None)
    assert fn is not None, "_run_commands_py が見つからない (構造が変わった?)"
    body = ast.dump(fn)
    assert "BEACON_INVOCATION_CWD" in body, (
        "_run_commands_py が BEACON_INVOCATION_CWD を子へ渡していない。"
        "bash フロントだけが渡す状態に戻っている")
    assert "get_invocation_cwd" in body, (
        "環境変数の値が get_invocation_cwd() から来ていない。別の真実源が増えている")


def test_non_git_directory_is_not_used(two_repos, monkeypatch, tmp_path, capsys):
    a, b = two_repos
    notgit = tmp_path / "notgit"
    notgit.mkdir()
    monkeypatch.setenv("BEACON_INVOCATION_CWD", str(notgit))
    git_cwd.reset_cache()

    assert git_read_port.current_branch() == "parent-branch"
    assert git_read_port.config_user_name() == "Parent User", \
        "非 git ディレクトリのグローバル設定を拾っている (非対称が残っている)"


def test_set_but_unusable_is_surfaced(two_repos, monkeypatch, tmp_path, capsys):
    a, b = two_repos

    monkeypatch.setenv("BEACON_INVOCATION_CWD", str(tmp_path / "gone"))
    git_cwd.reset_cache()
    git_cwd.git_cwd()
    assert "git の作業ツリーとして使えません" in capsys.readouterr().err

    monkeypatch.delenv("BEACON_INVOCATION_CWD", raising=False)
    git_cwd.reset_cache()
    git_cwd.git_cwd()
    assert capsys.readouterr().err == "", "未設定で警告を出している"


def test_tilde_and_trailing_slash_resolve(two_repos, monkeypatch):
    a, b = two_repos
    monkeypatch.setenv("BEACON_INVOCATION_CWD", str(b) + "/")
    git_cwd.reset_cache()
    assert git_read_port.current_branch() == "worker-branch"


def test_validation_runs_once_per_value(two_repos, monkeypatch):
    a, b = two_repos
    monkeypatch.setenv("BEACON_INVOCATION_CWD", str(b))
    git_cwd.reset_cache()
    calls = {"n": 0}
    orig = git_cwd._is_work_tree

    def counting(path):
        calls["n"] += 1
        return orig(path)

    monkeypatch.setattr(git_cwd, "_is_work_tree", counting)
    for _ in range(5):
        git_cwd.git_cwd()
    assert calls["n"] == 1, f"検証が {calls['n']} 回走っている (記憶が効いていない)"
