from __future__ import annotations

import builtins
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import cmd_note

MINE = {"ts": "2026-09-29T10:00:00+0900", "text": "mine", "session_id": "sv-child"}
PARENT = {"ts": "2026-09-29T09:00:00+0900", "text": "parent handoff",
          "session_id": "sv-parent"}


def _write_local(beacon_dir, *notes):
    (beacon_dir / "session_notes.jsonl").write_text(
        "".join(json.dumps(n, ensure_ascii=False) + "\n" for n in notes), encoding="utf-8")


@pytest.fixture(autouse=True)
def _confirmed(monkeypatch):
    monkeypatch.setenv("BEACON_NOTE_CLEAR_YES", "1")
    monkeypatch.setenv("BEACON_NOTE_CLEAR_ALL", "1")
    monkeypatch.delenv("BEACON_JSON", raising=False)


@pytest.fixture
def local_only(tmp_path, monkeypatch):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir()
    (beacon_dir / "project.json").write_text(json.dumps({"name": "t", "milestones": []}))
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(beacon_dir / "project.json"))
    return beacon_dir


def _stub_cloud(monkeypatch, notes, error="", clear_raises=None):
    state = {"cleared": False, "pushed": []}

    monkeypatch.setattr(cmd_note, "_fetch_cloud_notes",
                        lambda pid: (list(notes), error))

    def _push_ok(n):
        state["pushed"].append(n)
        return ""

    monkeypatch.setattr(cmd_note, "_push_note_to_cloud_or_error", _push_ok)

    class _Client:
        def __init__(self, *a, **k):
            pass

        def clear_notes(self, project_id):
            if clear_raises:
                raise clear_raises
            state["cleared"] = True

    import api_client
    monkeypatch.setattr(api_client, "ApiClient", _Client)
    import auth
    monkeypatch.setattr(auth, "load_credentials", lambda: {"id_token": "t"})
    return state


def _fail_writing(monkeypatch, target, error="no space left on device"):
    real_open = builtins.open

    def _guarded(file, mode="r", *a, **k):
        if str(file) == target and any(c in mode for c in "wxa+"):
            raise OSError(error)
        return real_open(file, mode, *a, **k)

    monkeypatch.setattr(builtins, "open", _guarded)


def test_clear_snapshots_cloud_before_deleting(fake_cloud_config, monkeypatch, capsys):
    _write_local(fake_cloud_config, MINE)
    state = _stub_cloud(monkeypatch, [MINE, PARENT])
    cmd_note.cmd_note_clear()
    capsys.readouterr()
    assert state["cleared"], "cloud delete never ran"
    backup = cmd_note._cloud_backup_path()
    saved = cmd_note._read_local_notes(backup)
    assert [n["text"] for n in saved] == ["mine", "parent handoff"], saved


def test_both_backups_hold_the_pre_clear_content(fake_cloud_config, monkeypatch, capsys):
    _write_local(fake_cloud_config, MINE)
    _stub_cloud(monkeypatch, [MINE, PARENT])
    cmd_note.cmd_note_clear()
    capsys.readouterr()
    local_bak = cmd_note._get_notes_path() + ".bak"
    assert [n["text"] for n in cmd_note._read_local_notes(local_bak)] == ["mine"]
    assert {n["text"] for n in
            cmd_note._read_local_notes(cmd_note._cloud_backup_path())} == {"mine", "parent handoff"}


def test_unreadable_cloud_aborts_without_deleting_anything(fake_cloud_config, monkeypatch, capsys):
    _write_local(fake_cloud_config, MINE)
    state = _stub_cloud(monkeypatch, [], error="ConnectionError: down")
    with pytest.raises(SystemExit) as exc:
        cmd_note.cmd_note_clear()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "何も削除していません" in err, err
    assert not state["cleared"], "cloud was deleted despite having no backup"
    assert os.path.exists(cmd_note._get_notes_path()), "local was cleared anyway"
    assert not os.path.exists(cmd_note._get_notes_path() + ".bak")


def test_unwritable_local_backup_aborts_without_deleting_anything(
        fake_cloud_config, monkeypatch, capsys):
    _write_local(fake_cloud_config, MINE)
    state = _stub_cloud(monkeypatch, [MINE, PARENT])
    _fail_writing(monkeypatch, cmd_note._get_notes_path() + ".bak")

    with pytest.raises(SystemExit) as exc:
        cmd_note.cmd_note_clear()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "退避を書けません" in err, err
    assert "何も削除していません" in err, err
    assert not state["cleared"], "cloud was wiped with no backup behind it"
    assert [n["text"] for n in cmd_note._read_local_notes(
        cmd_note._get_notes_path())] == ["mine"], "local notes were deleted"
    assert not os.path.exists(cmd_note._cloud_backup_path())


