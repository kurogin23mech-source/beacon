from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import app as app_module


class _StubSnap:
    def __init__(self, payload: dict):
        self._payload = payload

    def to_dict(self) -> dict:
        return dict(self._payload)


class _StubCollection:
    def __init__(self, snaps: list[_StubSnap]):
        self._snaps = snaps

    def stream(self):
        return iter(self._snaps)


class _StubDoc:
    def __init__(self, milestones_snaps: list[_StubSnap]):
        self._ms = _StubCollection(milestones_snaps)

    def collection(self, name: str):
        assert name == "milestones", f"unexpected subcollection: {name}"
        return self._ms


class _StubProjects:
    def __init__(self, doc_stub: _StubDoc):
        self._doc = doc_stub

    def document(self, _project_id: str):
        return self._doc


class _StubDB:
    def __init__(self, doc_stub: _StubDoc):
        self._projects = _StubProjects(doc_stub)

    def collection(self, name: str):
        assert name == app_module.db.COLLECTION
        return self._projects


@pytest.fixture
def patched_db(monkeypatch):
    state: dict = {"snaps": []}

    def _install(snaps: list[dict]) -> None:
        state["snaps"] = [_StubSnap(s) for s in snaps]

    def _get_db_stub():
        return _StubDB(_StubDoc(state["snaps"]))

    monkeypatch.setattr(app_module.db, "get_db", _get_db_stub)
    yield _install


def test_hydrate_v2_milestones_reads_subcollection(patched_db):
    patched_db([
        {"id": "ms-1", "title": "first", "entries": []},
        {"id": "ms-2", "title": "second", "entries": []},
    ])
    meta_only = {
        "name": "proj",
        "schema_version": 2,
        "summary": "updated summary",
    }
    out = app_module._hydrate_v2_milestones("proj-abc", meta_only)

    assert [m["id"] for m in out["milestones"]] == ["ms-1", "ms-2"]
    assert out["summary"] == "updated summary"
    assert out["schema_version"] == 2


def test_hydrate_v1_passthrough_unchanged(patched_db):
    patched_db([
        {"id": "should-not-appear", "title": "x", "entries": []},
    ])
    v1_data = {
        "name": "legacy",
        "milestones": [{"id": "ms-existing", "title": "kept", "entries": []}],
    }
    out = app_module._hydrate_v2_milestones("proj-legacy", v1_data)

    assert out is v1_data
    assert [m["id"] for m in out["milestones"]] == ["ms-existing"]


def test_hydrate_failure_falls_back_to_original_data(monkeypatch):
    def _exploding_get_db():
        raise RuntimeError("firestore is down")

    monkeypatch.setattr(app_module.db, "get_db", _exploding_get_db)
    v2_data = {
        "name": "proj",
        "schema_version": 2,
        "summary": "still need to broadcast this",
    }
    out = app_module._hydrate_v2_milestones("proj-x", v2_data)

    assert out is v2_data
    assert "milestones" not in out
