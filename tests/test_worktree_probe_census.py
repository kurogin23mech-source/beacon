from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / "scripts" / "check-worktree-probe-census.py"


def _run_guard(cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(GUARD)],
                          capture_output=True, text=True, cwd=str(cwd))


def test_the_guard_is_green_on_the_real_tree():
    r = _run_guard(ROOT)
    assert r.returncode == 0, (
        "実ツリーで台帳とズレている:\n" + r.stdout + r.stderr)
    assert "台帳どおり" in r.stdout, r.stdout


def test_the_guard_runs_without_pytest():
    src = GUARD.read_text(encoding="utf-8")
    assert "import pytest" not in src, "pytest に依存している"
    assert "\nimport ast" in src, "構文木で検査していない (緩い一致は偽の安全)"


def _probe_tree(tmp_path: Path, body: str, pkg: str = "lib") -> Path:
    d = tmp_path / pkg
    d.mkdir(parents=True, exist_ok=True)
    (d / "_probe_site.py").write_text(body, encoding="utf-8")
    return tmp_path


def _run_with_root(root: Path, *, strict: bool = True):
    cmd = [sys.executable, str(GUARD), "--root", str(root)]
    if strict:
        cmd.insert(2, "--strict")
    return subprocess.run(cmd, capture_output=True, text=True, cwd=str(ROOT))


def _added_sites(proc) -> set:
    out = proc.stdout + proc.stderr
    return {m.group(1).strip()
            for m in re.finditer(r"\+ 台帳に無い: (.+)", out)}


def test_a_literal_call_is_detected(tmp_path):
    root = _probe_tree(tmp_path,
        "import subprocess\n"
        "def _plain():\n"
        "    return subprocess.run(['git', 'rev-parse', '--git-common-dir'])\n")
    r = _run_with_root(root)
    added = _added_sites(r)
    assert any("_plain" in a for a in added), (
        "検知されなかった (追加分: %s)\n%s" % (sorted(added), r.stdout + r.stderr))

def test_an_arg_list_moved_into_a_variable_is_detected(tmp_path):
    root = _probe_tree(tmp_path,
        "import subprocess\n"
        "def _via_variable():\n"
        "    args = ['git', 'rev-parse', '--git-common-dir']\n"
        "    return subprocess.run(args)\n")
    r = _run_with_root(root)
    added = _added_sites(r)
    assert any("_via_variable" in a for a in added), (
        "検知されなかった (追加分: %s)\n%s" % (sorted(added), r.stdout + r.stderr))

def test_a_single_shell_string_is_detected(tmp_path):
    root = _probe_tree(tmp_path,
        "import subprocess\n"
        "def _via_shell():\n"
        "    return subprocess.run('git rev-parse --git-common-dir', shell=True)\n")
    r = _run_with_root(root)
    added = _added_sites(r)
    assert any("_via_shell" in a for a in added), (
        "検知されなかった (追加分: %s)\n%s" % (sorted(added), r.stdout + r.stderr))

def test_a_renamed_wrapper_is_detected(tmp_path):
    root = _probe_tree(tmp_path,
        "def _my_runner(cmd):\n"
        "    return cmd\n"
        "def _via_wrapper():\n"
        "    return _my_runner(['git', 'rev-parse', '--git-dir'])\n")
    r = _run_with_root(root)
    added = _added_sites(r)
    assert any("_via_wrapper" in a for a in added), (
        "検知されなかった (追加分: %s)\n%s" % (sorted(added), r.stdout + r.stderr))

def test_a_different_question_is_not_counted(tmp_path):
    root = _probe_tree(tmp_path,
        "import subprocess\n"
        "def _other_question():\n"
        "    return subprocess.run(['git', 'rev-parse', '--is-inside-work-tree'])\n")
    r = _run_with_root(root)
    added = _added_sites(r)
    assert added == set(), (
        "別の問いを worktree 判定として数えた (追加分: %s)" % sorted(added))

