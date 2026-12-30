from __future__ import annotations

import json
import os
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

ROWS = [
    {"ts": "t1", "text": "mine 1", "session_id": "sv-MINE"},
    {"ts": "t2", "text": "other A", "session_id": "sv-OTHER1"},
    {"ts": "t3", "text": "mine 2", "session_id": "sv-MINE"},
    {"ts": "t4", "text": "other B", "session_id": "sv-OTHER2"},
    {"ts": "t5", "text": "untagged legacy"},
]


@pytest.fixture
def project(tmp_path, monkeypatch):
    b = tmp_path / ".beacon"
    b.mkdir()
    (b / "project.json").write_text('{"name":"t","milestones":[]}', encoding="utf-8")
    (b / "session_notes.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in ROWS), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    import cmd_note
    monkeypatch.setattr(cmd_note, "_resolve_session_id", lambda: "sv-MINE")
    return tmp_path, b / "session_notes.jsonl"


def _texts(f):
    return [json.loads(l)["text"] for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]


def test_default_clears_only_this_sessions_notes(project, monkeypatch):
    cwd, notes = project
    monkeypatch.setenv("BEACON_NOTE_CLEAR_YES", "1")
    monkeypatch.delenv("BEACON_NOTE_CLEAR_ALL", raising=False)
    import cmd_note
    cmd_note.cmd_note_clear()
    assert _texts(notes) == ["other A", "other B", "untagged legacy"], _texts(notes)


def test_untagged_notes_are_not_assumed_to_be_mine(project, monkeypatch):
    cwd, notes = project
    monkeypatch.setenv("BEACON_NOTE_CLEAR_YES", "1")
    import cmd_note
    cmd_note.cmd_note_clear()
    assert "untagged legacy" in _texts(notes)


def test_all_still_clears_everything(project, monkeypatch):
    cwd, notes = project
    monkeypatch.setenv("BEACON_NOTE_CLEAR_YES", "1")
    monkeypatch.setenv("BEACON_NOTE_CLEAR_ALL", "1")
    import cmd_note
    cmd_note.cmd_note_clear()
    assert not notes.exists(), _texts(notes)
    assert (cwd / ".beacon" / "session_notes.jsonl.bak").exists()


def test_all_names_whose_notes_it_will_take(project, monkeypatch, capsys):
    cwd, _ = project
    monkeypatch.setenv("BEACON_NOTE_CLEAR_ALL", "1")
    monkeypatch.delenv("BEACON_NOTE_CLEAR_YES", raising=False)
    import cmd_note
    with pytest.raises(SystemExit) as exc:
        cmd_note.cmd_note_clear()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "内訳 (セッション別)" in err, err
    assert "sv-OTHER1" in err and "sv-OTHER2" in err, err
    assert "← このセッション" in err, err
    assert "他セッションの引き継ぎメモが含まれます" in err, err


def test_all_without_confirmation_changes_nothing(project, monkeypatch):
    cwd, notes = project
    before = notes.read_text(encoding="utf-8")
    monkeypatch.setenv("BEACON_NOTE_CLEAR_ALL", "1")
    monkeypatch.delenv("BEACON_NOTE_CLEAR_YES", raising=False)
    import cmd_note
    with pytest.raises(SystemExit):
        cmd_note.cmd_note_clear()
    assert notes.read_text(encoding="utf-8") == before


def test_an_unresolvable_session_refuses_rather_than_guessing(project, monkeypatch):
    cwd, notes = project
    before = notes.read_text(encoding="utf-8")
    import cmd_note
    monkeypatch.setattr(cmd_note, "_resolve_session_id", lambda: "")
    monkeypatch.setenv("BEACON_NOTE_CLEAR_YES", "1")
    with pytest.raises(SystemExit) as exc:
        cmd_note.cmd_note_clear()
    assert exc.value.code == 1
    assert notes.read_text(encoding="utf-8") == before


def test_backup_keeps_the_restore_contract_and_avoids_the_purge_path(project, monkeypatch):
    cwd, notes = project
    monkeypatch.setenv("BEACON_NOTE_CLEAR_YES", "1")
    import cmd_note
    bak = pathlib.Path(cmd_note._get_notes_path() + ".bak")
    assert str(bak) != cmd_note._purge_backup_path()
    cmd_note.cmd_note_clear()
    saved = bak.read_text(encoding="utf-8")
    assert "other A" in saved and "mine 1" in saved, "退避は削除前の全文であること"


def test_session_end_routine_completes_with_other_sessions_present(project, monkeypatch):
    cwd, notes = project
    monkeypatch.setenv("BEACON_NOTE_CLEAR_YES", "1")
    import cmd_note
    cmd_note.cmd_note_clear()
    mine = [json.loads(l) for l in notes.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert not [n for n in mine if n.get("session_id") == "sv-MINE"]
    assert len(mine) == 3, "他セッション分は 1 件も失われていない"


def test_both_frontends_pass_the_all_flag():
    bash = (ROOT / "bin" / "beacon").read_text(encoding="utf-8")
    assert "BEACON_NOTE_CLEAR_ALL" in bash
    disp = (ROOT / "beacon_cli" / "dispatch.py").read_text(encoding="utf-8")
    assert "BEACON_NOTE_CLEAR_ALL" in disp
    sys.path.insert(0, str(ROOT))
    from beacon_cli import dispatch
    args = dispatch.build_parser().parse_args(["note", "clear", "--include-other-sessions", "--yes"])
    assert args.note_all is True and args.assume_yes is True

import shutil
import subprocess

BIN = ROOT / "bin" / "beacon"
BASH = shutil.which("bash")

MY_NOTE = {"ts": "2026-10-02T09:00:00+0900", "text": "mine", "session_id": "sv-SELF"}


@pytest.fixture
def owned_project(tmp_path):
    b = tmp_path / ".beacon"
    b.mkdir()
    (b / "project.json").write_text('{"name":"t","milestones":[]}', encoding="utf-8")
    e = dict(os.environ)
    e.pop("BEACON_PROJECT_FILE", None)
    subprocess.run([sys.executable, str(ROOT / "lib" / "commands.py"), "note_add"],
                   cwd=str(tmp_path), capture_output=True, text=True,
                   env={**e, "BEACON_NOTE_TEXT": "mine"})
    notes = b / "session_notes.jsonl"
    if not notes.exists() or not notes.read_text(encoding="utf-8").strip():
        pytest.skip("could not create a note owned by this session")
    return tmp_path, notes


def _bare_env():
    e = dict(os.environ)
    for k in ("BEACON_PROJECT_FILE", "BEACON_NOTE_CLEAR_YES", "BEACON_NOTE_CLEAR_ALL"):
        e.pop(k, None)
    return e


@pytest.mark.skipif(BASH is None, reason="bash required")
def test_bare_clear_refuses_without_confirmation_bash(owned_project):
    cwd, notes = owned_project
    r = subprocess.run([BASH, str(BIN), "note", "clear"], cwd=str(cwd),
                       capture_output=True, text=True, env=_bare_env())
    assert r.returncode != 0, "bare `note clear` succeeded silently: " + r.stdout
    assert notes.exists(), "bare `note clear` deleted the notes"
    assert "--yes" in r.stderr, r.stderr


def test_bare_clear_refuses_without_confirmation_python(owned_project):
    cwd, notes = owned_project
    r = subprocess.run(
        [sys.executable, "-c",
         "import sys, pathlib; sys.path.insert(0, %r);"
         "from beacon_cli import dispatch;"
         "sys.exit(dispatch.dispatch(pathlib.Path(%r), ['note','clear']))"
         % (str(ROOT), str(ROOT))],
        cwd=str(cwd), capture_output=True, text=True, env=_bare_env())
    assert r.returncode != 0, "dispatch.py cleared without --yes: " + r.stdout
    assert notes.exists(), "dispatch.py deleted the notes without --yes"


def test_the_scoped_refusal_does_not_claim_it_touches_other_sessions(owned_project):
    cwd, _ = owned_project
    r = subprocess.run(
        [sys.executable, "-c",
         "import sys, pathlib; sys.path.insert(0, %r);"
         "from beacon_cli import dispatch;"
         "sys.exit(dispatch.dispatch(pathlib.Path(%r), ['note','clear']))"
         % (str(ROOT), str(ROOT))],
        cwd=str(cwd), capture_output=True, text=True, env=_bare_env())
    assert "removes other sessions' handoff notes" not in r.stderr, r.stderr


def test_the_policy_literal_cannot_be_mistyped():
    import cmd_note
    with pytest.raises(ValueError):
        cmd_note._selective_delete(lambda n: True, label="x",
                                   write_backups=lambda *a: "b", confirm=False,
                                   rerun_hint="h", on_unconfirmed="typo")


def test_every_caller_names_its_policy_explicitly():
    import ast

    src = (ROOT / "lib" / "cmd_note.py").read_text(encoding="utf-8")
    tree = ast.parse(src)

    calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_selective_delete"
    ]
    assert calls, "_selective_delete の呼び出しが 1 件も見つからない (検査が空振り)"

    allowed = {"UNCONFIRMED_REFUSE", "UNCONFIRMED_PREVIEW"}
    for call in calls:
        kwargs = {kw.arg: kw.value for kw in call.keywords if kw.arg}
        assert "on_unconfirmed" in kwargs, (
            "line %d の _selective_delete が on_unconfirmed を省略している "
            "(既定値任せは方針を読み手から隠す)" % call.lineno)
        value = kwargs["on_unconfirmed"]
        assert isinstance(value, ast.Name) and value.id in allowed, (
            "line %d の on_unconfirmed が名前付き定数 %s のどれでもない"
            % (call.lineno, sorted(allowed)))

    used = {
        kw.value.id
        for call in calls for kw in call.keywords
        if kw.arg == "on_unconfirmed" and isinstance(kw.value, ast.Name)
    }
    assert used == allowed, used
