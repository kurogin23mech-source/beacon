from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "bin" / "beacon"
COMMANDS_PY = ROOT / "lib" / "commands.py"
BASH = shutil.which("bash")

sys.path.insert(0, str(ROOT / "lib"))

NOTE_LINE = json.dumps({"ts": "2026-09-29T10:00:00+0900", "text": "handoff"}) + "\n"
CLEAR_ALL = ["clear", "--include-other-sessions"]


@pytest.fixture
def project(tmp_path):
    beacon = tmp_path / ".beacon"
    beacon.mkdir()
    (beacon / "project.json").write_text(
        json.dumps({"name": "t", "milestones": []}), encoding="utf-8"
    )
    notes = beacon / "session_notes.jsonl"
    notes.write_text(NOTE_LINE, encoding="utf-8")
    return tmp_path, notes


def _run(cwd, *args, env=None):
    e = dict(os.environ)
    e.pop("BEACON_HELP_ONLY", None)
    e.pop("BEACON_NOTE_CLEAR_YES", None)
    if env:
        e.update(env)
    return subprocess.run(
        [BASH, str(BIN), *args], cwd=str(cwd), capture_output=True, text=True, env=e
    )


@pytest.mark.skipif(BASH is None, reason="bash required")
@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_note_clear_help_does_not_delete_notes(project, flag):
    cwd, notes = project
    r = _run(cwd, "note", *CLEAR_ALL, flag)
    assert notes.exists(), (
        f"`beacon note clear {flag}` DELETED the session notes — asking for help "
        "must never mutate data (e-6654)"
    )
    assert notes.read_text(encoding="utf-8") == NOTE_LINE
    assert "clear" in r.stdout.lower(), r.stdout + r.stderr
    assert "cleared" not in r.stdout.lower(), (
        "clear actually ran under --help: " + r.stdout
    )


@pytest.mark.skipif(BASH is None, reason="bash required")
def test_note_list_help_renders_usage_not_the_notes(project):
    cwd, _ = project
    r = _run(cwd, "note", "list", "--help")
    assert "handoff" not in r.stdout, (
        "`note list --help` printed note CONTENT instead of usage: " + r.stdout
    )
    assert "--json" in r.stdout, r.stdout + r.stderr


@pytest.mark.skipif(BASH is None, reason="bash required")
def test_note_help_lists_subcommands(project):
    cwd, _ = project
    r = _run(cwd, "note", "--help")
    out = r.stdout
    assert "beacon note list" in out and "beacon note clear" in out, out + r.stderr


@pytest.mark.skipif(BASH is None, reason="bash required")
def test_bare_note_clear_refuses_without_yes(project):
    cwd, notes = project
    r = _run(cwd, "note", *CLEAR_ALL)
    assert r.returncode != 0, "bare `note clear` succeeded silently: " + r.stdout
    assert notes.exists(), "bare `note clear` deleted the notes"
    assert "--yes" in r.stderr, r.stderr
    assert "1 session note" in r.stderr, r.stderr


@pytest.mark.skipif(BASH is None, reason="bash required")
@pytest.mark.parametrize("flag", ["--yes", "-y"])
def test_note_clear_with_yes_still_clears(project, flag):
    cwd, notes = project
    r = _run(cwd, "note", *CLEAR_ALL, flag)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not notes.exists(), "clear --yes did not clear: " + r.stdout
    assert notes.with_suffix(".jsonl.bak").exists(), "local backup was not kept"


def test_help_only_refuses_destructive_verb_even_with_confirmation(project):
    cwd, notes = project
    r = subprocess.run(
        [sys.executable, str(COMMANDS_PY), "note_clear"],
        cwd=str(cwd), capture_output=True, text=True,
        env={**os.environ, "BEACON_HELP_ONLY": "1", "BEACON_NOTE_CLEAR_YES": "1"},
    )
    assert notes.exists(), "HELP_ONLY did not stop a destructive verb: " + r.stdout
    assert "NOT executed" in r.stdout, r.stdout + r.stderr


