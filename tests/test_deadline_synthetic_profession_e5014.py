from __future__ import annotations

import json
import os
import sys
from pathlib import Path

LIB = Path(__file__).parent.parent / "lib"
SERVER = Path(__file__).parent.parent / "server"
sys.path.insert(0, str(LIB))
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(Path(__file__).parent))

import deadline
import commands
import app
from synth_profession import build_synthetic_project

TODAY = "2026-08-10"


def _fires(item) -> bool:
    return deadline.work_item_temporal_status(item, TODAY) in (
        deadline.TRANSITION_DUE, deadline.TRANSITION_OVERDUE)


def _server_firing_set(project) -> set:
    return {
        (c["item"].get("id"), c["kind"], deadline.deadline_of(c["item"]),
         c["recipient"])
        for c in app._deadline_reminder_candidates(project)
        if _fires(c["item"])
    }


def _sessionstart_items(project, tmp_path, monkeypatch) -> list:
    cwd = tmp_path / "proj"
    (cwd / ".beacon").mkdir(parents=True)
    (cwd / ".beacon" / "project.json").write_text(
        json.dumps(project, ensure_ascii=False), encoding="utf-8")
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(cwd / ".beacon" / "project.json"))
    monkeypatch.setenv("BEACON_JSON", "1")
    monkeypatch.setattr(commands, "_today_iso", lambda: TODAY)
    import io
    from contextlib import redirect_stdout
    buf = io.StringIO()
    with redirect_stdout(buf):
        commands.cmd_deadline_due()
    return json.loads(buf.getvalue())["items"]


def test_synthetic_profession_deadline_fires_server_reminder():
    project = build_synthetic_project(duty_overdue=True)
    firing = _server_firing_set(project)
    assert ("duty-1", "duty", "2026-08-06", "sv-comp") in firing, firing
    duty = project["obligations"][0]["duties"][0]
    assert deadline.work_item_temporal_status(duty, TODAY) == deadline.TRANSITION_OVERDUE


def test_synthetic_profession_deadline_shows_in_deadline_due(tmp_path, monkeypatch):
    project = build_synthetic_project(duty_overdue=True)
    items = _sessionstart_items(project, tmp_path, monkeypatch)
    hit = [r for r in items if r["kind"] == "duty" and r["deadline"] == "2026-08-06"]
    assert len(hit) == 1, items
    assert hit[0]["temporal"] == deadline.TRANSITION_OVERDUE
    assert "obl-1" in hit[0]["context"] and "duty-1" in hit[0]["context"]


def test_deadline_lights_up_only_because_of_the_manifest_declaration():
    with_manifest = build_synthetic_project(duty_overdue=True)
    assert ("duty-1", "duty", "2026-08-06", "sv-comp") in _server_firing_set(with_manifest)

    without = build_synthetic_project(duty_overdue=True)
    without.pop("target_classes")
    firing = _server_firing_set(without)
    assert not any(t[0] == "duty-1" for t in firing), (
        "duty-1 fired WITHOUT its manifest declaration — a path hardcodes the "
        "obligations/duties collection instead of reading the descriptor: " + str(firing))


def test_future_synthetic_deadline_does_not_fire_either_site(tmp_path, monkeypatch):
    project = build_synthetic_project(duty_overdue=False)
    assert not any(t[0] == "duty-1" for t in _server_firing_set(project))
    items = _sessionstart_items(project, tmp_path, monkeypatch)
    assert not any(r["kind"] == "duty" for r in items), items
