from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands


@pytest.fixture
def beacon_dir(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        bdir = Path(tmp) / ".beacon"
        bdir.mkdir()
        monkeypatch.chdir(tmp)
        monkeypatch.setenv("BEACON_PROJECT_FILE", str(bdir / "project.json"))
        yield bdir


def test_rename_moves_file_with_dated_suffix(beacon_dir):
    pf = beacon_dir / "project.json"
    pf.write_text('{"name": "test"}', encoding="utf-8")
    dest = commands._rename_local_project_json_for_cloud_cutover(str(pf))
    assert dest is not None
    assert not pf.exists()
    assert Path(dest).exists()
    assert "before-cloud-" in Path(dest).name


def test_rename_is_noop_when_source_missing(beacon_dir):
    pf = beacon_dir / "project.json"
    assert not pf.exists()
    dest = commands._rename_local_project_json_for_cloud_cutover(str(pf))
    assert dest is None
    assert not pf.exists()


def test_rename_does_not_overwrite_existing_backup(beacon_dir):
    import datetime as _dt
    pf = beacon_dir / "project.json"
    pf.write_text('{"name": "first"}', encoding="utf-8")
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d")
    pre_existing = beacon_dir / f"project.json.before-cloud-{stamp}"
    pre_existing.write_text('{"name": "earlier_backup"}', encoding="utf-8")

    dest = commands._rename_local_project_json_for_cloud_cutover(str(pf))
    assert dest is not None
    assert pre_existing.exists()
    assert "earlier_backup" in pre_existing.read_text(encoding="utf-8")
    assert Path(dest) != pre_existing
    assert Path(dest).exists()
    assert "first" in Path(dest).read_text(encoding="utf-8")


def test_beacon_find_root_accepts_cloud_json_marker(tmp_path, monkeypatch):
    proj = tmp_path / "myproj"
    proj.mkdir()
    (proj / ".beacon").mkdir()
    (proj / ".beacon" / "cloud.json").write_text(
        '{"project_id": "p1"}', encoding="utf-8"
    )
    subdir = proj / "subdir" / "deeper"
    subdir.mkdir(parents=True)
    repo_root = Path(__file__).resolve().parent.parent
    find_root = repo_root / "bin" / "beacon-find-root"
    if not find_root.exists():
        pytest.skip("bin/beacon-find-root not available in this checkout")
    result = subprocess.run(
        [str(find_root)], cwd=subdir, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert Path(result.stdout.strip()).resolve() == proj.resolve()


def test_beacon_find_root_still_accepts_project_json_marker(tmp_path):
    proj = tmp_path / "localproj"
    proj.mkdir()
    (proj / ".beacon").mkdir()
    (proj / ".beacon" / "project.json").write_text("{}", encoding="utf-8")
    repo_root = Path(__file__).resolve().parent.parent
    find_root = repo_root / "bin" / "beacon-find-root"
    if not find_root.exists():
        pytest.skip("bin/beacon-find-root not available in this checkout")
    result = subprocess.run(
        [str(find_root)], cwd=proj, capture_output=True, text=True
    )
    assert result.returncode == 0
    assert Path(result.stdout.strip()).resolve() == proj.resolve()


def test_beacon_find_root_exits_nonzero_outside_project(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    repo_root = Path(__file__).resolve().parent.parent
    find_root = repo_root / "bin" / "beacon-find-root"
    if not find_root.exists():
        pytest.skip("bin/beacon-find-root not available in this checkout")
    result = subprocess.run(
        [str(find_root)], cwd=outside, capture_output=True, text=True
    )
    if result.returncode == 0:
        assert Path(result.stdout.strip()) != outside.resolve()
    else:
        assert result.returncode == 1
        assert result.stdout.strip() == ""
