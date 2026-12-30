import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

from store_api import StoreApi


class FakeClient:
    def __init__(self, doc):
        self._doc = copy.deepcopy(doc)
        self.put_calls = []

    def get_project(self, project_id):
        return copy.deepcopy(self._doc)

    def put_project(self, project_id, data):
        self.put_calls.append(copy.deepcopy(data))
        self._doc = copy.deepcopy(data)
        return {"status": "ok"}


def _reset_baseline():
    StoreApi._load_baseline.pop("pid", None)


def _make_store(doc, cache_path):
    s = StoreApi(
        "http://test", "pid", "",
        mirror_path=str(cache_path),
    )
    s._client = FakeClient(doc)
    _reset_baseline()
    return s


def test_load_writes_cloud_response_to_local_cache(tmp_path):
    cache = tmp_path / ".beacon" / "project.json"
    fresh_doc = {
        "name": "p", "summary": "ms-46-era",
        "milestones": [{"id": "ms-46", "title": "latest"}],
    }
    s = _make_store(fresh_doc, cache)

    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"name": "p", "summary": "ms-22-era",
                                 "milestones": []}), encoding="utf-8")
    assert "ms-22-era" in cache.read_text(encoding="utf-8")

    returned = s.load_project()

    assert returned["summary"] == "ms-46-era"
    assert cache.exists()
    written = json.loads(cache.read_text(encoding="utf-8"))
    assert written["summary"] == "ms-46-era"
    assert written["milestones"][0]["id"] == "ms-46"


def test_save_writes_cloud_response_to_local_cache(tmp_path):
    cache = tmp_path / ".beacon" / "project.json"
    s = _make_store(
        {"name": "p", "summary": "v0", "milestones": []},
        cache,
    )

    data = s.load_project()
    data["summary"] = "v1-after-save"
    s.save_project(data)

    written = json.loads(cache.read_text(encoding="utf-8"))
    assert written["summary"] == "v1-after-save"


def test_load_regenerates_missing_cache_directory(tmp_path):
    cache = tmp_path / "new-beacon-dir" / "project.json"
    assert not cache.exists()
    assert not cache.parent.exists()

    doc = {"name": "p", "summary": "regenerated",
           "milestones": [{"id": "ms-1"}]}
    s = _make_store(doc, cache)

    s.load_project()

    assert cache.exists(), "load_project should create the cache file"
    written = json.loads(cache.read_text(encoding="utf-8"))
    assert written == doc


def test_cache_write_is_atomic_via_temp_file(tmp_path):
    cache = tmp_path / ".beacon" / "project.json"
    s = _make_store(
        {"name": "p", "summary": "v0", "milestones": []},
        cache,
    )

    s.load_project()

    tmp_files = list(cache.parent.glob("*.tmp"))
    assert tmp_files == []
    json.loads(cache.read_text(encoding="utf-8"))


def test_no_cache_path_means_no_write(tmp_path, monkeypatch):
    s = StoreApi("http://test", "pid", "")
    s._client = FakeClient({"name": "p", "summary": "v", "milestones": []})
    _reset_baseline()
    monkeypatch.chdir(tmp_path)

    s.load_project()
    s.save_project({"name": "p", "summary": "v2", "milestones": []})

    assert list(tmp_path.iterdir()) == []


def test_cache_write_failure_does_not_break_load(tmp_path, monkeypatch, capsys):
    cache = tmp_path / ".beacon" / "project.json"
    fresh_doc = {"name": "p", "summary": "fresh", "milestones": []}
    s = _make_store(fresh_doc, cache)

    import local_writer

    def boom(path, out):
        raise OSError("read-only filesystem")

    monkeypatch.setattr(local_writer, "_atomic_replace_bytes", boom)

    result = s.load_project()
    assert result["summary"] == "fresh"
    assert "更新できませんでした" in capsys.readouterr().err


def test_save_writes_after_conflict_recovery(tmp_path):
    cache = tmp_path / ".beacon" / "project.json"
    s = _make_store(
        {"name": "p", "summary": "v0", "milestones": []},
        cache,
    )

    d1 = s.load_project()
    d1["summary"] = "v1"
    s.save_project(d1)
    d2 = s.load_project()
    d2["summary"] = "v2"
    s.save_project(d2)

    written = json.loads(cache.read_text(encoding="utf-8"))
    assert written["summary"] == "v2"


def test_get_store_passes_mirror_path(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    beacon_dir = proj / ".beacon"
    beacon_dir.mkdir(parents=True)
    (beacon_dir / "cloud.json").write_text(
        json.dumps({"project_id": "pid-from-cloud", "api_url": "https://x"})
    )
    monkeypatch.setenv(
        "BEACON_PROJECT_FILE",
        str(beacon_dir / "project.json"),
    )
    import store as store_mod

    store_obj = store_mod.get_store()

    assert isinstance(store_obj, StoreApi)
    assert store_obj._mirror_path == str(beacon_dir / "project.json")
