from __future__ import annotations

import builtins
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
BEACON_BIN = REPO / "bin" / "beacon"

import commands_shared


@pytest.fixture
def profile_unimportable(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "profile":
            raise ImportError("simulated partial install")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)


def test_fallback_does_not_recurse(profile_unimportable, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BEACON_API_URL", raising=False)
    assert commands_shared._resolve_active_api_url() == "https://beacon-ai.dev"


def test_fallback_env_wins_over_cloud_json(profile_unimportable, monkeypatch, tmp_path):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir()
    (beacon_dir / "cloud.json").write_text(
        json.dumps({"api_url": "https://cloud.example", "project_id": "x"})
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BEACON_API_URL", "https://env.example")
    assert commands_shared._resolve_active_api_url() == "https://env.example"


def test_fallback_cloud_json_used_when_env_unset(profile_unimportable, monkeypatch, tmp_path):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir()
    (beacon_dir / "cloud.json").write_text(
        json.dumps({"api_url": "https://cloud.example", "project_id": "x"})
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BEACON_API_URL", raising=False)
    assert commands_shared._resolve_active_api_url() == "https://cloud.example"


def _run(cwd, *args, check=False):
    env = dict(os.environ)
    env["BEACON_SESSION_KIND"] = "machine"
    return subprocess.run(
        [str(BEACON_BIN), *args], cwd=str(cwd), env=env,
        text=True, capture_output=True, check=check,
    )


def _docs_on_disk(cwd):
    docs_dir = Path(cwd) / ".beacon" / "documents"
    if not docs_dir.exists():
        return []
    return sorted(p.stem for p in docs_dir.glob("*.md"))


@pytest.fixture
def dev_project_two_active(tmp_path):
    subprocess.run(
        [str(BEACON_BIN), "init"], input="e5730\nverify e5730\n5\n1\n",
        cwd=str(tmp_path), text=True, check=True, capture_output=True,
        env={**os.environ, "BEACON_SESSION_KIND": "machine"},
    )
    _run(tmp_path, "milestone", "add", "MS one", "--priority", "medium", check=True)
    _run(tmp_path, "milestone", "add", "MS two", "--priority", "medium", check=True)
    _run(tmp_path, "milestone", "start", "ms-1", check=True)
    _run(tmp_path, "milestone", "start", "ms-2", check=True)
    return tmp_path


def test_doc_add_ambiguous_target_fails_before_write(dev_project_two_active):
    before = _docs_on_disk(dev_project_two_active)
    r = _run(dev_project_two_active, "doc", "add", "Orphan risk",
             "--scope", "spec", "--content", "body text")
    assert r.returncode != 0
    assert "Multiple active milestones" in (r.stdout + r.stderr)
    assert _docs_on_disk(dev_project_two_active) == before


def test_doc_add_explicit_missing_milestone_fails_before_write(dev_project_two_active):
    before = _docs_on_disk(dev_project_two_active)
    r = _run(dev_project_two_active, "doc", "add", "Bad target",
             "--scope", "spec", "--ms", "ms-999", "--content", "body")
    assert r.returncode != 0
    assert "not found: ms-999" in (r.stdout + r.stderr)
    assert _docs_on_disk(dev_project_two_active) == before


def test_doc_add_explicit_valid_milestone_still_writes(dev_project_two_active):
    r = _run(dev_project_two_active, "doc", "add", "Good target",
             "--scope", "spec", "--ms", "ms-1", "--content", "ok")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "good-target" in _docs_on_disk(dev_project_two_active)
