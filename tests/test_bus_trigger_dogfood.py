from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import commands


class _StubApiClient:
    def __init__(self):
        self.posts: list[dict] = []

    def post_bus_event(self, project_id, channel, *, sender_session_id="",
                       payload=None, delivery="propose-to-ai"):
        self.posts.append({
            "project_id": project_id,
            "channel": channel,
            "sender_session_id": sender_session_id,
            "payload": payload or {},
            "delivery": delivery,
        })
        return {"event_id": f"e-{len(self.posts)}"}


@pytest.fixture
def project_dir(tmp_path, monkeypatch):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir(parents=True)
    (beacon_dir / "project.json").write_text(
        json.dumps({"name": "test", "milestones": []}))
    (beacon_dir / "cloud.json").write_text(
        json.dumps({"api_url": "https://api.test", "project_id": "proj-1"}))
    monkeypatch.setenv("BEACON_PROJECT_FILE",
                       str(beacon_dir / "project.json"))
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def stub_client(monkeypatch):
    stub = _StubApiClient()

    fake_auth = type(sys)("auth")
    fake_auth.load_credentials = lambda: {"id_token": "fake"}
    monkeypatch.setitem(sys.modules, "auth", fake_auth)

    monkeypatch.setattr(commands, "_extract_token", lambda creds: "fake-token")

    fake_api = type(sys)("api_client")
    fake_api.ApiClient = lambda url, token: stub
    monkeypatch.setitem(sys.modules, "api_client", fake_api)

    return stub


def test_fire_writes_local_trigger_file(project_dir, monkeypatch, stub_client):
    monkeypatch.setenv("BEACON_TRIGGER_NAME", "release-due")
    monkeypatch.setenv("BEACON_TRIGGER_MESSAGE", "v0.17.0 candidate")
    commands.cmd_trigger_fire()
    path = project_dir / ".beacon" / "triggers" / "release-due.json"
    assert path.exists()
    data = json.loads(path.read_text())
    assert data["name"] == "release-due"
    assert data["message"] == "v0.17.0 candidate"


def test_fire_posts_to_bus_with_conventional_schema(project_dir, monkeypatch,
                                                     stub_client):
    monkeypatch.setenv("BEACON_TRIGGER_NAME", "release-due")
    monkeypatch.setenv("BEACON_TRIGGER_MESSAGE", "v0.17.0 candidate")
    commands.cmd_trigger_fire()
    assert len(stub_client.posts) == 1
    post = stub_client.posts[0]
    assert post["project_id"] == "proj-1"
    assert post["channel"] == "trigger"
    assert post["sender_session_id"] == ""
    assert post["delivery"] == "propose-to-ai"
    payload = post["payload"]
    assert payload["trigger_name"] == "release-due"
    assert payload["message"] == "v0.17.0 candidate"
    assert payload["created_at"]


def test_re_firing_same_trigger_does_not_re_post(project_dir, monkeypatch,
                                                  stub_client):
    monkeypatch.setenv("BEACON_TRIGGER_NAME", "release-due")
    monkeypatch.setenv("BEACON_TRIGGER_MESSAGE", "v0.17.0")
    commands.cmd_trigger_fire()
    commands.cmd_trigger_fire()
    commands.cmd_trigger_fire()
    assert len(stub_client.posts) == 1


def test_fire_succeeds_in_local_mode_without_cloud_json(tmp_path, monkeypatch):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir(parents=True)
    (beacon_dir / "project.json").write_text(
        json.dumps({"name": "local", "milestones": []}))
    monkeypatch.setenv("BEACON_PROJECT_FILE",
                       str(beacon_dir / "project.json"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BEACON_TRIGGER_NAME", "retro-day")
    monkeypatch.setenv("BEACON_TRIGGER_MESSAGE", "weekly")
    commands.cmd_trigger_fire()
    assert (beacon_dir / "triggers" / "retro-day.json").exists()


def test_fire_succeeds_when_credentials_are_missing(project_dir, monkeypatch):
    fake_auth = type(sys)("auth")
    fake_auth.load_credentials = lambda: None
    monkeypatch.setitem(sys.modules, "auth", fake_auth)
    monkeypatch.setenv("BEACON_TRIGGER_NAME", "release-due")
    commands.cmd_trigger_fire()
    assert (project_dir / ".beacon" / "triggers" / "release-due.json").exists()


def test_fire_succeeds_when_cloud_api_raises(project_dir, monkeypatch):
    fake_auth = type(sys)("auth")
    fake_auth.load_credentials = lambda: {"id_token": "fake"}
    monkeypatch.setitem(sys.modules, "auth", fake_auth)
    monkeypatch.setattr(commands, "_extract_token", lambda c: "tok")

    class _BoomClient:
        def __init__(self, *_a, **_kw):
            pass

        def post_bus_event(self, *_a, **_kw):
            raise RuntimeError("simulated 503")

    fake_api = type(sys)("api_client")
    fake_api.ApiClient = _BoomClient
    monkeypatch.setitem(sys.modules, "api_client", fake_api)

    monkeypatch.setenv("BEACON_TRIGGER_NAME", "release-due")
    commands.cmd_trigger_fire()
    assert (project_dir / ".beacon" / "triggers" / "release-due.json").exists()


def test_payload_carries_enough_for_inbox_hook_to_render(project_dir,
                                                          monkeypatch,
                                                          stub_client):
    monkeypatch.setenv("BEACON_TRIGGER_NAME", "operation-due")
    monkeypatch.setenv("BEACON_TRIGGER_MESSAGE", "service health: review run")
    commands.cmd_trigger_fire()
    payload = stub_client.posts[0]["payload"]
    assert "operation-due" in payload["trigger_name"]
    assert "service health" in payload["message"]
