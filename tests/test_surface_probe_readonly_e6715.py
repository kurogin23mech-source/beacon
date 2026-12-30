from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

import cli_surface
import commands
import readonly_gate


@pytest.fixture
def project(tmp_path, monkeypatch):
    beacon = tmp_path / ".beacon"
    beacon.mkdir()
    (beacon / "project.json").write_text(
        json.dumps({"name": "t", "milestones": []}), encoding="utf-8")
    (beacon / "session_notes.jsonl").write_text(
        json.dumps({"ts": "2026-10-01T00:00:00+0900", "text": "handoff"}) + "\n",
        encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _fingerprint(root: Path) -> dict:
    out = {}
    for p in sorted((root / ".beacon").rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _notes(root: Path) -> list:
    f = root / ".beacon" / "session_notes.jsonl"
    if not f.exists():
        return []
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]


def test_snapshot_leaves_the_project_unchanged(project):
    before = _fingerprint(project)
    commands._collect_surface_snapshot()
    assert _fingerprint(project) == before, (
        "the AX surface probe wrote to the project")


def test_snapshot_writes_no_probe_note(project):
    commands._collect_surface_snapshot(commands_list=["note"])
    texts = [n.get("text") for n in _notes(project)]
    assert cli_surface.SURFACE_PROBE_SENTINEL not in texts, texts
    assert texts == ["handoff"], texts


def test_without_the_gate_the_probe_does_write(project, monkeypatch):
    monkeypatch.setattr(readonly_gate, "active_reason", lambda env=None: None)
    real_run = subprocess.run

    def _ungated(argv, **kw):
        env = dict(kw.pop("env", None) or os.environ)
        env.pop("BEACON_SURFACE_PROBE", None)
        return real_run(argv, env=env, **kw)

    monkeypatch.setattr(commands.subprocess, "run", _ungated)
    commands._collect_surface_snapshot(commands_list=["note"])
    texts = [n.get("text") for n in _notes(project)]
    assert cli_surface.SURFACE_PROBE_SENTINEL in texts, (
        "ungated probe did not write — this test no longer proves the gate "
        "is what keeps the project clean: " + repr(texts))


def test_blocked_probe_is_not_reported_as_a_silent_no_op(project):
    probe = commands._collect_surface_snapshot(commands_list=["note"])[0]
    assert probe["blocked_by_readonly_gate"] is True, probe
    assert probe["silent_no_op"] is False, probe
    assert probe["exit_code"] == readonly_gate.PROBE_REFUSAL_EXIT, probe
    assert "refused" in probe["stderr"], probe


def test_an_unrunnable_probe_states_both_verdicts(project, monkeypatch):
    import subprocess as sp

    def _boom(*a, **k):
        raise sp.TimeoutExpired(cmd="beacon", timeout=60)

    monkeypatch.setattr(commands.subprocess, "run", _boom)
    probe = commands._collect_surface_snapshot(commands_list=["note"])[0]
    assert "error" in probe and "TimeoutExpired" in probe["error"], probe
    assert probe["silent_no_op"] is False, probe
    assert probe["blocked_by_readonly_gate"] is False, probe


def test_read_only_group_probe_still_shows_its_real_surface(project):
    probe = commands._collect_surface_snapshot(commands_list=["milestone"])[0]
    assert probe["blocked_by_readonly_gate"] is False, probe
    assert (probe["stdout"] + probe["stderr"]).strip(), probe


def _docstring_nodes(tree):
    import ast
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                 ast.AsyncFunctionDef)):
            continue
        body = getattr(node, "body", None) or []
        if (body and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)):
            out.add(id(body[0].value))
    return out


def _functional_sentinel_copies(literal: str, files) -> list:
    import ast
    offenders = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if literal not in text:
            continue
        if path.suffix != ".py":
            offenders.append(path)
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            offenders.append(path)
            continue
        skip = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and literal in node.value and id(node) not in skip):
                offenders.append(path)
                break
    return offenders


def _scanned_files():
    return [p for p in sorted((ROOT / "lib").glob("*.py")) + sorted((ROOT / "bin").rglob("*"))
            if p.is_file() and p.name != "cli_surface.py"]


def test_sentinel_has_a_single_definition():
    offenders = _functional_sentinel_copies(
        cli_surface.SURFACE_PROBE_SENTINEL, _scanned_files())
    assert offenders == [], (
        "hardcoded copy of the probe sentinel; import "
        "cli_surface.SURFACE_PROBE_SENTINEL instead: "
        + ", ".join(str(p.relative_to(ROOT)) for p in offenders))


def test_the_sentinel_guard_catches_a_real_copy(tmp_path):
    literal = cli_surface.SURFACE_PROBE_SENTINEL
    prose = tmp_path / "prose.py"
    prose.write_text('"""example: milestone %s"""\n' % literal, encoding="utf-8")
    code = tmp_path / "code.py"
    code.write_text('bogus = "%s"\n' % literal, encoding="utf-8")
    assert _functional_sentinel_copies(literal, [prose]) == []
    assert _functional_sentinel_copies(literal, [code]) == [code]