def test_help_only_still_allows_read_only_verb(project):
    cwd, _ = project
    r = subprocess.run(
        [sys.executable, str(COMMANDS_PY), "note_list"],
        cwd=str(cwd), capture_output=True, text=True,
        env={**os.environ, "BEACON_HELP_ONLY": "1",
             "BEACON_NOTE_LIST_ALL": "1"},
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "handoff" in r.stdout, r.stdout + r.stderr


def test_every_destructive_note_verb_is_classified_non_q():
    from verb_ledger import classify

    assert (classify("note_clear") or {}).get("cls") != "Q"
    assert (classify("note_add") or {}).get("cls") != "Q"
    assert (classify("note_list") or {}).get("cls") == "Q"


def test_unclassified_verb_is_treated_as_unsafe():
    from verb_ledger import classify

    assert classify("definitely_not_a_real_verb_e6654") is None


FALL_THROUGH_VERB = ("deploy", "delete")
FALL_THROUGH_KEY = "deploy_delete"


def test_the_fall_through_verb_still_has_no_help_entry():
    from verb_ledger import classify

    assert (classify(FALL_THROUGH_KEY) or {}).get("cls") != "Q", FALL_THROUGH_KEY
    r = subprocess.run(
        [sys.executable, str(COMMANDS_PY), "help_render"],
        cwd=str(ROOT), capture_output=True, text=True,
        env={**os.environ, "BEACON_HELP_QUERY": " ".join(FALL_THROUGH_VERB)},
    )
    assert r.returncode == 3, (
        f"`beacon {' '.join(FALL_THROUGH_VERB)}` now HAS a help entry (exit "
        f"{r.returncode}), so it no longer exercises the fall-through. Pick "
        "another non-Q verb whose help_render exits 3 and update "
        "FALL_THROUGH_VERB."
    )


@pytest.mark.skipif(BASH is None, reason="bash required")
def test_bin_beacon_sets_help_only_on_the_fall_through(project):
    cwd, _ = project
    r = _run(cwd, *FALL_THROUGH_VERB, "--help")
    assert "NOT executed" in r.stdout, (
        "the help fall-through did not arm BEACON_HELP_ONLY — an unregistered "
        "destructive verb would have RUN under --help: "
        + r.stdout + r.stderr
    )
    assert r.returncode == 0, "a help request must still exit 0: " + r.stderr


def test_the_gate_refuses_an_unclassified_verb(monkeypatch):
    import readonly_gate

    assert readonly_gate.verb_is_read_only("definitely_not_a_real_verb_e7185") is False
    assert readonly_gate.verb_is_read_only("note_list") is True


def test_the_gate_refuses_when_the_ledger_cannot_be_imported(monkeypatch):
    import builtins

    import readonly_gate

    real_import = builtins.__import__

    def _no_ledger(name, *a, **k):
        if name == "verb_ledger":
            raise ImportError("ledger unavailable")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", _no_ledger)
    assert readonly_gate.verb_is_read_only("note_list") is False


def _dispatch_note(cwd, *argv):
    code = (
        "import sys, pathlib\n"
        "from beacon_cli.dispatch import dispatch\n"
        f"sys.exit(dispatch(pathlib.Path({str(ROOT)!r}), sys.argv[1:]))\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(ROOT / "lib")])
    env.pop("BEACON_NOTE_CLEAR_YES", None)
    return subprocess.run(
        [sys.executable, "-c", code, *argv],
        cwd=str(cwd), capture_output=True, text=True, env=env,
    )


def test_dispatch_frontend_also_refuses_bare_clear(project):
    cwd, notes = project
    r = _dispatch_note(cwd, "note", *CLEAR_ALL)
    assert r.returncode != 0, r.stdout + r.stderr
    assert notes.exists(), "dispatch.py cleared notes without --yes"
    assert "--yes" in r.stderr, r.stderr


@pytest.mark.parametrize("flag", ["--yes", "-y"])
def test_dispatch_frontend_clears_with_yes(project, flag):
    cwd, notes = project
    r = _dispatch_note(cwd, "note", *CLEAR_ALL, flag)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not notes.exists(), "dispatch.py --yes did not clear: " + r.stdout


def test_dispatch_frontend_help_does_not_clear(project):
    cwd, notes = project
    r = _dispatch_note(cwd, "note", "clear", "--help")
    assert notes.exists(), "dispatch.py `note clear --help` deleted the notes"
    assert "--yes" in r.stdout, r.stdout + r.stderr
