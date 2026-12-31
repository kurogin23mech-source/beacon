from __future__ import annotations

import datetime
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

import cmd_note


def _iso(days_ago: float) -> str:
    ts = datetime.datetime.now().astimezone() - datetime.timedelta(days=days_ago)
    return ts.strftime("%Y-%m-%dT%H:%M:%S%z")


def _rows(n: int, days_ago: float):
    return [{"ts": _iso(days_ago), "text": "note %d" % i} for i in range(n)]


@pytest.fixture
def store(tmp_path, monkeypatch):
    beacon = tmp_path / ".beacon"
    beacon.mkdir()
    (beacon / "project.json").write_text('{"name":"t","milestones":[]}', encoding="utf-8")
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(beacon / "project.json"))
    monkeypatch.chdir(tmp_path)
    for var in ("BEACON_JSON", "BEACON_NOTE_LIST_ALL",
                "BEACON_NOTE_LIST_SINCE_DAYS", "BEACON_NOTE_LIST_LIMIT"):
        monkeypatch.delenv(var, raising=False)

    def _write(rows):
        (beacon / "session_notes.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
            encoding="utf-8")
    return _write


def test_fixture_format_matches_what_production_writes(store, monkeypatch, capsys):
    monkeypatch.setenv("BEACON_NOTE_TEXT", "produced by production")
    monkeypatch.setenv("BEACON_NOTE_CONTEXT", "")
    monkeypatch.setattr(cmd_note, "resolve_worked_target_ids", lambda *a, **k: [])
    monkeypatch.setattr(cmd_note, "load_project",
                        lambda *a, **k: {"name": "t", "milestones": []})
    cmd_note.cmd_note_add()
    capsys.readouterr()

    written = json.loads(
        (pathlib.Path.cwd() / ".beacon" / "session_notes.jsonl")
        .read_text(encoding="utf-8").strip().splitlines()[-1])
    produced = written["ts"]

    assert cmd_note._parse_note_ts(produced) is not None, (
        "本番が書いた ts を窓が解析できない: %r" % produced)
    assert produced[-5:].replace(":", "") == _iso(0)[-5:].replace(":", "")
    assert (":" in produced[-6:]) == (":" in _iso(0)[-6:]), (
        "fixture と本番でオフセットの綴りが違う: %r vs %r" % (_iso(0), produced))


def test_window_filters_a_note_written_by_production(store, monkeypatch, capsys):
    old = (datetime.datetime.now().astimezone()
           - datetime.timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%S%z")
    store([{"ts": old, "text": "ancient"}])
    monkeypatch.setenv("BEACON_JSON", "1")
    cmd_note.cmd_note_list()
    out = capsys.readouterr()
    assert json.loads(out.out.strip()) == []
    assert "他 1 件" in out.err


def test_default_window_is_bounded(monkeypatch):
    monkeypatch.delenv("BEACON_NOTE_LIST_ALL", raising=False)
    monkeypatch.delenv("BEACON_NOTE_LIST_SINCE_DAYS", raising=False)
    monkeypatch.delenv("BEACON_NOTE_LIST_LIMIT", raising=False)
    days, limit = cmd_note._list_window()
    assert days is not None and days > 0
    assert limit is not None and limit > 0


def test_all_disables_both_axes(monkeypatch):
    monkeypatch.setenv("BEACON_NOTE_LIST_ALL", "1")
    assert cmd_note._list_window() == (None, None)


def test_zero_disables_only_that_axis(monkeypatch):
    monkeypatch.delenv("BEACON_NOTE_LIST_ALL", raising=False)
    monkeypatch.setenv("BEACON_NOTE_LIST_SINCE_DAYS", "0")
    monkeypatch.setenv("BEACON_NOTE_LIST_LIMIT", "7")
    assert cmd_note._list_window() == (None, 7)


def test_garbage_values_fall_back_to_defaults(monkeypatch):
    monkeypatch.delenv("BEACON_NOTE_LIST_ALL", raising=False)
    monkeypatch.setenv("BEACON_NOTE_LIST_SINCE_DAYS", "three")
    monkeypatch.setenv("BEACON_NOTE_LIST_LIMIT", "")
    days, limit = cmd_note._list_window()
    assert days == cmd_note.DEFAULT_LIST_SINCE_DAYS
    assert limit == cmd_note.DEFAULT_LIST_LIMIT


def test_count_limit_keeps_the_newest(monkeypatch):
    notes = [{"ts": _iso(0.1), "text": "n%d" % i} for i in range(10)]
    shown, omitted = cmd_note._apply_list_window(notes, None, 3)
    assert [n["text"] for n in shown] == ["n7", "n8", "n9"]
    assert omitted == 7


def test_day_window_drops_older_notes():
    notes = _rows(2, days_ago=30) + _rows(3, days_ago=0.5)
    shown, omitted = cmd_note._apply_list_window(notes, 3, None)
    assert len(shown) == 3
    assert omitted == 2


def test_both_axes_apply_together():
    notes = _rows(5, days_ago=30) + _rows(10, days_ago=0.5)
    shown, omitted = cmd_note._apply_list_window(notes, 3, 4)
    assert len(shown) == 4
    assert omitted == 11


def test_undated_notes_are_kept_not_dropped():
    notes = [{"text": "no ts"}, {"ts": "garbage", "text": "bad ts"},
             {"ts": _iso(0.1), "text": "fresh"}]
    shown, omitted = cmd_note._apply_list_window(notes, 3, None)
    assert len(shown) == 3
    assert omitted == 0


def test_naive_timestamps_are_handled():
    naive = (datetime.datetime.utcnow() - datetime.timedelta(hours=1)).isoformat()
    shown, omitted = cmd_note._apply_list_window([{"ts": naive, "text": "x"}], 3, None)
    assert len(shown) == 1


def test_json_mode_is_capped_and_announces_the_shortfall(store, monkeypatch, capsys):
    store(_rows(50, days_ago=0.2))
    monkeypatch.setenv("BEACON_JSON", "1")
    monkeypatch.setenv("BEACON_NOTE_LIST_LIMIT", "5")
    cmd_note.cmd_note_list()
    out = capsys.readouterr()
    payload = json.loads(out.out.strip())
    assert len(payload) == 5
    assert "他 45 件" in out.err


def test_human_mode_announces_before_the_list(store, monkeypatch, capsys):
    store(_rows(30, days_ago=0.2))
    monkeypatch.setenv("BEACON_NOTE_LIST_LIMIT", "3")
    cmd_note.cmd_note_list()
    out = capsys.readouterr().out
    notice_at = out.index("他 27 件")
    first_note_at = out.index("note ")
    assert notice_at < first_note_at


def test_windowed_out_is_not_reported_as_empty(store, monkeypatch, capsys):
    store(_rows(4, days_ago=90))
    cmd_note.cmd_note_list()
    out = capsys.readouterr().out
    assert "メモなし" not in out
    assert "表示範囲内のメモはありません" in out
    assert "他 4 件" in out


def test_genuinely_empty_store_still_says_so(store, monkeypatch, capsys):
    store([])
    cmd_note.cmd_note_list()
    out = capsys.readouterr().out
    assert "メモなし" in out


def test_all_flag_returns_everything_with_no_notice(store, monkeypatch, capsys):
    store(_rows(40, days_ago=90))
    monkeypatch.setenv("BEACON_JSON", "1")
    monkeypatch.setenv("BEACON_NOTE_LIST_ALL", "1")
    cmd_note.cmd_note_list()
    out = capsys.readouterr()
    assert len(json.loads(out.out.strip())) == 40
    assert "省略" not in out.err