def test_failed_cloud_delete_is_reported_not_swallowed(fake_cloud_config, monkeypatch, capsys):
    _write_local(fake_cloud_config, MINE)
    _stub_cloud(monkeypatch, [MINE], clear_raises=RuntimeError("500"))
    cmd_note.cmd_note_clear()
    out = capsys.readouterr()
    assert "cloud のメモを削除できませんでした" in out.err, out.err
    assert "cloud 側は残っています" in out.err


def test_local_mode_clear_needs_no_cloud_snapshot(local_only, monkeypatch, capsys):
    _write_local(local_only, MINE)
    monkeypatch.setattr(cmd_note, "_fetch_cloud_notes",
                        lambda pid: pytest.fail("local mode reached for cloud"))
    cmd_note.cmd_note_clear()
    capsys.readouterr()
    assert not os.path.exists(cmd_note._get_notes_path())
    assert os.path.exists(cmd_note._get_notes_path() + ".bak")
    assert not os.path.exists(cmd_note._cloud_backup_path())


def test_restore_round_trip_local(local_only, monkeypatch, capsys):
    _write_local(local_only, MINE, PARENT)
    cmd_note.cmd_note_clear()
    capsys.readouterr()
    cmd_note.cmd_note_restore()
    capsys.readouterr()
    got = cmd_note._read_local_notes(cmd_note._get_notes_path())
    assert {n["text"] for n in got} == {"mine", "parent handoff"}


def test_restore_reposts_cloud_only_notes(fake_cloud_config, monkeypatch, capsys):
    _write_local(fake_cloud_config, MINE)
    state = _stub_cloud(monkeypatch, [MINE, PARENT])
    cmd_note.cmd_note_clear()
    capsys.readouterr()
    monkeypatch.setattr(cmd_note, "_fetch_cloud_notes", lambda pid: ([], ""))
    cmd_note.cmd_note_restore()
    capsys.readouterr()
    assert {n["text"] for n in state["pushed"]} == {"mine", "parent handoff"}, state["pushed"]


def test_restore_is_idempotent(local_only, capsys):
    _write_local(local_only, MINE, PARENT)
    cmd_note.cmd_note_clear()
    capsys.readouterr()
    cmd_note.cmd_note_restore()
    cmd_note.cmd_note_restore()
    capsys.readouterr()
    got = cmd_note._read_local_notes(cmd_note._get_notes_path())
    assert len(got) == 2, got


def test_restore_does_not_write_the_origin_view_field(fake_cloud_config, monkeypatch, capsys):
    _write_local(fake_cloud_config, MINE)
    state = _stub_cloud(monkeypatch, [dict(PARENT, origin="cloud")])
    cmd_note.cmd_note_clear()
    capsys.readouterr()
    monkeypatch.setattr(cmd_note, "_fetch_cloud_notes", lambda pid: ([], ""))
    cmd_note.cmd_note_restore()
    capsys.readouterr()
    assert all("origin" not in n for n in state["pushed"]), state["pushed"]


def test_restore_without_backups_refuses(local_only, capsys):
    with pytest.raises(SystemExit) as exc:
        cmd_note.cmd_note_restore()
    assert exc.value.code == 1
    assert "復元できる退避がありません" in capsys.readouterr().err


def test_restore_keeps_cloud_backup_when_cloud_unreachable(fake_cloud_config, monkeypatch, capsys):
    _write_local(fake_cloud_config, MINE)
    _stub_cloud(monkeypatch, [MINE, PARENT])
    cmd_note.cmd_note_clear()
    capsys.readouterr()
    monkeypatch.setattr(cmd_note, "_fetch_cloud_notes",
                        lambda pid: ([], "ConnectionError: down"))
    cmd_note.cmd_note_restore()
    err = capsys.readouterr().err
    assert "cloud への復元は行いません" in err, err
    assert os.path.exists(cmd_note._cloud_backup_path()), "snapshot was discarded"


def test_cloud_backup_path_sits_beside_the_local_one(local_only):
    notes = cmd_note._get_notes_path()
    assert cmd_note._cloud_backup_path() == notes.replace(".jsonl", "") + ".cloud.bak"
    assert os.path.dirname(cmd_note._cloud_backup_path()) == os.path.dirname(notes)


