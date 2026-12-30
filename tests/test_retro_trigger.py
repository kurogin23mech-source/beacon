from __future__ import annotations

import datetime
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

_LIB = os.path.join(os.path.dirname(__file__), "..", "lib")
sys.path.insert(0, _LIB)


@pytest.fixture
def project_with_retro(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        beacon_dir = Path(tmp) / ".beacon"
        beacon_dir.mkdir()
        (beacon_dir / "retro").mkdir()
        (beacon_dir / "triggers").mkdir()
        project_file = beacon_dir / "project.json"
        project_file.write_text(
            json.dumps({"name": "test", "milestones": [], "summary": "",
                        "retro_day": "friday"}),
            encoding="utf-8",
        )
        monkeypatch.setenv("BEACON_PROJECT_FILE", str(project_file))
        monkeypatch.delenv("BEACON_CLOUD", raising=False)
        monkeypatch.setenv("BEACON_OPERATIONS_BACKEND", "local")
        if "firestore_client" in sys.modules:
            monkeypatch.delitem(sys.modules, "firestore_client")
        yield Path(tmp)


def _set_today(monkeypatch, year: int, month: int, day: int):
    real_date = datetime.date
    fixed = real_date(year, month, day)

    class _FrozenDate(real_date):
        @classmethod
        def today(cls):
            return fixed

    monkeypatch.setattr(datetime, "date", _FrozenDate)


def _read_trigger(project_dir: Path) -> dict | None:
    p = project_dir / ".beacon" / "triggers" / "retro.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def test_no_trigger_before_any_retro_day_with_reviewed_marker(project_with_retro, monkeypatch):
    import commands
    reviewed_path = project_with_retro / ".beacon" / "retro" / ".reviewed"
    reviewed_path.write_text("2026-W21\n", encoding="utf-8")

    _set_today(monkeypatch, 2026, 5, 26)
    commands._auto_fire_retro_trigger()
    assert _read_trigger(project_with_retro) is None


def test_trigger_fires_mid_week_for_unreviewed_prior_slot(project_with_retro, monkeypatch):
    import commands
    _set_today(monkeypatch, 2026, 5, 26)
    commands._auto_fire_retro_trigger()
    t = _read_trigger(project_with_retro)
    assert t is not None
    assert t["current_slot"] == "2026-W21"


def test_trigger_fires_on_retro_day(project_with_retro, monkeypatch):
    import commands
    _set_today(monkeypatch, 2026, 5, 29)
    commands._auto_fire_retro_trigger()
    t = _read_trigger(project_with_retro)
    assert t is not None
    assert t["kind"] == "retro-due"
    assert t["current_slot"] == "2026-W22"
    assert t["overdue_slots"] == ["2026-W22"]


def test_trigger_persists_into_next_day(project_with_retro, monkeypatch):
    import commands
    _set_today(monkeypatch, 2026, 5, 29)
    commands._auto_fire_retro_trigger()
    assert _read_trigger(project_with_retro) is not None

    _set_today(monkeypatch, 2026, 5, 30)
    commands._cleanup_stale_triggers()
    commands._auto_fire_retro_trigger()
    t = _read_trigger(project_with_retro)
    assert t is not None
    assert t["current_slot"] == "2026-W22"


def test_trigger_persists_into_next_week_with_overdue_list(project_with_retro, monkeypatch):
    import commands
    reviewed_path = project_with_retro / ".beacon" / "retro" / ".reviewed"
    reviewed_path.write_text("2026-W21\n", encoding="utf-8")

    _set_today(monkeypatch, 2026, 5, 29)
    commands._auto_fire_retro_trigger()
    t1 = _read_trigger(project_with_retro)
    assert t1["current_slot"] == "2026-W22"
    assert t1["overdue_slots"] == ["2026-W22"]

    _set_today(monkeypatch, 2026, 6, 5)
    commands._cleanup_stale_triggers()
    commands._auto_fire_retro_trigger()
    t = _read_trigger(project_with_retro)
    assert t is not None
    assert t["current_slot"] == "2026-W23"
    assert "2026-W22" in t["overdue_slots"]
    assert "2026-W23" in t["overdue_slots"]


def test_trigger_disappears_after_retro_done(project_with_retro, monkeypatch):
    import commands
    _set_today(monkeypatch, 2026, 5, 29)
    commands._auto_fire_retro_trigger()
    assert _read_trigger(project_with_retro) is not None

    reviewed_path = project_with_retro / ".beacon" / "retro" / ".reviewed"
    reviewed_path.write_text("2026-W22\n", encoding="utf-8")
    trigger_path = project_with_retro / ".beacon" / "triggers" / "retro.json"
    trigger_path.unlink()

    commands._auto_fire_retro_trigger()
    assert _read_trigger(project_with_retro) is None


def test_created_at_preserved_across_daily_refresh(project_with_retro, monkeypatch):
    import commands
    _set_today(monkeypatch, 2026, 5, 29)
    commands._auto_fire_retro_trigger()
    t1 = _read_trigger(project_with_retro)
    assert t1["created_at"] == "2026-05-29"

    _set_today(monkeypatch, 2026, 5, 30)
    commands._auto_fire_retro_trigger()
    t2 = _read_trigger(project_with_retro)
    assert t2["created_at"] == "2026-05-29"
    assert t2["refreshed_at"] == "2026-05-30"


def test_default_since_uses_next_monday_after_last_reviewed_week(
    project_with_retro, monkeypatch, capsys
):
    import commands
    reviewed_path = project_with_retro / ".beacon" / "retro" / ".reviewed"
    reviewed_path.write_text("2026-W21\n", encoding="utf-8")

    _set_today(monkeypatch, 2026, 5, 26)
    commands.cmd_retro_default_since()
    out = capsys.readouterr().out.strip()
    assert out == "2026-05-25", out


def test_default_since_falls_back_to_retro_day_anchor_without_marker(
    project_with_retro, monkeypatch, capsys
):
    import commands
    _set_today(monkeypatch, 2026, 5, 26)
    commands.cmd_retro_default_since()
    out = capsys.readouterr().out.strip()
    assert out == "2026-05-16", out


def test_default_since_delayed_two_weeks_covers_both(
    project_with_retro, monkeypatch, capsys
):
    import commands
    reviewed_path = project_with_retro / ".beacon" / "retro" / ".reviewed"
    reviewed_path.write_text("2026-W20\n", encoding="utf-8")
    _set_today(monkeypatch, 2026, 5, 26)
    commands.cmd_retro_default_since()
    out = capsys.readouterr().out.strip()
    assert out == "2026-05-18", out


def test_retro_save_writes_local_file_in_local_mode(
    project_with_retro, monkeypatch, capsys
):
    import commands
    monkeypatch.setenv("BEACON_RETRO_WEEK", "2026-W23")
    monkeypatch.setenv("BEACON_CONTENT", "# W23 retro\nhello")
    commands.cmd_retro_save()
    fpath = project_with_retro / ".beacon" / "retro" / "2026-W23.md"
    assert fpath.exists()
    assert fpath.read_text(encoding="utf-8") == "# W23 retro\nhello"
    out = capsys.readouterr().out
    assert "2026-W23" in out


def test_retro_save_rejects_bad_week_format(
    project_with_retro, monkeypatch, capsys
):
    import commands
    monkeypatch.setenv("BEACON_RETRO_WEEK", "not-a-week")
    monkeypatch.setenv("BEACON_CONTENT", "x")
    with pytest.raises(SystemExit) as exc:
        commands.cmd_retro_save()
    assert exc.value.code == 1
    err = capsys.readouterr().out
    assert "YYYY-WNN" in err


def test_retro_save_requires_content(project_with_retro, monkeypatch, capsys):
    import commands
    monkeypatch.setenv("BEACON_RETRO_WEEK", "2026-W23")
    monkeypatch.setenv("BEACON_CONTENT", "")
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    with pytest.raises(SystemExit) as exc:
        commands.cmd_retro_save()
    assert exc.value.code == 1
    err = capsys.readouterr().out
    assert "content required" in err
