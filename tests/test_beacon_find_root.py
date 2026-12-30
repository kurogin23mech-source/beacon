import os
import subprocess
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "bin" / "beacon-find-root"


def _expected_root_from(start: Path) -> Path:
    d = start.resolve()
    while True:
        if (d / ".beacon" / "project.json").is_file():
            return d
        if d.parent == d:
            raise RuntimeError(f"No .beacon/project.json found walking up from {start}")
        d = d.parent


def _run(cwd: Path) -> tuple[int, str]:
    r = subprocess.run(
        [str(SCRIPT)],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=10,
    )
    return r.returncode, r.stdout.strip()


def test_script_is_executable():
    assert SCRIPT.is_file()
    assert os.access(SCRIPT, os.X_OK)


def test_finds_root_from_repo_root(tmp_path):
    project = tmp_path / "myproj"
    project.mkdir()
    (project / ".beacon").mkdir()
    (project / ".beacon" / "project.json").write_text("{}")
    code, out = _run(project)
    assert code == 0
    assert Path(out) == project


def test_walks_up_from_subdirectory(tmp_path):
    project = tmp_path / "myproj"
    project.mkdir()
    (project / ".beacon").mkdir()
    (project / ".beacon" / "project.json").write_text("{}")
    sub = project / "lib"
    sub.mkdir()
    code, out = _run(sub)
    assert code == 0
    assert Path(out) == project


def test_walks_up_from_worktree_style_path(tmp_path):
    project = tmp_path / "myproj"
    project.mkdir()
    (project / ".beacon").mkdir()
    (project / ".beacon" / "project.json").write_text("{}")
    worktree = project / ".worktrees" / "ms-99-test"
    worktree.mkdir(parents=True)
    code, out = _run(worktree)
    assert code == 0
    assert Path(out) == project


def test_exits_nonzero_outside_beacon(tmp_path):
    code, out = _run(tmp_path)
    assert code == 1
    assert out == ""


def test_handles_path_with_spaces(tmp_path):
    project = tmp_path / "my project with spaces"
    project.mkdir()
    (project / ".beacon").mkdir()
    (project / ".beacon" / "project.json").write_text("{}")
    sub = project / "sub"
    sub.mkdir()
    code, out = _run(sub)
    assert code == 0
    assert Path(out) == project