def _stub_failing_push(monkeypatch, error="ConnectionError: down"):
    calls = []

    def _fake(note):
        calls.append(note)
        return error

    monkeypatch.setattr(cmd_note, "_push_note_to_cloud_or_error", _fake)
    return calls


def test_restore_does_not_count_a_failed_cloud_repost(fake_cloud_config, monkeypatch, capsys):
    _write_local(fake_cloud_config, MINE)
    _stub_cloud(monkeypatch, [MINE, PARENT])
    cmd_note.cmd_note_clear()
    capsys.readouterr()
    monkeypatch.setattr(cmd_note, "_fetch_cloud_notes", lambda pid: ([], ""))
    attempted = _stub_failing_push(monkeypatch)
    cmd_note.cmd_note_restore()
    out = capsys.readouterr()
    assert attempted, "restore never tried to re-post"
    assert "cloud 0 件" in out.out, (
        "a failed re-post was counted as restored: " + out.out)
    assert "cloud への再投稿に" in out.err, out.err


def test_restore_keeps_backup_after_a_failed_repost(fake_cloud_config, monkeypatch, capsys):
    _write_local(fake_cloud_config, MINE)
    _stub_cloud(monkeypatch, [MINE, PARENT])
    cmd_note.cmd_note_clear()
    capsys.readouterr()
    monkeypatch.setattr(cmd_note, "_fetch_cloud_notes", lambda pid: ([], ""))
    _stub_failing_push(monkeypatch)
    cmd_note.cmd_note_restore()
    capsys.readouterr()
    assert os.path.exists(cmd_note._cloud_backup_path())


def test_restore_partial_success_counts_only_what_landed(fake_cloud_config, monkeypatch, capsys):
    _write_local(fake_cloud_config)
    _stub_cloud(monkeypatch, [MINE, PARENT])
    cmd_note.cmd_note_clear()
    capsys.readouterr()
    monkeypatch.setattr(cmd_note, "_fetch_cloud_notes", lambda pid: ([], ""))

    def _half(note):
        return "" if note.get("text") == "mine" else "HTTPError: 500"

    monkeypatch.setattr(cmd_note, "_push_note_to_cloud_or_error", _half)
    cmd_note.cmd_note_restore()
    out = capsys.readouterr()
    assert "cloud 1 件" in out.out, out.out
    assert "1 件失敗" in out.err, out.err


def test_note_add_push_stays_silent_on_failure(fake_cloud_config, monkeypatch, capsys):
    monkeypatch.setattr(cmd_note, "_note_api_client",
                        lambda: (None, "ConnectionError: down"))
    monkeypatch.setenv("BEACON_NOTE_TEXT", "hello")
    cmd_note.cmd_note_add()
    out = capsys.readouterr()
    assert "ConnectionError" not in out.err, (
        "note add surfaced a push failure; it is best-effort by design: " + out.err)
    assert cmd_note._read_local_notes(cmd_note._get_notes_path()), "note not stored"


def test_refusal_sizes_the_shared_cloud_store(fake_cloud_config, monkeypatch, capsys):
    monkeypatch.delenv("BEACON_NOTE_CLEAR_YES", raising=False)
    _write_local(fake_cloud_config, MINE)
    _stub_cloud(monkeypatch, [MINE, PARENT])
    with pytest.raises(SystemExit):
        cmd_note.cmd_note_clear()
    err = capsys.readouterr().err
    assert "他セッション分 1 件" in err, err


def test_refusal_says_count_unknown_when_cloud_unreadable(fake_cloud_config, monkeypatch, capsys):
    monkeypatch.delenv("BEACON_NOTE_CLEAR_YES", raising=False)
    _write_local(fake_cloud_config, MINE)
    _stub_cloud(monkeypatch, [], error="ConnectionError: down")
    with pytest.raises(SystemExit):
        cmd_note.cmd_note_clear()
    err = capsys.readouterr().err
    assert "件数不明" in err, err


def test_one_api_client_factory_is_shared_by_all_three_legs(monkeypatch, fake_cloud_config):
    calls = []
    monkeypatch.setattr(cmd_note, "_note_api_client",
                        lambda: (calls.append("x"), (None, "stubbed"))[1])
    cmd_note._fetch_cloud_notes("proj-1")
    cmd_note._push_note_to_cloud_or_error({"ts": "t", "text": "x"})
    assert len(calls) == 2, (
        "a cloud leg bypassed the shared factory (re-introduced a copy)")
