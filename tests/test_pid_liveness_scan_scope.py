from __future__ import annotations

import re
import importlib.util
import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
GUARD = ROOT / "scripts" / "check-pid-liveness.py"


def _load_guard():
    spec = importlib.util.spec_from_file_location("check_pid_liveness", GUARD)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["check_pid_liveness"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_tool_workspace_is_excluded():
    mod = _load_guard()
    assert ".claude" in mod.SKIP_DIRS


def test_the_premise_holds_claude_dir_is_not_tracked():
    out = subprocess.run(["git", "ls-files", ".claude"], cwd=ROOT,
                         capture_output=True, text=True, timeout=60)
    tracked = [ln for ln in out.stdout.splitlines() if ln.strip()]
    assert tracked == [], (
        ".claude/ が git 管理下に入りました。走査から外したままだと製品コードの"
        f"盲点になります。追跡されているもの: {tracked[:5]}")


VIOLATION = (
    "import os\n"
    "\n"
    "def probe(pid):\n"
    "    os.kill(pid, 0)\n"
    "    return True\n"
)


def _run_guard(root: pathlib.Path):
    r = subprocess.run(
        [sys.executable, str(GUARD), "--strict", "--root", str(root)],
        capture_output=True, text=True, timeout=300)
    return r.returncode, r.stdout + r.stderr


def test_a_violation_in_a_scanned_directory_is_reported(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "probe.py").write_text(VIOLATION, encoding="utf-8")
    rc, out = _run_guard(tmp_path)
    assert rc != 0, f"走査先の違反を見逃しました:\n{out}"
    assert "lib/probe.py" in out


def test_the_same_violation_under_the_tool_workspace_is_not_reported(tmp_path):
    nested = tmp_path / ".claude" / "worktrees" / "agent-deadbeef" / "lib"
    nested.mkdir(parents=True)
    (nested / "probe.py").write_text(VIOLATION, encoding="utf-8")
    rc, out = _run_guard(tmp_path)
    assert rc == 0, f".claude/ の下を歩いています:\n{out}"
    assert "agent-deadbeef" not in out


@pytest.mark.parametrize("skipped", sorted({".claude", ".worktrees", ".trash"}))
def test_each_excluded_directory_actually_stops_the_walk(tmp_path, skipped):
    nested = tmp_path / skipped / "deep" / "lib"
    nested.mkdir(parents=True)
    (nested / "probe.py").write_text(VIOLATION, encoding="utf-8")
    rc, out = _run_guard(tmp_path)
    assert rc == 0, f"{skipped}/ の下を歩いています:\n{out}"


def test_repo_root_itself_stays_clean():
    rc, out = _run_guard(ROOT)
    assert rc == 0, out
    assert "ok" in out


_VERIFY = ROOT / "scripts" / "verify-on-running-board.sh"


def _verdict(before_fails, after_fails, before_second_fails):
    r = subprocess.run(
        ["bash", str(_VERIFY), "--verdict",
         str(before_fails), str(after_fails), str(before_second_fails)],
        capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr


def test_running_board_verification_procedure_exists():
    assert _VERIFY.is_file(), f"手順がありません: {_VERIFY}"
    assert os.access(_VERIFY, os.X_OK), "実行できる形になっていません"


def test_verdict_says_not_fixed_when_the_new_side_fails():
    rc, out = _verdict(0, 4, 0)
    assert rc == 1, out
    assert "直っていません" in out


def test_verdict_says_fixed_only_with_a_failure_that_order_cannot_explain():
    rc, out = _verdict(3, 0, 2)
    assert rc == 0, out
    assert "直ったと言えます" in out


def test_verdict_refuses_when_the_old_side_never_failed():
    rc, out = _verdict(0, 0, 0)
    assert rc == 3, out
    assert "証拠になりません" in out


def test_verdict_refuses_a_difference_that_order_can_explain():
    rc, out = _verdict(3, 0, 0)
    assert rc == 3, out
    assert "順序で説明できて" in out
    assert "直ったと言えます" not in out


def test_verdict_entry_rejects_wrong_argument_counts():
    r = subprocess.run(["bash", str(_VERIFY), "--verdict", "1"],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "usage:" in (r.stdout + r.stderr)


def test_the_verdict_tests_would_catch_a_neutered_judgement(tmp_path):
    mutated = tmp_path / "mutated.sh"
    text = _VERIFY.read_text(encoding="utf-8")
    broken = text.replace(
        'if [ "$before_second_fails" -gt 0 ]; then',
        'if true; then  # before_second_fails / 順序では説明できない', 1)
    assert broken != text, "変異を当てる目印が見つからない (判定が動いた?)"
    mutated.write_text(broken, encoding="utf-8")
    r = subprocess.run(["bash", str(mutated), "--verdict", "3", "0", "0"],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "直ったと言えます" in r.stdout, (
        "変異が効いていない = この反転は何も確かめていない")


def test_procedure_queries_the_running_board_not_a_standalone_artifact():
    text = _VERIFY.read_text(encoding="utf-8")
    assert "/api/jump" in text, "盤に問い合わせていない"
    assert "/api/state" in text, "盤が応えるようになるのを待っていない"
    assert "/api/sessions" in text, "的を盤自身から取っていない"


def test_procedure_compares_before_and_after():
    text = _VERIFY.read_text(encoding="utf-8")
    for token in ("PORT_BEFORE", "PORT_AFTER", "sweep"):
        assert token in text, f"前後の比較の骨格が無い: {token}"


def test_procedure_does_not_use_mapfile():
    text = _VERIFY.read_text(encoding="utf-8")
    code = [ln for ln in text.splitlines() if not ln.lstrip().startswith("#")]
    assert not any("mapfile" in ln for ln in code), (
        "mapfile は macOS の bash 3.2 に無い")




_FLAG_PARITY = ROOT / "scripts" / "check-viewer-flag-parity.py"


def test_viewer_flag_parity_guard_passes_on_the_real_tree():
    r = subprocess.run([sys.executable, str(_FLAG_PARITY)], cwd=ROOT,
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr


def test_viewer_flag_parity_guard_goes_red_on_drift(tmp_path):
    import shutil

    tree = tmp_path / "repo"
    (tree / "viewer").mkdir(parents=True)
    (tree / "lib").mkdir()
    (tree / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "check-viewer-flag-parity.py",
                tree / "scripts" / "check-viewer-flag-parity.py")
    shutil.copy(ROOT / "lib" / "cmd_view.py", tree / "lib" / "cmd_view.py")
    go = (ROOT / "viewer" / "main.go").read_text(encoding="utf-8")
    broken = go.replace('flag.Bool("no-reuse"', 'flag.Bool("force-new"', 1)
    assert broken != go, "変異を当てる目印が無い (旗の定義の書き方が変わった?)"
    (tree / "viewer" / "main.go").write_text(broken, encoding="utf-8")

    r = subprocess.run(
        [sys.executable, str(tree / "scripts" / "check-viewer-flag-parity.py")],
        cwd=tree, capture_output=True, text=True, timeout=300)
    assert r.returncode == 1, (
        "Go 側の旗名を変えてもガードが緑のままでした:\n"
        f"{r.stdout}\n{r.stderr}")
    assert "no-reuse" in (r.stdout + r.stderr)


def test_viewer_flag_parity_guard_is_wired_into_ci():
    ci = (ROOT / "scripts" / "ci-strict-drift-guards.sh").read_text(
        encoding="utf-8")
    assert "check-viewer-flag-parity.py" in ci


def _help_view_description():
    r = subprocess.run([str(ROOT / "bin" / "beacon"), "view", "--help"],
                       cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout + r.stderr


def test_the_idle_default_is_declared_once_in_go_as_a_readable_literal():
    idle = (ROOT / "viewer" / "idle.go").read_text(encoding="utf-8")
    assert idle.count("defaultIdleTimeout = ") == 1, (
        "既定値の宣言が 1 箇所でない (写しが増えると片方だけ直る)")
    m = re.search(r"const defaultIdleTimeout = (.+)", idle)
    assert m, "既定値が `const defaultIdleTimeout = <literal>` の形で宣言されていない"
    literal = m.group(1).split("//")[0].strip()
    assert re.fullmatch(r"0|\d+ \* time\.(Minute|Second|Hour)", literal), (
        f"既定値が機械で読めない形になっている: {literal!r} —— "
        "文面との突き合わせ (check-idle-default-claims.py) は読めないと中立で "
        "終わるので、この形が崩れると検査が黙って無効になる")


def test_no_copy_says_the_default_depends_on_the_mode():
    help_text = _help_view_description()
    readme = (ROOT / "viewer" / "README.md").read_text(encoding="utf-8")
    idle = (ROOT / "viewer" / "idle.go").read_text(encoding="utf-8")

    assert "does not close itself" in help_text, (
        f"help 台帳が「既定では畳まない」と述べていない:\n{help_text}")
    assert "--idle-timeout" in help_text, (
        f"help 台帳に畳ませる口が出ていない (閉じ方が分からない):\n{help_text}")
    assert "盤は自ら畳みません" in readme, "README が「既定では畳まない」と述べていない"
    assert "設置した盤も自ら畳みません" in readme, (
        "README がモード依存の消滅を述べていない (設置側だけ別扱いに読める)")
    assert "モードに依らず畳まない" in idle, "実装側に反転の理由が無い"


def test_the_help_text_does_not_claim_an_unconditional_close():
    help_text = _help_view_description()
    assert "closes after 30m with nobody watching —" not in help_text, (
        "help がモードに関係なく畳むと述べている (実際は --expose で畳まない)")
