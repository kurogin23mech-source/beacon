from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import cmd_deploy
import git_read_port
import target_descriptor as td


@pytest.fixture
def project_dir(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        beacon_dir = Path(tmp) / ".beacon"
        beacon_dir.mkdir()
        (beacon_dir / "project.json").write_text(
            json.dumps({"name": "t", "milestones": []}), encoding="utf-8")
        monkeypatch.chdir(tmp)
        monkeypatch.setattr(git_read_port, "log_commits",
                            lambda *a, **k: [{"hash": "cafef00", "message": "m"}])
        monkeypatch.setattr(git_read_port, "rev_parse_short", lambda h: h[:7])
        monkeypatch.setenv("BEACON_ENVIRONMENT", "staging")
        monkeypatch.setenv("BEACON_DESCRIPTION", "d")
        for k in ("BEACON_MODE", "BEACON_SEMVER", "BEACON_VERSION", "BEACON_HASH",
                  "BEACON_DATE", "BEACON_INSERT_BEFORE", "BEACON_TYPE",
                  "BEACON_REVISION", "BEACON_BACKEND", "BEACON_JSON"):
            monkeypatch.delenv(k, raising=False)
        monkeypatch.setattr(cmd_deploy, "_fire_map_reconcile_trigger", lambda: None)
        monkeypatch.setattr(cmd_deploy, "_fire_graph_reseed_trigger", lambda: None)
        try:
            yield Path(tmp)
        finally:
            os.chdir(tempfile.gettempdir())


def _write(project_dir: Path, data: dict) -> None:
    (project_dir / ".beacon" / "project.json").write_text(
        json.dumps(data), encoding="utf-8")


def _last_deploy(project_dir: Path) -> dict:
    data = json.loads(
        (project_dir / ".beacon" / "project.json").read_text(encoding="utf-8"))
    return data["deployments"][-1]


def _ms_with_commit(ms_id: str, status: str) -> dict:
    return {"id": ms_id, "title": ms_id, "status": status,
            "entries": [{"id": "e-1", "type": "commit",
                         "meta": {"hash": "cafef00"}}]}


def test_dev_newly_completed_is_major(project_dir):
    _write(project_dir, {"name": "t",
                         "milestones": [_ms_with_commit("ms-1", "done")]})
    cmd_deploy.cmd_deploy_record()
    dep = _last_deploy(project_dir)
    assert dep["type"] == "major"
    assert dep["newly_completed_ms"] == ["ms-1"]
    assert dep["patch_ms"] == []
    assert dep["target_ids"] == ["ms-1"]


def test_dev_in_progress_is_minor_patch(project_dir):
    _write(project_dir, {"name": "t",
                         "milestones": [_ms_with_commit("ms-2", "in_progress")]})
    cmd_deploy.cmd_deploy_record()
    dep = _last_deploy(project_dir)
    assert dep["type"] == "minor"
    assert dep["newly_completed_ms"] == []
    assert dep["patch_ms"] == ["ms-2"]
    assert dep["target_ids"] == ["ms-2"]


def test_previously_deployed_not_newly_completed(project_dir):
    _write(project_dir, {"name": "t",
                         "milestones": [_ms_with_commit("ms-3", "done")],
                         "deployments": [{"id": "d-1", "type": "major",
                                          "git_hash": "0000000",
                                          "newly_completed_ms": ["ms-3"]}]})
    cmd_deploy.cmd_deploy_record()
    dep = _last_deploy(project_dir)
    assert dep["type"] == "minor"
    assert dep["newly_completed_ms"] == []
    assert dep["patch_ms"] == ["ms-3"]
    assert dep["target_ids"] == ["ms-3"]


def _deal_project() -> dict:
    deal = td.build_descriptor(
        kind="deal", label="商談", dtype="single-shot",
        id_prefix="deal-", collection="deals",
        deliverable={"kind": "pipeline", "projector": "rollup"})
    data = {"name": "t", "profession": "sales"}
    assert td.append_descriptor(data, deal) == []
    data["deals"] = [{"id": "deal-1", "status": "closed_won", "title": "big",
                      "entries": [{"id": "e-1", "type": "commit",
                                   "meta": {"hash": "cafef00"}}]}]
    return data


def test_generic_over_non_milestone_deliverable_class(project_dir):
    _write(project_dir, _deal_project())

    cmd_deploy.cmd_deploy_record()
    dep = _last_deploy(project_dir)
    assert dep["target_ids"] == ["deal-1"]
    assert dep["patch_ms"] == []
    assert dep["newly_completed_ms"] == []
    assert dep["milestones"] == []
    assert dep["unassigned_commits"] == []
    assert dep["type"] == "minor"


def test_previously_deployed_reads_generic_target_ids(project_dir):
    _write(project_dir, {"name": "t",
                         "milestones": [_ms_with_commit("ms-5", "done")],
                         "deployments": [{"id": "d-1", "type": "major",
                                          "git_hash": "0000000",
                                          "target_ids": ["ms-5"]}]})
    cmd_deploy.cmd_deploy_record()
    dep = _last_deploy(project_dir)
    assert dep["newly_completed_ms"] == []
    assert dep["patch_ms"] == ["ms-5"]
    assert dep["type"] == "minor"


def test_links_to_generic_via_target_ids(project_dir):
    _write(project_dir, {"name": "t",
                         "milestones": [_ms_with_commit("ms-6", "in_progress")],
                         "deployments": [{"id": "d-9", "type": "major",
                                          "git_hash": "0000000",
                                          "milestones": [], "target_ids": ["ms-6"]}]})
    cmd_deploy.cmd_deploy_record()
    dep = _last_deploy(project_dir)
    assert dep["type"] == "minor"
    assert dep["links_to"] == ["d-9"]


def _prepare_payload(project_dir, monkeypatch, capsys) -> dict:
    monkeypatch.setenv("BEACON_MODE", "prepare")
    cmd_deploy.cmd_deploy_record()
    return json.loads(capsys.readouterr().out.strip())


def test_prepare_payload_dev_shape(project_dir, monkeypatch, capsys):
    _write(project_dir, {"name": "t",
                         "milestones": [_ms_with_commit("ms-1", "done")]})
    payload = _prepare_payload(project_dir, monkeypatch, capsys)
    assert payload["deploy_type"] == "major"
    assert [t["id"] for t in payload["target_ids"]] == ["ms-1"]
    assert [t["id"] for t in payload["newly_completed_ms"]] == ["ms-1"]
    assert payload["patch_ms"] == []
    data = json.loads((project_dir / ".beacon" / "project.json").read_text())
    assert data.get("deployments", []) == []


def test_prepare_payload_non_milestone_deliverable_has_target_ids(
        project_dir, monkeypatch, capsys):
    _write(project_dir, _deal_project())
    payload = _prepare_payload(project_dir, monkeypatch, capsys)
    assert [t["id"] for t in payload["target_ids"]] == ["deal-1"]
    assert payload["newly_completed_ms"] == []
    assert payload["patch_ms"] == []
    assert payload["deploy_type"] == "minor"
