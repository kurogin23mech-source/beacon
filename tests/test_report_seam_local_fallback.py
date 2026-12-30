from __future__ import annotations

import ast
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands
import cmd_issue
import core


@pytest.fixture
def local_project(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        beacon_dir = Path(tmp) / ".beacon"
        beacon_dir.mkdir()
        project_file = beacon_dir / "project.json"
        project_file.write_text(
            json.dumps({
                "name": "test",
                "milestones": [
                    {"id": "ms-1", "title": "Test", "status": "in_progress",
                     "entries": [], "progress": 0},
                ],
                "summary": "",
            }),
            encoding="utf-8",
        )
        monkeypatch.setenv("BEACON_PROJECT_FILE", str(project_file))
        monkeypatch.delenv("BEACON_CLOUD", raising=False)
        monkeypatch.setenv("BEACON_OPERATIONS_BACKEND", "local")
        monkeypatch.chdir(tmp)
        for var in ("BEACON_OPERATION_AUTO_EXECUTE", "BEACON_OPERATION_ENVELOPE_ID",
                    "BEACON_HASH", "BEACON_MESSAGE", "BEACON_MS_ID", "BEACON_PROGRESS",
                    "BEACON_RESOLVES", "BEACON_RESOLVES_SET", "BEACON_JSON",
                    "BEACON_SUMMARY", "BEACON_BEHAVIOR", "BEACON_DATE"):
            monkeypatch.delenv(var, raising=False)
        yield project_file


def test_log_commit_local_mode_roundtrip(local_project):
    data = commands.load_project()
    result = core.log_commit(
        data, ms_id="ms-1", commit_hash="abc1234",
        message="local mode commit", date="2026-07-28", progress="30")
    commands.save_project(data)

    assert result["status"] == "logged"
    assert result["hash"] == "abc1234"
    assert result["milestone"] == "ms-1"
    assert result["progress"] == 30

    reloaded = commands.load_project()
    ms = reloaded["milestones"][0]
    assert ms["progress"] == 30
    assert any(e.get("meta", {}).get("hash") == "abc1234" for e in ms["entries"])


def test_issue_import_local_mode_roundtrip(local_project):
    data = commands.load_project()
    eid = core.issue_import(
        data, ms_id="ms-1", number=7,
        url="https://github.com/o/r/issues/7", title="Local mode issue",
        body="body")
    commands.save_project(data)

    assert isinstance(eid, str) and eid.startswith("e-")
    reloaded = commands.load_project()
    ms = reloaded["milestones"][0]
    task = next(e for e in ms["entries"] if e["id"] == eid)
    assert task["description"] == "#7: Local mode issue"
    assert task["meta"]["issue_number"] == 7
    assert task["meta"]["priority"] == core.UNTRIAGED_PRIORITY


def test_cmd_log_stdout_contract(local_project, monkeypatch, capsys):
    monkeypatch.setenv("BEACON_HASH", "abc1234")
    monkeypatch.setenv("BEACON_MESSAGE", "seam stdout check")
    monkeypatch.setenv("BEACON_MS_ID", "ms-1")
    monkeypatch.setenv("BEACON_PROGRESS", "40")
    commands.cmd_log()
    out = capsys.readouterr().out
    assert "Logged abc1234 to" in out
    assert "Progress: 40%" in out


def test_cmd_issue_import_stdout_contract(local_project, monkeypatch, capsys):
    import gh_port
    monkeypatch.setattr(gh_port, "issue_view", lambda number: {
        "url": "https://github.com/o/r/issues/9", "title": "Stubbed issue",
        "body": "b", "state": "OPEN"})
    monkeypatch.setenv("BEACON_ISSUE_NUMBER", "9")
    monkeypatch.setenv("BEACON_MS_ID", "ms-1")
    commands.cmd_issue_import()
    out = capsys.readouterr().out
    assert "Imported Issue #9 →" in out
    assert "Stubbed issue" in out


def test_report_primitive_imports_only_stdlib():
    seam_path = Path(__file__).resolve().parents[1] / "lib" / "report_primitive.py"
    tree = ast.parse(seam_path.read_text(encoding="utf-8"))
    imported_roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                imported_roots.add(a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.level == 0:
                imported_roots.add(node.module.split(".")[0])
    forbidden = {"requests", "urllib", "urllib3", "http", "socket", "boto3",
                 "botocore", "google", "firebase_admin", "firestore_client",
                 "dynamodb_client", "app", "server"}
    leaked = imported_roots & forbidden
    assert not leaked, f"report_primitive must stay server-free; leaked: {leaked}"
