import sys
import os
import copy

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

from store_api import StoreApi, ConflictError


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


def _make_store(doc):
    s = StoreApi("http://test", "pid", "")
    s._client = FakeClient(doc)
    StoreApi._load_baseline.pop("pid", None)
    return s


def test_save_after_clean_load_succeeds():
    s = _make_store({"name": "p", "summary": "v0", "milestones": []})
    data = s.load_project()
    data["summary"] = "mine"
    s.save_project(data)
    assert len(s._client.put_calls) == 1
    assert s._client.put_calls[-1]["summary"] == "mine"


def test_save_detects_concurrent_change():
    s = _make_store({"name": "p", "summary": "v0", "milestones": []})
    data = s.load_project()
    s._client._doc = {"name": "p", "summary": "v1-by-other", "milestones": []}
    data["summary"] = "v0-mine"
    with pytest.raises(ConflictError):
        s.save_project(data)
    assert s._client.put_calls == []


def test_save_without_prior_load_writes():
    s = _make_store({"name": "p", "milestones": []})
    StoreApi._load_baseline.pop("pid", None)
    s.save_project({"name": "p", "summary": "x", "milestones": []})
    assert len(s._client.put_calls) == 1


def test_baseline_refreshes_after_save():
    s = _make_store({"name": "p", "summary": "v0", "milestones": []})
    data = s.load_project()
    data["summary"] = "first"
    s.save_project(data)
    data["summary"] = "second"
    s.save_project(data)
    assert len(s._client.put_calls) == 2
    assert s._client.put_calls[-1]["summary"] == "second"


def test_load_project_local_mirror_preserves_allowlist(tmp_path):
    import json as _json
    cache_path = tmp_path / "project.json"
    allowlist = [
        "trek-progress-check", "trek-trigger",
        "trek-task-review", "trek-leader-digest",
    ]
    cloud_doc = {
        "name": "p", "summary": "", "milestones": [],
        "bus_auto_execute_channels": allowlist,
    }
    s = _make_store(cloud_doc)
    s._mirror_path = str(cache_path)

    s.load_project()

    assert cache_path.exists(), (
        "_write_mirror must produce a local file after load_project")
    local = _json.loads(cache_path.read_text())
    assert local.get("bus_auto_execute_channels") == allowlist, (
        f"local mirror lost the allowlist round-tripping through StoreApi: "
        f"local={local.get('bus_auto_execute_channels')!r}. "
        f"This is the e-2710 failure surface — if this regresses, every "
        f"non-trek CLI invocation will silently erase the trek auto-arm "
        f"and the inbox hook will downgrade every trek event.")


def test_save_project_local_mirror_preserves_allowlist(tmp_path):
    import json as _json
    cache_path = tmp_path / "project.json"
    allowlist = ["trek-progress-check"]
    cloud_doc = {"name": "p", "summary": "", "milestones": []}
    s = _make_store(cloud_doc)
    s._mirror_path = str(cache_path)

    data = s.load_project()
    data["bus_auto_execute_channels"] = allowlist
    s.save_project(data)

    assert cache_path.exists()
    local = _json.loads(cache_path.read_text())
    assert local.get("bus_auto_execute_channels") == allowlist
