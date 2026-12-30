from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

from store_local import LocalStore
from store_api import ConflictError


def _write(path, doc):
    path.write_text(json.dumps(doc), encoding="utf-8")


def _fresh_store(path):
    LocalStore._save_baseline.pop(os.path.abspath(str(path)), None)
    return LocalStore(str(path))


def test_save_produces_valid_complete_file(tmp_path):
    p = tmp_path / "project.json"
    _write(p, {"name": "p", "summary": "v0", "milestones": []})
    s = _fresh_store(p)
    data = s.load_project()
    data["summary"] = "mine"
    s.save_project(data)
    on_disk = json.loads(p.read_text())
    assert on_disk["summary"] == "mine"


def test_save_leaves_no_temp_files_behind(tmp_path):
    p = tmp_path / "project.json"
    _write(p, {"name": "p", "summary": "", "milestones": []})
    s = _fresh_store(p)
    data = s.load_project()
    data["summary"] = "x"
    s.save_project(data)
    leftovers = [f for f in os.listdir(tmp_path) if f.endswith(".tmp")]
    assert leftovers == [], f"orphan temp files left behind: {leftovers}"


def test_original_survives_when_replace_fails(tmp_path, monkeypatch):
    p = tmp_path / "project.json"
    _write(p, {"name": "p", "summary": "original", "milestones": []})
    s = _fresh_store(p)
    data = s.load_project()
    data["summary"] = "would-be-new"

    import local_writer

    def boom(*a, **k):
        raise RuntimeError("crash during rename")

    monkeypatch.setattr(local_writer.os, "replace", boom)
    with pytest.raises(RuntimeError):
        s.save_project(data)

    assert json.loads(p.read_text())["summary"] == "original"
    leftovers = [f for f in os.listdir(tmp_path) if f.endswith(".tmp")]
    assert leftovers == []


def test_save_after_clean_load_succeeds(tmp_path):
    p = tmp_path / "project.json"
    _write(p, {"name": "p", "summary": "v0", "milestones": []})
    s = _fresh_store(p)
    data = s.load_project()
    data["summary"] = "mine"
    s.save_project(data)
    assert json.loads(p.read_text())["summary"] == "mine"


def test_save_detects_concurrent_overwrite(tmp_path):
    p = tmp_path / "project.json"
    _write(p, {"name": "p", "summary": "v0", "milestones": []})
    loader = _fresh_store(p)
    data = loader.load_project()

    _write(p, {"name": "p", "summary": "v1-by-other", "milestones": []})

    data["summary"] = "v0-mine"
    with pytest.raises(ConflictError):
        loader.save_project(data)

    assert json.loads(p.read_text())["summary"] == "v1-by-other"


def test_save_without_prior_load_writes(tmp_path):
    p = tmp_path / "project.json"
    _write(p, {"name": "p", "summary": "seed", "milestones": []})
    s = _fresh_store(p)
    s.save_project({"name": "p", "summary": "blind", "milestones": []})
    assert json.loads(p.read_text())["summary"] == "blind"


def test_baseline_refreshes_after_save(tmp_path):
    p = tmp_path / "project.json"
    _write(p, {"name": "p", "summary": "v0", "milestones": []})
    s = _fresh_store(p)
    data = s.load_project()
    data["summary"] = "first"
    s.save_project(data)
    data["summary"] = "second"
    s.save_project(data)
    assert json.loads(p.read_text())["summary"] == "second"


def test_baseline_keyed_by_absolute_path_across_instances(tmp_path):
    p = tmp_path / "project.json"
    _write(p, {"name": "p", "summary": "v0", "milestones": []})

    LocalStore._save_baseline.pop(os.path.abspath(str(p)), None)
    loader = LocalStore(os.path.abspath(str(p)))
    data = loader.load_project()

    _write(p, {"name": "p", "summary": "v1", "milestones": []})

    cwd = os.getcwd()
    try:
        os.chdir(tmp_path)
        saver = LocalStore("project.json")
        data["summary"] = "mine"
        with pytest.raises(ConflictError):
            saver.save_project(data)
    finally:
        os.chdir(cwd)


def test_save_hash_matches_file_hash(tmp_path):
    import local_writer
    p = tmp_path / "project.json"
    _write(p, {"name": "p", "summary": "", "milestones": []})
    s = _fresh_store(p)
    data = s.load_project()
    data["summary"] = "written-by-state_bytes"
    s.save_project(data)
    assert local_writer.hash_bytes(local_writer.state_bytes(data)) == s._file_hash()


def test_truncated_file_is_detected_as_conflict(tmp_path):
    p = tmp_path / "project.json"
    _write(p, {"name": "p", "summary": "v0", "milestones": []})
    s = _fresh_store(p)
    data = s.load_project()
    p.write_text("", encoding="utf-8")
    data["summary"] = "mine"
    with pytest.raises(ConflictError):
        s.save_project(data)


def test_both_write_paths_share_one_lock_no_lost_update(tmp_path, monkeypatch):
    import operations

    p = tmp_path / "project.json"
    _write(p, {"name": "p", "summary": "seed", "milestones": []})
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(p))
    monkeypatch.setenv("BEACON_OPERATIONS_BACKEND", "local")

    LocalStore._save_baseline.pop(os.path.abspath(str(p)), None)
    s = LocalStore(str(p))
    data = s.load_project()
    data["milestones"].append({"id": "ms-1", "title": "A", "status": "todo",
                               "entries": []})
    s.save_project(data)

    def add_b(d):
        d.setdefault("milestones", []).append(
            {"id": "ms-2", "title": "B", "status": "todo", "entries": []})
        return d, "ok"

    operations.apply_operation("p-test", add_b, project_file=str(p))

    on_disk = json.loads(p.read_text())
    ids = {m["id"] for m in on_disk["milestones"]}
    assert ids == {"ms-1", "ms-2"}, (
        f"cross-path lost update: expected both ms-1 and ms-2, got {ids}")
    assert [f for f in os.listdir(tmp_path) if f.endswith(".tmp")] == []
