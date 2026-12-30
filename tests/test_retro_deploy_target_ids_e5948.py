import json

import cmd_retro


def _run_prepare(data, monkeypatch, capsys):
    monkeypatch.setattr(cmd_retro, "load_project", lambda: data)
    monkeypatch.setattr(cmd_retro, "_load_local_documents", lambda: [])
    monkeypatch.delenv("BEACON_SINCE", raising=False)
    monkeypatch.delenv("BEACON_UNTIL", raising=False)
    monkeypatch.delenv("BEACON_RETRO_CATCH_UP", raising=False)
    cmd_retro.cmd_retro_prepare()
    return json.loads(capsys.readouterr().out)


def test_weekly_deploy_surfaces_generic_target_ids(monkeypatch, capsys):
    data = {
        "name": "T",
        "profession": "dev",
        "milestones": [],
        "deployments": [
            {
                "id": "e-100",
                "type": "minor",
                "date": "2026-09-04T10:00:00Z",
                "milestones": [],
                "target_ids": ["opp-3"],
                "newly_completed_ms": [],
                "description": "ship",
            }
        ],
    }
    out = _run_prepare(data, monkeypatch, capsys)
    assert len(out["deploys"]) == 1
    dep = out["deploys"][0]
    assert dep["target_ids"] == ["opp-3"]
    assert dep["milestones"] == []


def test_weekly_deploy_missing_target_ids_defaults_empty(monkeypatch, capsys):
    data = {
        "name": "T",
        "profession": "dev",
        "milestones": [],
        "deployments": [
            {
                "id": "e-99",
                "type": "major",
                "date": "2026-09-04T10:00:00Z",
                "milestones": ["ms-1"],
                "newly_completed_ms": [],
                "description": "old deploy",
            }
        ],
    }
    out = _run_prepare(data, monkeypatch, capsys)
    dep = out["deploys"][0]
    assert dep["target_ids"] == []
    assert dep["milestones"] == ["ms-1"]
