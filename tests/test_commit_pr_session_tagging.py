from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands
import core
import session


@pytest.fixture
def project_dir(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        beacon_dir = Path(tmp) / ".beacon"
        beacon_dir.mkdir()
        (beacon_dir / "agent.json").write_text(
            json.dumps({"name": "test-agent"}), encoding="utf-8"
        )
        monkeypatch.chdir(tmp)
        monkeypatch.delenv("BEACON_SESSION_FRESH_SECONDS", raising=False)
        monkeypatch.delenv("BEACON_SESSION_CLOUD_DEBOUNCE_SECONDS", raising=False)
        monkeypatch.delenv("BEACON_CLOUD", raising=False)
        try:
            yield Path(tmp)
        finally:
            os.chdir(tempfile.gettempdir())


@pytest.fixture
def project_data():
    return {
        "name": "test",
        "milestones": [
            {
                "id": "ms-57",
                "title": "Session aggregation",
                "status": "in_progress",
                "entries": [],
                "progress": 0,
            }
        ],
    }


def test_log_commit_writes_session_id_when_given(project_data):
    core.log_commit(
        project_data,
        ms_id="ms-57",
        commit_hash="abc1234",
        message="feat: test",
        date="2026-06-06",
        session_id="my-session-1780000000000-aabbccdd",
    )
    entries = project_data["milestones"][0]["entries"]
    commit = next(e for e in entries if e["type"] == "commit")
    assert commit["meta"]["session_id"] == "my-session-1780000000000-aabbccdd"


def test_log_commit_omits_session_id_when_empty(project_data):
    core.log_commit(
        project_data,
        ms_id="ms-57",
        commit_hash="abc1234",
        message="feat: test",
        date="2026-06-06",
        session_id="",
    )
    entries = project_data["milestones"][0]["entries"]
    commit = next(e for e in entries if e["type"] == "commit")
    assert "session_id" not in commit["meta"]


def test_log_commit_session_id_default_is_omitted(project_data):
    core.log_commit(
        project_data,
        ms_id="ms-57",
        commit_hash="abc1234",
        message="feat: test",
        date="2026-06-06",
    )
    entries = project_data["milestones"][0]["entries"]
    commit = next(e for e in entries if e["type"] == "commit")
    assert "session_id" not in commit["meta"]


def test_log_commit_session_id_coexists_with_actor(project_data):
    core.log_commit(
        project_data,
        ms_id="ms-57",
        commit_hash="abc1234",
        message="feat: test",
        date="2026-06-06",
        actor={"machine": "mac1", "agent": "claude-mac"},
        session_id="sess-1",
    )
    commit = project_data["milestones"][0]["entries"][0]
    assert commit["meta"]["actor"] == {"machine": "mac1", "agent": "claude-mac"}
    assert commit["meta"]["session_id"] == "sess-1"


def test_pr_add_writes_session_id_when_given(project_data):
    eid = core.pr_add(
        project_data,
        ms_id="ms-57",
        url="https://github.com/x/y/pull/42",
        intent="test",
        date="2026-06-06",
        title="Test PR",
        session_id="my-session-1780000000000-aabbccdd",
    )
    pr_entry = next(e for e in project_data["milestones"][0]["entries"] if e["id"] == eid)
    assert pr_entry["meta"]["session_id"] == "my-session-1780000000000-aabbccdd"


def test_pr_add_omits_session_id_when_empty(project_data):
    eid = core.pr_add(
        project_data,
        ms_id="ms-57",
        url="https://github.com/x/y/pull/42",
        intent="test",
        date="2026-06-06",
        title="Test PR",
        session_id="",
    )
    pr_entry = next(e for e in project_data["milestones"][0]["entries"] if e["id"] == eid)
    assert "session_id" not in pr_entry["meta"]


def test_pr_add_session_id_default_is_omitted(project_data):
    eid = core.pr_add(
        project_data,
        ms_id="ms-57",
        url="https://github.com/x/y/pull/42",
        intent="test",
        date="2026-06-06",
        title="Test PR",
    )
    pr_entry = next(e for e in project_data["milestones"][0]["entries"] if e["id"] == eid)
    assert "session_id" not in pr_entry["meta"]


def test_pr_add_preserves_existing_meta_fields(project_data):
    eid = core.pr_add(
        project_data,
        ms_id="ms-57",
        url="https://github.com/x/y/pull/42",
        author="alice",
        intent="ship X",
        date="2026-06-06",
        title="Test PR",
        session_id="sess-1",
    )
    pr_entry = next(e for e in project_data["milestones"][0]["entries"] if e["id"] == eid)
    meta = pr_entry["meta"]
    assert meta["session_id"] == "sess-1"
    assert meta["url"] == "https://github.com/x/y/pull/42"
    assert meta["author"] == "alice"
    assert meta["pr_number"] == 42
    assert meta["intent"] == "ship X"
    assert meta["review_status"] == "pending"


def test_resolve_session_id_returns_minted_id(project_dir):
    sid = commands._resolve_session_id()
    assert sid
    assert sid == session.get_session_id()


def test_resolve_session_id_is_stable_within_window(project_dir):
    a = commands._resolve_session_id()
    b = commands._resolve_session_id()
    assert a == b


def test_resolve_session_id_swallows_errors(project_dir, monkeypatch):
    def _boom():
        raise RuntimeError("simulated session breakage")
    monkeypatch.setattr(session, "get_session_id", _boom)
    assert commands._resolve_session_id() == ""
