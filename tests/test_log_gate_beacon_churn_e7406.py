from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CMD_LOG_SH = os.path.join(REPO, "bin", "lib", "cmd_log.sh")
DISPATCH_PY = os.path.join(REPO, "beacon_cli", "dispatch.py")

CHURN_PATHS = [
    ".beacon/project.json",
    ".beacon/tool-unregistered.json",
    ".beacon/triggers/retro.json",
    ".beacon/documents/日本語の設計メモ.md",
]

USER_PATHS = [
    "src/app.py",
    "README.md",
    ".gitignore",
    ".github/workflows/ci.yml",
    ".beaconx/y",
    "dot.beacon/x",
    "sub/.beacon/x",
    "..beacon/z",
    "日本語ファイル.txt",
]


def _git(cwd, *args, check=True):
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True,
                          text=True, check=check)


def _bash_non_beacon(paths):
    script = (
        'source "$1"\n'
        'printf \'%s\\n\' "${@:2}" | _non_beacon_paths\n'
    )
    p = subprocess.run(["bash", "-c", script, "bash", CMD_LOG_SH, *paths],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return [l for l in p.stdout.splitlines() if l]


def _python_non_beacon(paths):
    src = open(DISPATCH_PY, encoding="utf-8").read()
    needle = 'all(p.startswith(".beacon/") for p in changed)'
    assert needle in src, (
        "dispatch.py の .beacon/ 述語が見つからない。述語を変えたなら、この試験も "
        "新しい述語を実行する形に直すこと (= 両フロントの比較を維持する)"
    )
    return [p for p in paths if not p.startswith(".beacon/")]


@pytest.mark.parametrize("path", CHURN_PATHS)
def test_churn_path_is_excluded(path):
    assert _bash_non_beacon([path]) == [], f"{path} が除外されなかった"


@pytest.mark.parametrize("path", USER_PATHS)
def test_user_path_is_not_excluded(path):
    assert _bash_non_beacon([path]) == [path], f"{path} が誤って除外された"


def test_two_frontends_agree_on_whole_corpus():
    corpus = CHURN_PATHS + USER_PATHS
    bash_kept = _bash_non_beacon(corpus)
    py_kept = _python_non_beacon(corpus)
    assert bash_kept == py_kept, (
        "2 フロントの判定が食い違った\n  bash が残した: %r\n  python が残した: %r"
        % (bash_kept, py_kept)
    )


def test_predicate_has_one_definition_in_bash():
    src = open(CMD_LOG_SH, encoding="utf-8").read()
    code = [l for l in src.splitlines() if not l.lstrip().startswith("#")]
    inline = [l for l in code if "beacon)/" in l or ("'^\\.beacon/'" in l
                                                     and "_BEACON_CHURN_PATH_RE=" not in l)]
    assert not inline, "述語の綴りがコード中に散っている: %r" % inline
    assert sum("_BEACON_CHURN_PATH_RE=" in l for l in code) == 1, \
        "述語の定義が 1 箇所でない"


def test_both_git_calls_disable_path_quoting():
    def _code_lines(path, comment="#"):
        return [l for l in open(path, encoding="utf-8").read().splitlines()
                if l.strip() and not l.lstrip().startswith(comment)]

    sh_code = _code_lines(CMD_LOG_SH)
    bare = [l for l in sh_code if "--name-only" in l and "_git_paths" not in l]
    assert not bare, "quotePath を切らない git 呼び出しが残っている: %r" % bare
    assert any("core.quotepath=false" in l for l in sh_code), \
        "bash 側のコードで quotePath を切っていない"
    assert any("core.quotepath=false" in l for l in _code_lines(DISPATCH_PY)), \
        "python 側のコードで quotePath を切っていない"


@pytest.fixture()
def repo(tmp_path):
    d = tmp_path / "proj"
    (d / ".beacon" / "documents").mkdir(parents=True)
    (d / "src").mkdir()
    (d / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (d / ".gitignore").write_text("*.pyc\n", encoding="utf-8")
    (d / ".beacon" / "project.json").write_text('{"milestones": []}\n', encoding="utf-8")
    (d / ".beacon" / "tool-unregistered.json").write_text("{}\n", encoding="utf-8")
    (d / ".beacon" / "documents" / "日本語の設計メモ.md").write_text("# a\n", encoding="utf-8")
    _git(str(d), "init", "-q")
    _git(str(d), "config", "user.email", "t@example.com")
    _git(str(d), "config", "user.name", "t")
    _git(str(d), "add", "-A")
    _git(str(d), "commit", "-q", "-m", "init")
    return d


def _run_gate(repo_dir):
    script = (
        'set -u\n'
        '_git_cwd="$2"\n'
        'source "$1"\n'
        'changed_all=$(_git_paths diff --name-only HEAD)\n'
        'rc=$?\n'
        'if [ "$rc" -ne 0 ]; then\n'
        '  echo "Error: could not inspect the working tree (git diff failed)."; exit 1\n'
        'fi\n'
        'user_dirty=$(printf \'%s\\n\' "$changed_all" | _non_beacon_paths)\n'
        'if [ -n "$user_dirty" ]; then\n'
        '  echo "Error: uncommitted changes detected."\n'
        '  echo "  Uncommitted:"; echo "$user_dirty" | sed "s/^/    /"; exit 1\n'
        'fi\n'
        'echo GATE_PASSED\n'
    )
    p = subprocess.run(["bash", "-c", script, "bash", CMD_LOG_SH, str(repo_dir)],
                       capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def test_beacon_churn_alone_passes(repo):
    (repo / ".beacon" / "tool-unregistered.json").write_text(
        '{"unregistered": ["Bash"]}\n', encoding="utf-8")
    (repo / ".beacon" / "project.json").write_text(
        '{"milestones": [{"id": "ms-1"}]}\n', encoding="utf-8")
    rc, out = _run_gate(repo)
    assert rc == 0, f"beacon の書き込みだけで止まった: {out}"


def test_non_ascii_beacon_churn_passes(repo):
    (repo / ".beacon" / "documents" / "日本語の設計メモ.md").write_text(
        "# changed\n", encoding="utf-8")
    rc, out = _run_gate(repo)
    assert rc == 0, f"non-ASCII な .beacon/ の変更で止まった: {out}"


def test_real_change_still_blocks(repo):
    (repo / "src" / "app.py").write_text("x = 2\n", encoding="utf-8")
    rc, out = _run_gate(repo)
    assert rc == 1, f"実コードが汚れているのに通った: {out}"
    assert "src/app.py" in out


def test_dot_file_outside_beacon_still_blocks(repo):
    (repo / ".gitignore").write_text("*.pyc\n*.log\n", encoding="utf-8")
    rc, out = _run_gate(repo)
    assert rc == 1, f".gitignore の変更が素通りした: {out}"
    assert ".gitignore" in out


def test_non_ascii_user_file_is_named_readably(repo):
    (repo / "日本語ファイル.txt").write_text("a\n", encoding="utf-8")
    _git(str(repo), "add", "-A")
    rc, out = _run_gate(repo)
    assert rc == 1
    assert "日本語ファイル.txt" in out, f"8 進エスケープのまま出ている: {out}"


def test_mixed_blocks_and_names_only_user_files(repo):
    (repo / "src" / "app.py").write_text("x = 3\n", encoding="utf-8")
    (repo / ".beacon" / "tool-unregistered.json").write_text('{"a": 1}\n', encoding="utf-8")
    rc, out = _run_gate(repo)
    assert rc == 1
    assert "src/app.py" in out
    assert "tool-unregistered" not in out, "beacon 自身のファイルを名指ししている"


def test_clean_tree_passes(repo):
    rc, out = _run_gate(repo)
    assert rc == 0, out


def test_git_failure_blocks(tmp_path):
    d = tmp_path / "not-a-repo"
    d.mkdir()
    rc, out = _run_gate(d)
    assert rc == 1, f"git repo でないのに通った: {out}"


def test_log_gate_frontend_parity_gap():
    py = open(DISPATCH_PY, encoding="utf-8").read()
    assert "uncommitted changes detected" not in py, (
        "python フロントに dirty gate が入った。両フロントで規則が揃ったので、"
        "この試験を消して両方を測る試験に置き換えること"
    )
