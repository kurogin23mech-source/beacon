from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import commands


def test_pre_flight_pass_when_local_is_subset_of_cloud():
    local = {
        "name": "p",
        "milestones": [
            {"id": "ms-1", "entries": [{"id": "e-1"}, {"id": "e-2"}]},
        ],
        "operations": [
            {"id": "op-1", "entries": [{"id": "e-3"}]},
        ],
    }
    cloud = {
        "name": "p",
        "milestones": [
            {"id": "ms-1", "entries": [{"id": "e-1"}, {"id": "e-2"},
                                       {"id": "e-99"}]},
            {"id": "ms-2", "entries": []},
        ],
        "operations": [
            {"id": "op-1", "entries": [{"id": "e-3"}, {"id": "e-100"}]},
        ],
    }
    issues = commands._local_vs_cloud_pre_flight(local, cloud)
    assert issues == []


def test_pre_flight_catches_milestone_missing_from_cloud():
    local = {
        "milestones": [{"id": "ms-1", "entries": []},
                       {"id": "ms-2", "entries": []}],
    }
    cloud = {"milestones": [{"id": "ms-1", "entries": []}]}
    issues = commands._local_vs_cloud_pre_flight(local, cloud)
    assert len(issues) == 1
    assert "ms-2" in issues[0]
    assert "missing in cloud" in issues[0]


def test_pre_flight_catches_entry_missing_from_shared_milestone():
    local = {
        "milestones": [
            {"id": "ms-1", "entries": [{"id": "e-1"}, {"id": "e-2"}]},
        ],
    }
    cloud = {
        "milestones": [
            {"id": "ms-1", "entries": [{"id": "e-1"}]},
        ],
    }
    issues = commands._local_vs_cloud_pre_flight(local, cloud)
    assert any("ms-1" in i and "e-2" in i for i in issues)


def test_pre_flight_catches_operation_mismatch():
    local = {"operations": [{"id": "op-x", "entries": []}]}
    cloud = {"operations": []}
    issues = commands._local_vs_cloud_pre_flight(local, cloud)
    assert any("op-x" in i for i in issues)


def test_pre_flight_catches_name_mismatch():
    local = {"name": "alpha", "milestones": []}
    cloud = {"name": "beta", "milestones": []}
    issues = commands._local_vs_cloud_pre_flight(local, cloud)
    assert any("project name" in i for i in issues)


def test_pre_flight_tolerates_missing_fields():
    assert commands._local_vs_cloud_pre_flight({}, {}) == []
    assert commands._local_vs_cloud_pre_flight(
        {"milestones": None}, {"milestones": None}
    ) == []


def test_pre_flight_pass_when_entries_were_moved_across_milestones():
    local = {
        "milestones": [
            {"id": "ms-A", "entries": [{"id": "e-100"}, {"id": "e-101"}]},
            {"id": "ms-B", "entries": [{"id": "e-200"}]},
        ],
    }
    cloud = {
        "milestones": [
            {"id": "ms-A", "entries": [{"id": "e-101"}]},
            {"id": "ms-B", "entries": [{"id": "e-100"}, {"id": "e-200"}]},
        ],
    }
    issues = commands._local_vs_cloud_pre_flight(local, cloud)
    assert issues == [], f"expected pass for MS-moved entries, got: {issues}"


def test_pre_flight_pass_when_operation_entry_moved_across_operations():
    local = {
        "operations": [
            {"id": "op-1", "entries": [{"id": "e-300"}]},
            {"id": "op-2", "entries": []},
        ],
    }
    cloud = {
        "operations": [
            {"id": "op-1", "entries": []},
            {"id": "op-2", "entries": [{"id": "e-300"}]},
        ],
    }
    issues = commands._local_vs_cloud_pre_flight(local, cloud)
    assert issues == [], f"expected pass for op-moved entry, got: {issues}"


@pytest.fixture
def cloud_mode_project(tmp_path, monkeypatch):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir(parents=True)
    project = {
        "name": "test-project",
        "milestones": [{"id": "ms-1", "entries": [{"id": "e-1"}]}],
        "operations": [],
    }
    (beacon_dir / "project.json").write_text(
        json.dumps(project, ensure_ascii=False, indent=2))
    (beacon_dir / "cloud.json").write_text(
        json.dumps({"project_id": "test-pid-123"}))
    monkeypatch.setenv("BEACON_PROJECT_FILE",
                       str(beacon_dir / "project.json"))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_migrate_refuses_without_confirm(cloud_mode_project, monkeypatch,
                                          capsys):
    monkeypatch.delenv("BEACON_CONFIRM", raising=False)
    monkeypatch.delenv("BEACON_FORCE", raising=False)
    with pytest.raises(SystemExit):
        commands.cmd_cloud_migrate_from_local()
    out = capsys.readouterr().out
    assert "two-factor confirmation" in out
    assert (cloud_mode_project / ".beacon" / "project.json").exists()


