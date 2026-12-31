from __future__ import annotations

import json
import os
import sys
from pathlib import Path

LIB = Path(__file__).parent.parent / "lib"
SERVER = Path(__file__).parent.parent / "server"
sys.path.insert(0, str(LIB))
sys.path.insert(0, str(SERVER))

import deadline
import commands
import app

TODAY = "2026-08-09"


def _mixed_project():
    return {
        "id": "p1", "name": "mix", "profession": "dev",
        "milestones": [
            {"id": "ms-1", "title": "進行中", "status": "in_progress",
             "target_date": "2026-08-05",
             "occupation": {"session_id": "sv-ip"},
             "entries": [
                 {"id": "e-1", "type": "task", "description": "期限切れ",
                  "deadline": "2026-08-06", "status": "todo"},
                 {"id": "e-2", "type": "task", "description": "未来",
                  "deadline": "2099-01-01", "status": "todo"},
                 {"id": "e-3", "type": "task", "description": "完了",
                  "deadline": "2026-08-01", "status": "done"},
                 {"id": "e-4", "type": "task", "description": "締切なし",
                  "status": "todo"},
                 {"id": "e-5", "type": "commit", "description": "c"},
             ]},
            {"id": "ms-2", "title": "観察中", "status": "observing",
             "target_date": "",
             "occupation": {"session_id": "sv-obs"},
             "entries": [
                 {"id": "e-6", "type": "task", "description": "観察中の期限切れ",
                  "deadline": "2026-08-04", "status": "todo"},
             ]},
            {"id": "ms-3", "title": "完了MS", "status": "done",
             "target_date": "2026-07-01",
             "occupation": {"session_id": "sv-done"},
             "entries": [
                 {"id": "e-7", "type": "task", "description": "完了MS配下の期限切れ",
                  "deadline": "2026-08-02", "status": "todo"},
             ]},
            {"id": "ms-4", "title": "未claim", "status": "todo",
             "target_date": "2026-08-03",
             "entries": []},
        ],
        "opportunities": [
            {"id": "opp-1", "label": "A社", "status": "open", "phase": "lead",
             "occupation": {"session_id": "sv-sales"},
             "activities": [
                 {"id": "act-1", "description": "会食", "deadline": "2026-08-07",
                  "status": "todo"},
                 {"id": "act-2", "description": "未来訪問", "deadline": "2099-01-01",
                  "status": "todo"},
             ],
             "communications": [{"id": "comm-1", "description": "deck"}]},
        ],
    }


def _fires(item):
    return deadline.work_item_temporal_status(item, TODAY) in (
        deadline.TRANSITION_DUE, deadline.TRANSITION_OVERDUE)


def _old_server_candidates(project):
    for ms in (project.get("milestones", []) or []):
        recipient = (ms.get("occupation") or {}).get("session_id", "") or ""
        label = ms.get("title") or ms.get("label") or ms.get("id", "")
        yield ms, "milestone", label, recipient
        for e in (ms.get("entries", []) or []):
            if e.get("type") == "task":
                yield e, "task", e.get("description") or e.get("id", ""), recipient
    for opp in (project.get("opportunities", []) or []):
        recipient = (opp.get("occupation") or {}).get("session_id", "") or ""
        for a in (opp.get("activities", []) or []):
            yield a, "activity", a.get("description") or a.get("id", ""), recipient


def _old_sessionstart_rows(project):
    _TERMINAL = {"done", "cancelled"}
    rows = []
    for ms in project.get("milestones", []):
        item = {"deadline": ms.get("target_date", ""), "status": ms.get("status", "")}
        if _fires(item):
            rows.append(("milestone", ms["id"], ms.get("target_date", "")))
    for ms in project.get("milestones", []):
        if ms.get("status") in _TERMINAL:
            continue
        for e in ms.get("entries", []):
            if e.get("type") == "task" and _fires(e):
                rows.append(("task", e["id"], deadline.deadline_of(e)))
    for opp in project.get("opportunities", []):
        for a in opp.get("activities", []):
            if _fires(a):
                rows.append(("activity", a["id"], deadline.deadline_of(a)))
    return set(rows)


def test_server_firing_set_parity():
    project = _mixed_project()

    def _unpack(cand):
        if isinstance(cand, dict):
            return cand["item"], cand["kind"], cand["recipient"]
        item, kind, _label, recipient = cand
        return item, kind, recipient

    def firing_set(candidates):
        rows = (_unpack(c) for c in candidates)
        return {
            (item.get("id"), kind, deadline.deadline_of(item), recipient)
            for item, kind, recipient in rows
            if _fires(item)
        }

    old = firing_set(_old_server_candidates(project))
    new = firing_set(app._deadline_reminder_candidates(project))
    assert new == old, f"server parity broke: only-new={new - old}, only-old={old - new}"
    assert ("e-1", "task", "2026-08-06", "sv-ip") in new
    assert ("e-7", "task", "2026-08-02", "sv-done") in new
    assert ("act-1", "activity", "2026-08-07", "sv-sales") in new
    assert ("ms-1", "milestone", "2026-08-05", "sv-ip") in new


def test_sessionstart_row_parity(tmp_path, monkeypatch, capsys):
    project = _mixed_project()
    old_rows = _old_sessionstart_rows(project)

    cwd = tmp_path / "proj"
    (cwd / ".beacon").mkdir(parents=True)
    (cwd / ".beacon" / "project.json").write_text(
        json.dumps(project, ensure_ascii=False), encoding="utf-8")
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(cwd / ".beacon" / "project.json"))
    monkeypatch.setenv("BEACON_JSON", "1")
    monkeypatch.setattr(commands, "_today_iso", lambda: TODAY)

    commands.cmd_deadline_due()
    items = json.loads(capsys.readouterr().out)["items"]
    new_rows = set()
    for r in items:
        ctx = r["context"]
        rid = ctx.split(" / ")[-1]
        new_rows.add((r["kind"], rid, r["deadline"]))
    assert new_rows == old_rows, (
        f"session-start parity broke: only-new={new_rows - old_rows}, "
        f"only-old={old_rows - new_rows}")
    assert ("task", "e-7", "2026-08-02") not in new_rows
    assert ("task", "e-6", "2026-08-04") in new_rows