def test_a_probe_result_variable_does_not_poison_other_functions(tmp_path):
    root = _probe_tree(tmp_path,
        "import subprocess\n"
        "def _the_real_probe():\n"
        "    r = subprocess.run(['git', 'rev-parse', '--git-dir'])\n"
        "    return r.returncode == 0\n"
        "def _unrelated():\n"
        "    r = {'date': '2026-10-10'}\n"
        "    return str(r)\n")
    added = _added_sites(_run_with_root(root))
    assert any("_the_real_probe" in a for a in added), (
        "本物の判定を見逃した (追加分: %s)" % sorted(added))
    assert not any("_unrelated" in a for a in added), (
        "結果変数の名前が別の関数を巻き込んだ (追加分: %s)" % sorted(added))


def test_unknown_flags_are_refused(tmp_path):
    r = subprocess.run([sys.executable, str(GUARD), "--nonexistent-flag"],
                       capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 2, (
        "未知の旗が受け入れられた (EXIT=%s):\n%s" % (r.returncode, r.stdout + r.stderr))
    h = subprocess.run([sys.executable, str(GUARD), "--help"],
                       capture_output=True, text=True, cwd=str(ROOT))
    assert h.returncode == 0 and "--strict" in h.stdout, h.stdout + h.stderr


def test_strict_decides_the_exit_code(tmp_path):
    root = _probe_tree(tmp_path,
        "import subprocess\n"
        "def _plain():\n"
        "    return subprocess.run(['git', 'rev-parse', '--git-common-dir'])\n")
    lax = subprocess.run([sys.executable, str(GUARD), "--root", str(root)],
                         capture_output=True, text=True, cwd=str(ROOT))
    strict = _run_with_root(root)
    assert lax.returncode == 0, "既定で落ちている (姉妹と意味が違う)"
    assert strict.returncode != 0, "--strict で落ちない (CI の関門にならない)"
    assert any("_plain" in a for a in _added_sites(lax)), "既定でも報告は出るべき"


def test_the_guidance_names_only_the_docstring_that_declares_a_count(tmp_path):
    root = _probe_tree(tmp_path,
        "import subprocess\n"
        "def _plain():\n"
        "    return subprocess.run(['git', 'rev-parse', '--git-common-dir'])\n")
    out = _run_with_root(root).stderr
    assert "_worktree_shared_base" in out, (
        "件数を宣言している説明文が名指しされていない:\n" + out)
    assert "3 箇所の docstring" not in out, (
        "台帳と矛盾する prose が残っている:\n" + out)


def test_a_removed_site_turns_it_red(tmp_path):
    src = GUARD.read_text(encoding="utf-8")
    extra = src.replace(
        'CENSUS = frozenset({',
        'CENSUS = frozenset({\n    ("lib/nonexistent_module.py", "_gone"),', 1)
    assert extra != src, "CENSUS のアンカーが変わっている"
    tweaked = ROOT / "scripts" / "_census_probe_removed.py"
    tweaked.write_text(extra, encoding="utf-8")
    try:
        r = subprocess.run([sys.executable, str(tweaked), "--strict"],
                           capture_output=True, text=True, cwd=str(ROOT))
    finally:
        tweaked.rename(ROOT / ".trash" / "_census_probe_removed.py.used")
    assert r.returncode != 0, (
        "台帳にあるのに見つからない箇所が検知されなかった:\n" + r.stdout + r.stderr)
    assert "台帳にあるが見つからない" in (r.stdout + r.stderr), r.stdout + r.stderr


def test_tests_are_not_counted():
    src = GUARD.read_text(encoding="utf-8")
    assert '"tests"' not in src.split("SCAN_DIRS")[1].split(")")[0], (
        "tests/ が走査対象に入っている")
    hits = subprocess.run(
        ["grep", "-rl", "-e", "--git-common-dir", "tests/"],
        capture_output=True, text=True, cwd=str(ROOT))
    assert hits.stdout.strip(), "tests/ に stub が無い = この試験が何も測っていない"
    assert _run_guard(ROOT).returncode == 0
