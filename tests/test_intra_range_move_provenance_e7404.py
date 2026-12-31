import os
import subprocess
import sys
import pathlib

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import commands
import review_spine as rs


def test_no_moves_yields_no_reference():
    assert rs.build_intra_range_move_reference([]) is None
    assert rs.build_intra_range_move_reference(None) is None
    assert rs.build_intra_range_move_reference([{"path": "a"}]) is None


def test_reference_names_both_ends_and_the_commit():
    ref = rs.build_intra_range_move_reference(
        [{"path": ".trash/x/y.py", "from": "tests/y.py", "commit": "deadbee"}])
    assert ref["kind"] == "artifact-provenance"
    for needle in (".trash/x/y.py", "tests/y.py", "deadbee"):
        assert needle in ref["content"], ref["content"]
    assert ref["moves"][0]["from"] == "tests/y.py"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    def git(*args):
        subprocess.run(["git", *args], cwd=str(tmp_path), check=True,
                       capture_output=True)
    git("init", "-q")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    (tmp_path / "keep.py").write_text("x = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    monkeypatch.chdir(tmp_path)
    return tmp_path, git


def _base_head(repo_path):
    out = subprocess.run(["git", "log", "--format=%H", "--reverse"],
                         cwd=str(repo_path), capture_output=True, text=True)
    shas = out.stdout.split()
    return shas[0], shas[-1]


def test_created_then_moved_inside_the_range_is_reported(repo):
    path, git = repo
    (path / "tests").mkdir()
    (path / "tests" / "y.py").write_text("y = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "create in tests/")
    (path / "trash").mkdir()
    git("mv", "tests/y.py", "trash/y.py")
    git("commit", "-q", "-m", "retire to trash/")
    base, head = _base_head(path)

    moves = commands._intra_range_moves(base, head)
    assert [(m["path"], m["from"]) for m in moves] == [
        ("trash/y.py", "tests/y.py")], moves
    assert moves[0]["commit"], moves


def test_move_of_a_file_that_existed_at_base_is_not_reported(repo):
    path, git = repo
    moves_before = commands._intra_range_moves(*_base_head(path))
    assert moves_before == []
    git("mv", "keep.py", "kept.py")
    git("commit", "-q", "-m", "rename a file that existed at base")
    base, head = _base_head(path)
    out = subprocess.run(["git", "diff", "--name-status", f"{base}..{head}"],
                         cwd=str(path), capture_output=True, text=True)
    assert out.stdout.startswith("R"), out.stdout
    assert commands._intra_range_moves(base, head) == []


def test_unresolvable_range_yields_nothing(repo):
    path, _git = repo
    base, head = _base_head(path)
    assert commands._intra_range_moves("", head) == []
    assert commands._intra_range_moves(base, "") == []
    assert commands._intra_range_moves("0" * 40, head) == []


def test_move_with_content_change_still_reported(repo):
    path, git = repo
    (path / "src").mkdir()
    (path / "src" / "z.py").write_text("\n".join(f"line {i}" for i in range(40)),
                                       encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "create")
    (path / "dst").mkdir()
    git("mv", "src/z.py", "dst/z.py")
    (path / "dst" / "z.py").write_text(
        "\n".join(f"line {i}" for i in range(40)) + "\nextra\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "retire and edit")
    base, head = _base_head(path)
    moves = commands._intra_range_moves(base, head)
    assert [(m["path"], m["from"]) for m in moves] == [
        ("dst/z.py", "src/z.py")], moves
    out = subprocess.run(["git", "diff", f"{base}..{head}"],
                         cwd=str(path), capture_output=True, text=True)
    assert "extra" in out.stdout


def test_both_collection_paths_call_the_single_entry():
    import ast
    src = (pathlib.Path(__file__).resolve().parents[1] / "lib" / "commands.py"
           ).read_text(encoding="utf-8")
    tree = ast.parse(src)
    callers = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for sub in ast.walk(node):
            if (isinstance(sub, ast.Call)
                    and isinstance(sub.func, ast.Name)
                    and sub.func.id == "_artifact_move_reference"):
                callers.add(node.name)
    assert callers == {"cmd_review_context", "cmd_review_batch_context"}, callers


def test_diff_ref_path_resolves_the_range(repo):
    path, git = repo
    (path / "tests").mkdir()
    (path / "tests" / "y.py").write_text("y = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "create")
    git("mv", "tests/y.py", "y.py")
    git("commit", "-q", "-m", "move to root")
    base, head = _base_head(path)
    ref = commands._artifact_move_reference(diff_ref=f"{base}...{head}")
    assert ref is not None and "tests/y.py" in ref["content"], ref
    ref2 = commands._artifact_move_reference(diff_ref=f"{base}..{head}")
    assert ref2 is not None and "tests/y.py" in ref2["content"], ref2


def test_multi_hop_move_reports_only_the_path_that_exists_at_head(repo):
    path, git = repo
    (path / "tests").mkdir()
    (path / "tests" / "y.py").write_text("y = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "create in tests/")
    git("mv", "tests/y.py", "tests/intermediate.py")
    git("commit", "-q", "-m", "rename once")
    (path / "trash").mkdir()
    git("mv", "tests/intermediate.py", "trash/y.py")
    git("commit", "-q", "-m", "retire to trash/")
    base, head = _base_head(path)

    moves = commands._intra_range_moves(base, head)
    assert [(m["path"], m["from"]) for m in moves] == [
        ("trash/y.py", "tests/y.py")], moves
    assert all(m["path"] != "tests/intermediate.py" for m in moves), moves
    ref = commands._artifact_move_reference(diff_ref=f"{base}...{head}")
    if "tests/intermediate.py" in ref["content"]:
        assert "現在の置き場所ではない" in ref["content"], ref["content"]
    out = subprocess.run(["git", "diff", "--name-status", f"{base}..{head}"],
                         cwd=str(path), capture_output=True, text=True)
    assert "intermediate" not in out.stdout, out.stdout


def test_every_reported_destination_exists_at_head(repo):
    path, git = repo
    (path / "a").mkdir()
    (path / "a" / "one.py").write_text("1\n", encoding="utf-8")
    (path / "a" / "two.py").write_text("2\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "create two")
    (path / "b").mkdir()
    git("mv", "a/one.py", "b/one.py")
    git("mv", "a/two.py", "a/two_mid.py")
    git("commit", "-q", "-m", "move both once")
    git("mv", "a/two_mid.py", "b/two.py")
    git("commit", "-q", "-m", "move two again")
    base, head = _base_head(path)
    moves = commands._intra_range_moves(base, head)
    assert moves, "何も検出していない (前提が崩れている)"
    for m in moves:
        ok = subprocess.run(["git", "cat-file", "-e", f"{head}:{m['path']}"],
                            cwd=str(path), capture_output=True)
        assert ok.returncode == 0, f"head に無いパスを名指している: {m}"


def test_note_uses_the_sha_the_diff_was_pinned_to(monkeypatch, repo):
    path, git = repo
    (path / "tests").mkdir()
    (path / "tests" / "y.py").write_text("y = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "create")
    git("mv", "tests/y.py", "y.py")
    git("commit", "-q", "-m", "move")
    base, head = _base_head(path)

    monkeypatch.setattr(commands.gh_port, "pr_base_head", lambda *a: (base, "f" * 40))
    gaps = []
    ref = commands._artifact_move_reference(pr="1", head_sha=head, gaps=gaps)
    assert ref is not None and "tests/y.py" in ref["content"], ref
    assert any("head" in g and head[:12] in g for g in gaps), gaps


def test_no_gap_when_the_two_shas_agree(monkeypatch, repo):
    path, git = repo
    (path / "tests").mkdir()
    (path / "tests" / "y.py").write_text("y = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "create")
    git("mv", "tests/y.py", "y.py")
    git("commit", "-q", "-m", "move")
    base, head = _base_head(path)
    monkeypatch.setattr(commands.gh_port, "pr_base_head", lambda *a: (base, head))
    gaps = []
    ref = commands._artifact_move_reference(pr="1", head_sha=head, gaps=gaps)
    assert ref is not None, ref
    assert gaps == [], gaps


def test_round_trip_move_is_not_reported(repo):
    path, git = repo
    (path / "tests").mkdir()
    (path / "tests" / "y.py").write_text("y = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "base has tests/y.py")
    base_with_file = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(path),
                                    capture_output=True, text=True).stdout.strip()
    (path / "trash").mkdir()
    git("mv", "tests/y.py", "trash/y.py")
    git("commit", "-q", "-m", "retire")
    git("mv", "trash/y.py", "tests/y.py")
    git("commit", "-q", "-m", "restore")
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(path),
                          capture_output=True, text=True).stdout.strip()
    out = subprocess.run(["git", "diff", "--name-status", f"{base_with_file}..{head}"],
                         cwd=str(path), capture_output=True, text=True)
    assert out.stdout.strip() == "", out.stdout
    assert commands._intra_range_moves(base_with_file, head) == []
    assert commands._artifact_move_reference(
        diff_ref=f"{base_with_file}...{head}") is None


def test_three_node_cycle_is_not_reported(repo):
    path, git = repo
    for d in ("a", "b", "c"):
        (path / d).mkdir()
    (path / "a" / "f.py").write_text("f = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "base has a/f.py")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(path),
                          capture_output=True, text=True).stdout.strip()
    git("mv", "a/f.py", "b/f.py")
    git("commit", "-q", "-m", "a->b")
    git("mv", "b/f.py", "c/f.py")
    git("commit", "-q", "-m", "b->c")
    git("mv", "c/f.py", "a/f.py")
    git("commit", "-q", "-m", "c->a")
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(path),
                          capture_output=True, text=True).stdout.strip()
    moves = commands._intra_range_moves(base, head)
    assert all("b/f.py" != m["from"] and "c/f.py" != m["from"] for m in moves), moves
    assert moves == [], moves


def test_every_reported_source_is_absent_at_base(repo):
    path, git = repo
    (path / "src").mkdir()
    (path / "src" / "new.py").write_text("n = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "create new.py inside range")
    (path / "dst").mkdir()
    git("mv", "src/new.py", "dst/new.py")
    git("mv", "keep.py", "dst/keep.py")
    git("commit", "-q", "-m", "move both")
    base, head = _base_head(path)
    moves = commands._intra_range_moves(base, head)
    assert moves, "何も検出していない (前提が崩れている)"
    for m in moves:
        at_base = subprocess.run(["git", "cat-file", "-e", f"{base}:{m['from']}"],
                                 cwd=str(path), capture_output=True)
        assert at_base.returncode != 0, f"base に在る由来を報告している: {m}"
    assert all(m["from"] != "keep.py" for m in moves), moves


def test_cycle_of_a_file_created_inside_the_range_is_not_reported(repo):
    path, git = repo
    (path / "a").mkdir()
    (path / "b").mkdir()
    (path / "a" / "made.py").write_text("m = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "create inside range")
    git("mv", "a/made.py", "b/made.py")
    git("commit", "-q", "-m", "a->b")
    git("mv", "b/made.py", "a/made.py")
    git("commit", "-q", "-m", "b->a (cycle, origin absent at base)")
    base, head = _base_head(path)
    at_base = subprocess.run(["git", "cat-file", "-e", f"{base}:a/made.py"],
                             cwd=str(path), capture_output=True)
    assert at_base.returncode != 0, "前提が崩れている (base に在る)"
    moves = commands._intra_range_moves(base, head)
    assert all(m["path"] != m["from"] for m in moves), moves
    assert moves == [], moves


def test_multi_hop_note_is_verifiable_commit_by_commit(repo):
    path, git = repo
    (path / "tests").mkdir()
    (path / "tests" / "y.py").write_text("y = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "create in tests/")
    git("mv", "tests/y.py", "tests/intermediate.py")
    git("commit", "-q", "-m", "rename once")
    (path / "trash").mkdir()
    git("mv", "tests/intermediate.py", "trash/y.py")
    git("commit", "-q", "-m", "retire to trash/")
    base, head = _base_head(path)

    moves = commands._intra_range_moves(base, head)
    assert len(moves) == 1, moves
    hops = moves[0].get("hops") or []
    assert len(hops) == 2, hops
    assert hops[0]["from"] == moves[0]["from"], hops
    assert hops[-1]["to"] == moves[0]["path"], hops
    for a, b in zip(hops, hops[1:]):
        assert a["to"] == b["from"], (a, b)
    for h in hops:
        out = subprocess.run(
            ["git", "show", "--name-status", "--format=", h["commit"]],
            cwd=str(path), capture_output=True, text=True)
        assert out.returncode == 0, out.stderr
        assert h["from"] in out.stdout and h["to"] in out.stdout, (
            f"ホップ {h} が commit {h['commit']} で裏取りできない:\n{out.stdout}")


def test_multi_hop_reference_shows_the_trail_with_commits(repo):
    path, git = repo
    (path / "tests").mkdir()
    (path / "tests" / "y.py").write_text("y = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "create")
    git("mv", "tests/y.py", "tests/mid.py")
    git("commit", "-q", "-m", "hop 1")
    (path / "trash").mkdir()
    git("mv", "tests/mid.py", "trash/y.py")
    git("commit", "-q", "-m", "hop 2")
    base, head = _base_head(path)
    ref = commands._artifact_move_reference(diff_ref=f"{base}...{head}")
    assert ref is not None, ref
    content = ref["content"]
    assert "道筋" in content, content
    for h in ref["moves"][0]["hops"]:
        assert h["commit"] in content, (h, content)
    assert "現在の置き場所ではない" in content, content
    trail_line = [ln for ln in content.splitlines() if "道筋" in ln][0]
    mv = ref["moves"][0]
    assert trail_line.index(mv["from"]) < trail_line.rindex(mv["path"]), trail_line


def test_single_hop_note_has_no_trail(repo):
    path, git = repo
    (path / "tests").mkdir()
    (path / "tests" / "y.py").write_text("y = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "create")
    git("mv", "tests/y.py", "y.py")
    git("commit", "-q", "-m", "move once")
    base, head = _base_head(path)
    ref = commands._artifact_move_reference(diff_ref=f"{base}...{head}")
    assert ref is not None and "道筋" not in ref["content"], ref["content"]


def _commit_all(path, git, msg):
    git("add", "-A")
    git("commit", "-q", "-m", msg)


def test_path_reuse_keeps_each_chain_separate(repo):
    path, git = repo
    for d in ("p0dir", "q0dir", "xdir", "ydir"):
        (path / d).mkdir()
    (path / "p0dir" / "p0.py").write_text("a\n", encoding="utf-8")
    _commit_all(path, git, "create p0 inside range")
    git("mv", "p0dir/p0.py", "xdir/x.py")
    git("commit", "-q", "-m", "p0 -> X")
    git("mv", "xdir/x.py", "ydir/y.py")
    git("commit", "-q", "-m", "X -> Y")
    (path / "q0dir" / "q0.py").write_text("b\n", encoding="utf-8")
    _commit_all(path, git, "create q0 inside range")
    git("mv", "q0dir/q0.py", "xdir/x.py")
    git("commit", "-q", "-m", "q0 -> X (path reuse)")
    base, head = _base_head(path)

    moves = {m["path"]: m for m in commands._intra_range_moves(base, head)}
    assert moves["ydir/y.py"]["from"] == "p0dir/p0.py", moves
    assert [(h["from"], h["to"]) for h in moves["ydir/y.py"]["hops"]] == [
        ("p0dir/p0.py", "xdir/x.py"), ("xdir/x.py", "ydir/y.py")], moves
    assert moves["xdir/x.py"]["from"] == "q0dir/q0.py", moves
    assert len(moves["xdir/x.py"]["hops"]) == 1, moves


def test_path_reuse_does_not_swallow_the_real_move(repo):
    path, git = repo
    for d in ("p0dir", "xdir", "ydir"):
        (path / d).mkdir()
    (path / "q0_at_base.py").write_text("q\n", encoding="utf-8")
    _commit_all(path, git, "base has q0_at_base.py")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(path),
                          capture_output=True, text=True).stdout.strip()
    (path / "p0dir" / "p0.py").write_text("a\n", encoding="utf-8")
    _commit_all(path, git, "create p0 inside range")
    git("mv", "p0dir/p0.py", "xdir/x.py")
    git("commit", "-q", "-m", "p0 -> X")
    git("mv", "xdir/x.py", "ydir/y.py")
    git("commit", "-q", "-m", "X -> Y")
    git("mv", "q0_at_base.py", "xdir/x.py")
    git("commit", "-q", "-m", "q0(at base) -> X (path reuse)")
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(path),
                          capture_output=True, text=True).stdout.strip()

    out = subprocess.run(["git", "diff", "--name-status", f"{base}..{head}"],
                         cwd=str(path), capture_output=True, text=True)
    assert "A\tydir/y.py" in out.stdout, out.stdout
    at_base = subprocess.run(["git", "cat-file", "-e", f"{base}:p0dir/p0.py"],
                             cwd=str(path), capture_output=True)
    assert at_base.returncode != 0, "前提が崩れている"

    moves = {m["path"]: m for m in commands._intra_range_moves(base, head)}
    assert "ydir/y.py" in moves, f"本来の移動が落ちている: {moves}"
    assert moves["ydir/y.py"]["from"] == "p0dir/p0.py", moves
    assert "xdir/x.py" not in moves, moves


def test_no_backward_walk_remains(repo):
    import ast
    src = (pathlib.Path(__file__).resolve().parents[1] / "lib" / "commands.py"
           ).read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "_intra_range_moves")
    whiles = [n for n in ast.walk(fn) if isinstance(n, ast.While)]
    assert whiles == [], f"後ろ向きの走査が戻っている: {len(whiles)} 個の while"


def test_freed_path_refilled_by_a_new_file_does_not_inherit_the_old_origin(repo):
    path, git = repo
    for d in ("p0dir", "xdir", "ydir", "zdir"):
        (path / d).mkdir()
    (path / "p0dir" / "p0.py").write_text("a\n", encoding="utf-8")
    _commit_all(path, git, "create p0 inside range")
    git("mv", "p0dir/p0.py", "xdir/x.py")
    git("commit", "-q", "-m", "p0 -> X")
    git("mv", "xdir/x.py", "ydir/y.py")
    git("commit", "-q", "-m", "X -> Y (X is now free)")
    (path / "xdir" / "x.py").write_text("brand new\n", encoding="utf-8")
    _commit_all(path, git, "create a NEW file at the freed path X")
    git("mv", "xdir/x.py", "zdir/z.py")
    git("commit", "-q", "-m", "X -> Z (the new file moves)")
    base, head = _base_head(path)

    moves = {m["path"]: m for m in commands._intra_range_moves(base, head)}
    assert moves["zdir/z.py"]["from"] == "xdir/x.py", moves
    assert len(moves["zdir/z.py"]["hops"]) == 1, moves
    assert moves["ydir/y.py"]["from"] == "p0dir/p0.py", moves


def test_moved_then_heavily_rewritten_is_reported(repo):
    path, git = repo
    (path / "old").mkdir()
    (path / "new").mkdir()
    (path / "old" / "f.py").write_text(
        "\n".join(f"original line {i}" for i in range(60)) + "\n", encoding="utf-8")
    _commit_all(path, git, "base has old/f.py")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(path),
                          capture_output=True, text=True).stdout.strip()
    git("mv", "old/f.py", "new/f.py")
    git("commit", "-q", "-m", "move to new/")
    (path / "new" / "f.py").write_text(
        "\n".join(f"completely rewritten {i}" for i in range(60)) + "\n",
        encoding="utf-8")
    _commit_all(path, git, "rewrite heavily")
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(path),
                          capture_output=True, text=True).stdout.strip()

    out = subprocess.run(["git", "diff", "--name-status", "-M", f"{base}..{head}"],
                         cwd=str(path), capture_output=True, text=True)
    assert "R" not in out.stdout.split("\t")[0], out.stdout
    assert "A\tnew/f.py" in out.stdout and "D\told/f.py" in out.stdout, out.stdout
    at_base = subprocess.run(["git", "cat-file", "-e", f"{base}:old/f.py"],
                             cwd=str(path), capture_output=True)
    assert at_base.returncode == 0, "前提が崩れている"

    moves = commands._intra_range_moves(base, head)
    assert [(m["path"], m["from"]) for m in moves] == [
        ("new/f.py", "old/f.py")], moves


def test_plain_rename_the_diff_already_shows_is_not_reported(repo):
    path, git = repo
    git("mv", "keep.py", "kept.py")
    git("commit", "-q", "-m", "plain rename of a file present at base")
    base, head = _base_head(path)
    out = subprocess.run(["git", "diff", "--name-status", "-M", f"{base}..{head}"],
                         cwd=str(path), capture_output=True, text=True)
    assert out.stdout.startswith("R"), out.stdout
    assert commands._intra_range_moves(base, head) == []


def _diverged_with_independent_add(repo):
    path, git = repo
    fork = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(path),
                          capture_output=True, text=True).stdout.strip()
    git("checkout", "-q", "-b", "feature")
    (path / "tests").mkdir()
    (path / "tests" / "y.py").write_text("y = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "create in tests/")
    (path / "trash").mkdir()
    git("mv", "tests/y.py", "trash/y.py")
    git("commit", "-q", "-m", "retire to trash/")
    feature = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(path),
                             capture_output=True, text=True).stdout.strip()
    git("checkout", "-q", fork)
    git("checkout", "-q", "-b", "mainline")
    (path / "tests").mkdir(exist_ok=True)
    (path / "tests" / "y.py").write_text("y = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "mainline adds the same file independently")
    mainline = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(path),
                              capture_output=True, text=True).stdout.strip()
    return fork, mainline, feature


def test_three_dot_ref_measures_against_the_fork_point(repo):
    _fork, mainline, feature = _diverged_with_independent_add(repo)
    shown = subprocess.run(["git", "diff", "--name-status", f"{mainline}...{feature}"],
                           capture_output=True, text=True).stdout
    assert shown.split() == ["A", "trash/y.py"], shown
    gaps = []
    ref = commands._artifact_move_reference(diff_ref=f"{mainline}...{feature}",
                                            gaps=gaps)
    assert ref is not None and "tests/y.py" in ref["content"], (ref, gaps)


def test_two_dot_ref_keeps_using_the_left_side(repo):
    _fork, mainline, feature = _diverged_with_independent_add(repo)
    shown = subprocess.run(["git", "diff", "--name-status", "-M",
                            f"{mainline}..{feature}"],
                           capture_output=True, text=True).stdout
    assert shown.startswith("R"), shown
    assert commands._artifact_move_reference(
        diff_ref=f"{mainline}..{feature}") is None


def test_pr_path_measures_against_the_fork_point_too(monkeypatch, repo):
    _fork, mainline, feature = _diverged_with_independent_add(repo)
    monkeypatch.setattr(commands.gh_port, "pr_base_head", lambda *a: (mainline, feature))
    gaps = []
    ref = commands._artifact_move_reference(pr="1", head_sha=feature, gaps=gaps)
    assert ref is not None and "tests/y.py" in ref["content"], (ref, gaps)


def test_unresolvable_fork_point_is_disclosed_not_guessed(monkeypatch, repo):
    _fork, mainline, feature = _diverged_with_independent_add(repo)
    real = commands._git_ok
    monkeypatch.setattr(
        commands, "_git_ok",
        lambda argv: (False, "") if argv[:2] == ["git", "merge-base"] else real(argv))
    gaps = []
    ref = commands._artifact_move_reference(diff_ref=f"{mainline}...{feature}",
                                            gaps=gaps)
    assert ref is None
    assert any("分岐点" in g for g in gaps), gaps


def _rev(path, ref="HEAD"):
    return subprocess.run(["git", "rev-parse", ref], cwd=str(path),
                          capture_output=True, text=True).stdout.strip()


def _merge_with_move_during_resolution(path, git, base):
    git("checkout", "-q", "-b", "feat", base)
    (path / "t").mkdir()
    (path / "t" / "y.py").write_text("y = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "create t/y.py")
    (path / "keep.py").write_text("x = 'feature'\n", encoding="utf-8")
    git("commit", "-q", "-am", "feature edits keep")
    git("checkout", "-q", "-b", "mainline2", base)
    (path / "keep.py").write_text("x = 'mainline'\n", encoding="utf-8")
    git("commit", "-q", "-am", "mainline edits keep")
    mainline = _rev(path)
    git("checkout", "-q", "feat")
    subprocess.run(["git", "merge", "-q", "mainline2"], cwd=str(path),
                   capture_output=True)
    (path / "keep.py").write_text("x = 'resolved'\n", encoding="utf-8")
    (path / "trash").mkdir()
    git("mv", "t/y.py", "trash/y.py")
    git("add", "-A")
    git("commit", "-q", "-m", "merge mainline, retire t/y.py while resolving")
    return mainline, _rev(path)


def test_a_move_during_merge_resolution_is_named_in_gaps(repo):
    path, git = repo
    base = _rev(path)
    _mainline, head = _merge_with_move_during_resolution(path, git, base)
    gaps = []
    commands._artifact_move_reference(diff_ref=f"{base}..{head}", gaps=gaps)
    hit = [g for g in gaps if "衝突解消" in g]
    assert hit and "t/y.py → trash/y.py" in hit[0], gaps


def test_a_clean_merge_says_nothing(repo):
    path, git = repo
    base = _rev(path)
    git("checkout", "-q", "-b", "side")
    (path / "side.py").write_text("s = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "side")
    git("checkout", "-q", "-b", "work", base)
    (path / "work.py").write_text("w = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "work")
    git("merge", "-q", "--no-edit", "side")
    gaps = []
    commands._artifact_move_reference(diff_ref=f"{base}...{_rev(path)}", gaps=gaps)
    assert gaps == [], gaps


def test_a_resolving_merge_before_the_range_is_not_counted(repo):
    path, git = repo
    base0 = _rev(path)
    _mainline, merged = _merge_with_move_during_resolution(path, git, base0)
    (path / "after.py").write_text("a = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "after the merge")
    gaps = []
    commands._artifact_move_reference(diff_ref=f"{merged}..{_rev(path)}", gaps=gaps)
    assert gaps == [], gaps


def test_three_dot_ignores_a_resolving_merge_on_the_mainline_side(repo):
    path, git = repo
    fork = _rev(path)
    git("checkout", "-q", "-b", "topic")
    (path / "topic.py").write_text("t = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "topic")
    topic = _rev(path)
    _mainline, main_tip = _merge_with_move_during_resolution(path, git, fork)
    gaps = []
    commands._artifact_move_reference(diff_ref=f"{main_tip}...{topic}", gaps=gaps)
    assert not [g for g in gaps if "衝突解消" in g], gaps


def test_no_merge_no_merge_gap(repo):
    path, git = repo
    (path / "a.py").write_text("a = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "a")
    base, head = _base_head(path)
    gaps = []
    commands._artifact_move_reference(diff_ref=f"{base}...{head}", gaps=gaps)
    assert gaps == [], gaps


def test_unmeasurable_merges_are_not_folded_into_none(monkeypatch, repo):
    path, git = repo
    (path / "a.py").write_text("a = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "a")
    base, head = _base_head(path)
    real = commands._git_ok
    monkeypatch.setattr(
        commands, "_git_ok",
        lambda argv: (False, "") if argv[:3] == ["git", "rev-list", "--merges"]
        else real(argv))
    gaps = []
    commands._artifact_move_reference(diff_ref=f"{base}..{head}", gaps=gaps)
    assert any("測れませんでした" in g for g in gaps), gaps


def test_a_single_ref_says_why_there_is_no_note(repo):
    path, git = repo
    gaps = []
    assert commands._artifact_move_reference(diff_ref="HEAD", gaps=gaps) is None
    assert any("範囲" in g for g in gaps), gaps


def _merge_resolving_with(path, git, base, action):
    git("checkout", "-q", "-b", "feat2", base)
    (path / "old.py").write_text("o = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "create old.py")
    (path / "keep.py").write_text("x = 'f'\n", encoding="utf-8")
    git("commit", "-q", "-am", "feature edits keep")
    git("checkout", "-q", "-b", "main3", base)
    (path / "keep.py").write_text("x = 'm'\n", encoding="utf-8")
    git("commit", "-q", "-am", "mainline edits keep")
    git("checkout", "-q", "feat2")
    subprocess.run(["git", "merge", "-q", "main3"], cwd=str(path),
                   capture_output=True)
    (path / "keep.py").write_text("x = 'r'\n", encoding="utf-8")
    action(path, git)
    git("add", "-A")
    git("commit", "-q", "-m", "merge with an extra change while resolving")
    return _rev(path)


def test_an_add_during_merge_resolution_is_named(repo):
    path, git = repo
    base = _rev(path)

    def _add(p, g):
        (p / "added.py").write_text("a = 1\n", encoding="utf-8")
    head = _merge_resolving_with(path, git, base, _add)
    gaps = []
    commands._artifact_move_reference(diff_ref=f"{base}..{head}", gaps=gaps)
    assert any("added.py (追加)" in g for g in gaps), gaps


def test_a_delete_during_merge_resolution_is_named(repo):
    path, git = repo
    base = _rev(path)

    def _delete(p, g):
        g("rm", "-q", "old.py")
    head = _merge_resolving_with(path, git, base, _delete)
    gaps = []
    commands._artifact_move_reference(diff_ref=f"{base}..{head}", gaps=gaps)
    assert any("old.py (削除)" in g for g in gaps), gaps


def test_an_unmeasurable_resolution_is_disclosed(monkeypatch, repo):
    path, git = repo
    base = _rev(path)
    head = _merge_resolving_with(path, git, base, lambda p, g: None)
    real = commands._git_ok
    monkeypatch.setattr(
        commands, "_git_ok",
        lambda argv: (False, "") if "--remerge-diff" in argv else real(argv))
    gaps = []
    commands._artifact_move_reference(diff_ref=f"{base}..{head}", gaps=gaps)
    assert any("衝突解消の中身を測れませんでした" in g for g in gaps), gaps


def test_gh_failure_is_disclosed(monkeypatch, repo):
    def boom(*_a):
        raise RuntimeError("HTTP 401")
    monkeypatch.setattr(commands.gh_port, "pr_base_head", boom)
    gaps = []
    assert commands._artifact_move_reference(pr="1", head_sha="", gaps=gaps) is None
    assert any("gh から解決できません" in g for g in gaps), gaps


def test_no_range_requested_says_nothing(repo):
    gaps = []
    assert commands._artifact_move_reference(gaps=gaps) is None
    assert gaps == [], gaps