def test_migrate_refuses_when_confirm_does_not_match(cloud_mode_project,
                                                     monkeypatch, capsys):
    monkeypatch.setenv("BEACON_CONFIRM", "wrong-pid")
    with pytest.raises(SystemExit):
        commands.cmd_cloud_migrate_from_local()
    out = capsys.readouterr().out
    assert "two-factor confirmation" in out
    assert (cloud_mode_project / ".beacon" / "project.json").exists()


def test_migrate_refuses_when_not_in_cloud_mode(tmp_path, monkeypatch,
                                                capsys):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir(parents=True)
    (beacon_dir / "project.json").write_text("{}")
    monkeypatch.setenv("BEACON_PROJECT_FILE",
                       str(beacon_dir / "project.json"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BEACON_CONFIRM", "anything")
    with pytest.raises(SystemExit):
        commands.cmd_cloud_migrate_from_local()
    out = capsys.readouterr().out
    assert "Not in cloud mode" in out


def test_migrate_noop_when_local_already_retired(tmp_path, monkeypatch,
                                                 capsys):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir(parents=True)
    (beacon_dir / "cloud.json").write_text(
        json.dumps({"project_id": "p"}))
    monkeypatch.setenv("BEACON_PROJECT_FILE",
                       str(beacon_dir / "project.json"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BEACON_CONFIRM", "p")
    commands.cmd_cloud_migrate_from_local()
    out = capsys.readouterr().out
    assert "nothing to migrate" in out


def test_migrate_happy_path_renames_local_to_dated_suffix(cloud_mode_project,
                                                          monkeypatch,
                                                          capsys):
    monkeypatch.setenv("BEACON_CONFIRM", "test-pid-123")
    monkeypatch.delenv("BEACON_FORCE", raising=False)

    _install_cloud_stubs(monkeypatch,
                         remote={"name": "test-project",
                                 "milestones": [
                                     {"id": "ms-1",
                                      "entries": [{"id": "e-1"}]},
                                 ],
                                 "operations": []})

    commands.cmd_cloud_migrate_from_local()
    out = capsys.readouterr().out
    assert "Retired:" in out
    orig = cloud_mode_project / ".beacon" / "project.json"
    assert not orig.exists()
    renamed = list((cloud_mode_project / ".beacon").glob(
        "project.json.before-cloud-*"))
    assert len(renamed) == 1


def test_migrate_aborts_when_pre_flight_finds_local_only_entries(
        cloud_mode_project, monkeypatch, capsys):
    monkeypatch.setenv("BEACON_CONFIRM", "test-pid-123")
    monkeypatch.delenv("BEACON_FORCE", raising=False)

    _install_cloud_stubs(monkeypatch,
                         remote={"name": "test-project",
                                 "milestones": [],
                                 "operations": []})

    with pytest.raises(SystemExit):
        commands.cmd_cloud_migrate_from_local()
    out = capsys.readouterr().out
    assert "Pre-flight failed" in out
    assert "ms-1" in out
    assert (cloud_mode_project / ".beacon" / "project.json").exists()


def test_migrate_force_after_review_overrides_pre_flight(cloud_mode_project,
                                                         monkeypatch,
                                                         capsys):
    monkeypatch.setenv("BEACON_CONFIRM", "test-pid-123")
    monkeypatch.setenv("BEACON_FORCE", "1")

    _install_cloud_stubs(monkeypatch,
                         remote={"name": "test-project",
                                 "milestones": [],
                                 "operations": []})

    commands.cmd_cloud_migrate_from_local()
    out = capsys.readouterr().out
    assert "Override accepted" in out
    assert "Retired:" in out
    renamed = list((cloud_mode_project / ".beacon").glob(
        "project.json.before-cloud-*"))
    assert len(renamed) == 1


def _install_cloud_stubs(monkeypatch, *, remote):
    class _StubClient:
        def __init__(self, *_args, **_kwargs):
            pass

        def get_project(self, project_id):
            return dict(remote)

    fake_api = type(sys)("api_client")
    fake_api.ApiClient = _StubClient
    monkeypatch.setitem(sys.modules, "api_client", fake_api)

    class _FakeAuth:
        def load_credentials(self):
            return {"token": "stub"}

    monkeypatch.setitem(sys.modules, "auth", _FakeAuth())
    monkeypatch.setattr(commands, "_resolve_active_api_url",
                        lambda: "https://test", raising=False)
    monkeypatch.setattr(commands, "_extract_token", lambda _c: "stub-token",
                        raising=False)
