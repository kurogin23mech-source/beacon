from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture
def fake_beacon_project(tmp_path):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir()
    (beacon_dir / "project.json").write_text(
        '{"name": "phase4-test", "milestones": []}', encoding="utf-8"
    )
    return tmp_path


def _run_beacon(*args, cwd):
    repo_root = Path(__file__).resolve().parent.parent
    bin_beacon = repo_root / "bin" / "beacon"
    if not bin_beacon.exists():
        pytest.skip("bin/beacon not in this checkout")
    return subprocess.run(
        [str(bin_beacon), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        env={**os.environ, "BEACON_PROJECT_FILE": ".beacon/project.json"},
    )


def test_cloud_pull_is_unknown_subcommand(fake_beacon_project):
    result = _run_beacon("cloud", "pull", cwd=fake_beacon_project)
    assert result.returncode != 0, (
        f"expected non-zero exit; stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    combined = (result.stdout + result.stderr).lower()
    assert "unknown subcommand" in combined or "unknown" in combined, combined


def test_cloud_force_pull_is_unknown_subcommand(fake_beacon_project):
    result = _run_beacon("cloud", "force-pull", cwd=fake_beacon_project)
    assert result.returncode != 0
    combined = (result.stdout + result.stderr).lower()
    assert "unknown" in combined, combined


def test_cloud_push_is_unknown_subcommand(fake_beacon_project):
    result = _run_beacon("cloud", "push", cwd=fake_beacon_project)
    assert result.returncode != 0
    combined = (result.stdout + result.stderr).lower()
    assert "unknown" in combined, combined


def test_cloud_upload_initial_still_dispatches(fake_beacon_project):
    result = _run_beacon("cloud", "upload-initial", cwd=fake_beacon_project)
    combined = (result.stdout + result.stderr).lower()
    assert "unknown subcommand" not in combined


def test_help_no_longer_lists_push_pull_aliases():
    repo_root = Path(__file__).resolve().parent.parent
    bin_beacon = repo_root / "bin" / "beacon"
    if not bin_beacon.exists():
        pytest.skip("bin/beacon not in this checkout")
    text = bin_beacon.read_text(encoding="utf-8")
    for forbidden in (
        "beacon cloud push                  Legacy alias",
        "beacon cloud pull                  Legacy alias",
        "beacon cloud force-pull            Emergency overwrite local from cloud",
    ):
        assert forbidden not in text, (
            f"bin/beacon still advertises removed alias: {forbidden!r}"
        )


def test_help_json_no_longer_lists_push_pull_aliases():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
    import commands

    src = Path(__file__).resolve().parent.parent / "lib" / "commands.py"
    text = src.read_text(encoding="utf-8")
    for forbidden in (
        '{"command": "beacon cloud push"',
        '{"command": "beacon cloud pull"',
        '{"command": "beacon cloud force-pull"',
    ):
        assert forbidden not in text, (
            f"lib/commands.py help_json still lists removed alias: {forbidden!r}"
        )
