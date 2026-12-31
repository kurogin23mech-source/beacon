import datetime
import json
import os
import subprocess
import sys

import pytest

import cmd_retro
import core

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(REPO, rel), encoding="utf-8") as f:
        return f.read()


TODAY = datetime.date.today()
YESTERDAY = TODAY - datetime.timedelta(days=1)
WINDOW = (YESTERDAY.isoformat(), TODAY.isoformat())

ENTRY_END_OF_WINDOW = {
    "id": "e-9", "type": "commit", "description": "shipped", "status": "",
    "created_at": TODAY.isoformat() + "T08:00:00Z",
}
ENTRY_UNDATED = {"id": "e-8", "type": "task", "description": "no stamp",
                 "status": "todo", "created_at": ""}
ENTRY_LONG_BEFORE = {"id": "e-7", "type": "task", "description": "long before",
                     "status": "todo",
                     "created_at": (TODAY - datetime.timedelta(days=180))
                     .isoformat() + "T10:00:00Z"}


def _project():
    return {
        "name": "T",
        "profession": "dev",
        "milestones": [{
            "id": "ms-1", "title": "m", "status": "in_progress", "progress": 1,
            "entries": [dict(ENTRY_END_OF_WINDOW), dict(ENTRY_UNDATED),
                        dict(ENTRY_LONG_BEFORE)],
        }],
        "deployments": [{
            "id": "e-50", "type": "minor",
            "date": TODAY.isoformat() + "T09:00:00Z",
            "milestones": ["ms-1"], "target_ids": ["ms-1"],
            "newly_completed_ms": [], "description": "ship",
        }],
    }


def _prepare(monkeypatch, capsys, since, until):
    monkeypatch.setattr(cmd_retro, "load_project", _project)
    monkeypatch.setattr(cmd_retro, "_load_local_documents", lambda: [])
    monkeypatch.setenv("BEACON_SINCE", since)
    monkeypatch.setenv("BEACON_UNTIL", until)
    monkeypatch.delenv("BEACON_RETRO_CATCH_UP", raising=False)
    cmd_retro.cmd_retro_prepare()
    return json.loads(capsys.readouterr().out)


def _entry_ids(payload):
    return [e["id"] for m in payload["milestones"] for e in m["entries"]]


@pytest.mark.parametrize("bad", ["yesterdayy", "last fortnight", "0d", "--until"])
def test_an_unreadable_period_exits_nonzero_instead_of_an_empty_week(
        bad, monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc:
        _prepare(monkeypatch, capsys, bad, WINDOW[1])
    assert exc.value.code == 1

    out = capsys.readouterr()
    assert out.out.strip() == "", \
        "a refused period must print no payload at all — a partial JSON body " \
        "beside a nonzero exit invites a caller to parse it anyway"
    assert "--since" in out.err, "the message must name the flag at fault"
    assert bad in out.err, "the message must quote back what was rejected"


def test_the_refusal_teaches_the_vocabulary_it_wants(monkeypatch, capsys):
    with pytest.raises(SystemExit):
        _prepare(monkeypatch, capsys, "lastweek", WINDOW[1])
    err = capsys.readouterr().err
    for form in ("yesterday", "last-week", "YYYY-MM-DD"):
        assert form in err, f"{form!r} is accepted but the refusal never says so"


def test_an_inverted_window_is_refused_in_this_verb_s_own_flag_names(
        monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc:
        _prepare(monkeypatch, capsys, WINDOW[1], WINDOW[0])
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "--since" in err and "--until" in err
    assert "--from" not in err


@pytest.mark.parametrize("since", ["yesterday", "this-week", "2d", "this-month",
                                   WINDOW[0]])
def test_retro_reads_the_same_period_words_as_recap(since, monkeypatch, capsys):
    out = _prepare(monkeypatch, capsys, since, "today")
    assert out["period"]["since"] <= TODAY.isoformat()
    assert out["period"]["until"] == WINDOW[1]
    assert out["period"]["received"] == {"since": since, "until": "today"}
    assert ENTRY_END_OF_WINDOW["id"] in _entry_ids(out), \
        f"--since {since} resolved to {out['period']['since']}.." \
        f"{out['period']['until']} but lost the entry stamped inside it"


def test_the_resolved_window_is_not_the_echo_of_what_was_typed(monkeypatch,
                                                               capsys):
    out = _prepare(monkeypatch, capsys, "yesterday", "today")
    assert out["period"]["since"] == WINDOW[0]
    assert out["period"]["until"] == WINDOW[1]
    assert out["period"]["received"]["since"] == "yesterday"


def test_every_facet_of_one_payload_sees_the_same_record(monkeypatch, capsys):
    out = _prepare(monkeypatch, capsys, *WINDOW)
    narrative = _entry_ids(out)
    assert narrative == [ENTRY_END_OF_WINDOW["id"]], \
        "the weekly narrative lost the commit stamped during the final day"
    assert [d["id"] for d in out["deploys"]] == ["e-50"]
    assert out["source_breakdown"].get("human") == \
        len(narrative) + len(out["deploys"])


def test_a_full_timestamp_on_the_final_day_is_inside_the_window():
    got = core.collect_retro_entries([dict(ENTRY_END_OF_WINDOW)], *WINDOW)
    assert [e["id"] for e in got] == [ENTRY_END_OF_WINDOW["id"]]


def test_a_period_nothing_falls_into_really_returns_nothing():
    entries = [dict(ENTRY_END_OF_WINDOW), dict(ENTRY_LONG_BEFORE),
               dict(ENTRY_UNDATED)]
    assert core.collect_retro_entries(entries, "2020-01-01", "2020-01-02") == []


def test_undated_entries_are_excluded_and_reported(monkeypatch, capsys):
    out = _prepare(monkeypatch, capsys, *WINDOW)
    assert ENTRY_UNDATED["id"] not in _entry_ids(out), \
        "an undated entry cannot be inside a window"
    assert out["undated"]["excluded"] == 1
    assert out["undated"]["by_type"] == {"task": 1}


def test_a_deploy_with_no_date_is_counted_too(monkeypatch, capsys):
    project = _project()
    project["deployments"].append({
        "id": "e-51", "type": "minor", "date": "",
        "milestones": [], "target_ids": [], "newly_completed_ms": [],
        "description": "no stamp",
    })
    monkeypatch.setattr(cmd_retro, "load_project", lambda: project)
    monkeypatch.setattr(cmd_retro, "_load_local_documents", lambda: [])
    monkeypatch.setenv("BEACON_SINCE", WINDOW[0])
    monkeypatch.setenv("BEACON_UNTIL", WINDOW[1])
    monkeypatch.delenv("BEACON_RETRO_CATCH_UP", raising=False)
    cmd_retro.cmd_retro_prepare()
    out = json.loads(capsys.readouterr().out)

    assert [d["id"] for d in out["deploys"]] == ["e-50"], \
        "a deploy with no stamp cannot be inside a window"
    assert out["undated"]["by_type"] == {"task": 1, "deploy": 1}
    assert out["undated"]["excluded"] == 2


def test_an_undated_record_is_in_window_when_no_period_was_asked(monkeypatch,
                                                                 capsys):
    out = _prepare(monkeypatch, capsys, "", "")
    assert ENTRY_UNDATED["id"] in _entry_ids(out)
    assert out["undated"] == {"excluded": 0, "by_type": {}}


def test_neither_front_interprets_the_period_itself():
    bash = _read("bin/lib/cmd_retro.sh")
    assert 'BEACON_SINCE="$since" BEACON_UNTIL="$until"' in bash, \
        "bash must pass --since / --until through as given"
    assert '--since) since="${2:-}"' in bash, \
        "bash must store --since verbatim, not reshape it"

    py = _read("beacon_cli/dispatch.py")
    arm = py[py.index("def _handle_retro("):py.index("def _compute_default_since(")]
    assert "if not since:\n        since = _compute_default_since()" in arm, \
        "the Python front may only default an ABSENT --since"

    import ast
    tree = ast.parse(py)
    handler = next(n for n in ast.walk(tree)
                   if isinstance(n, ast.FunctionDef) and n.name == "_handle_retro")
    called = {
        (node.func.attr if isinstance(node.func, ast.Attribute)
         else getattr(node.func, "id", ""))
        for node in ast.walk(handler) if isinstance(node, ast.Call)
    }
    assert "parse_since" not in called, \
        "the Python front must not parse a period itself — commands.py does"
    imported = {alias.name for node in ast.walk(handler)
                if isinstance(node, (ast.Import, ast.ImportFrom))
                for alias in node.names}
    assert "date_window" not in imported, \
        "the front reaching for the period module is how a second resolution " \
        "point starts; it passes the spec on instead"


@pytest.mark.parametrize("spec", ["3d", "2w", "6h", "2m"])
def test_until_refuses_a_length_of_time_instead_of_meaning_today(
        spec, monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc:
        _prepare(monkeypatch, capsys, "7d", spec)
    assert exc.value.code == 1
    out = capsys.readouterr()
    assert out.out.strip() == ""
    assert "--until" in out.err and spec in out.err
    assert "--since" in out.err, \
        "the refusal must say where a span DOES belong, not just say no"


@pytest.mark.parametrize("spec", ["today", "yesterday", "last-week"])
def test_until_still_takes_a_point_in_time(spec, monkeypatch, capsys):
    out = _prepare(monkeypatch, capsys, "2026-01-01", spec)
    assert out["period"]["until"]
    assert out["period"]["received"]["until"] == spec


@pytest.mark.parametrize("bad", ["2026-13-01", "2026-02-30", "2026-00-00"])
def test_a_date_shaped_string_that_is_not_a_date_is_refused(bad, monkeypatch,
                                                            capsys):
    with pytest.raises(SystemExit) as exc:
        _prepare(monkeypatch, capsys, bad, "today")
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "calendar date" in err, \
        f"the message must say {bad!r} is not a real date, not blame ordering"
    assert "is after" not in err, \
        "an impossible date must not be reported as an inverted range"


def test_the_undated_block_is_rendered_by_the_shared_renderer():
    import date_window as dw
    assert dw.undated_block({"task": 2, "commit": 1}) == {
        "excluded": 3, "by_type": {"commit": 1, "task": 2}}
    assert dw.undated_block({}) == {"excluded": 0, "by_type": {}}


def test_the_retro_stamp_set_is_named_not_an_inline_chain():
    import date_window as dw
    assert dw.RETRO_ENTRY_STAMPS == ("created_at", "date")
    assert "pushed_at" in dw.CREATION_STAMPS
    assert "pushed_at" not in dw.RETRO_ENTRY_STAMPS

    walked = core.collect_retro_entries(
        [{"id": "e-p", "type": "push", "status": "",
          "pushed_at": TODAY.isoformat() + "T08:00:00Z"}], *WINDOW)
    assert walked == [], \
        "a push stamp must not enter the narrative — that is the push facet"


def test_the_retro_walker_reads_the_declared_stamp_set():
    import ast
    src = _read("lib/core.py")
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef)
              and n.name == "collect_retro_entries")

    names = {node.attr for node in ast.walk(fn)
             if isinstance(node, ast.Attribute)}
    assert "RETRO_ENTRY_STAMPS" in names, \
        "collect_retro_entries must read date_window.RETRO_ENTRY_STAMPS"

    inline = [node for node in ast.walk(fn)
              if isinstance(node, ast.Call)
              and isinstance(node.func, ast.Attribute)
              and node.func.attr == "get"
              and node.args
              and isinstance(node.args[0], ast.Constant)
              and node.args[0].value in ("created_at", "date", "pushed_at")]
    assert not inline, \
        ("the stamp field names are spelled inline again "
         f"({[n.args[0].value for n in inline]}) — the declaration in "
         "date_window is then not the only place they live")


def test_an_explicit_range_bound_that_is_not_a_date_is_refused():
    import date_window as dw
    msg = dw.validate_range("2026-13-01", "2026-10-20")
    assert "calendar date" in msg, msg
    assert "is after" not in msg, \
        "an impossible date must not be reported as an inverted range"
    assert "calendar date" in dw.validate_range("2026-01-01", "2026-02-30")
    assert "is after" in dw.validate_range("2026-10-20", "2026-10-19")
    assert dw.validate_range("2026-10-19", "2026-10-20") == ""


def test_both_help_surfaces_list_the_same_period_vocabulary():
    import commands
    import date_window as dw
    entry = next(r for r in commands._help_registry()
                 if r["command"] == "beacon retro")
    for form in dw.SINCE_FORMS:
        assert form in entry["description"], \
            f"the registry help omits the accepted form {form!r}"

    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    import beacon_cli.dispatch as dispatch
    assert tuple(dispatch._since_forms()) == tuple(dw.SINCE_FORMS), \
        "the Python front's help must come from the same declaration"


def test_the_help_registry_documents_the_flags_and_their_period():
    import commands
    entry = next(r for r in commands._help_registry()
                 if r["command"] == "beacon retro")
    assert {"--since <period>", "--until <period>"} <= set(entry["flags"])
    assert "--until" in entry["description"], \
        "the description must say what each end means, not just name the flags"


def test_an_explicit_until_still_wins_over_the_range():
    since, until = cmd_retro._resolve_window("2026-11-01..2026-11-05", "2026-11-30")
    assert (since, until) == ("2026-11-01", "2026-11-30")


def test_two_plain_dates_are_used_as_given():
    assert cmd_retro._resolve_window("2026-11-01", "2026-11-05") == ("2026-11-01", "2026-11-05")


@pytest.mark.parametrize("spec", ["today", "yesterday", "this-week", "last-week", "this-month",
                                  "3d", "2w", "2026-11-01..2026-11-05"])
def test_without_until_a_period_ends_where_recap_ends_it(spec):
    import date_window as _dw
    assert cmd_retro._resolve_window(spec, "") == _dw.parse_since(spec)


@pytest.mark.parametrize("today,since,until", [
    ("2026-11-04", "2026-11-02", "2026-11-04"),
    ("2026-11-09", "2026-11-02", "2026-11-08"),
    ("2026-11-09", "2026-11-09", "2026-11-09"),
])
def test_without_until_a_single_date_runs_to_the_end_of_the_retro_week(
        today, since, until, monkeypatch):
    import datetime

    class _Date(datetime.date):
        @classmethod
        def today(cls):
            return cls.fromisoformat(today)

    monkeypatch.setattr(cmd_retro.datetime, "date", _Date)
    assert cmd_retro._resolve_window(since, "") == (since, until)


@pytest.mark.parametrize("no_bash", ["", "1"])
def test_both_fronts_carry_the_end_the_person_typed(no_bash, tmp_path):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(
        json.dumps({"name": "t", "milestones": []}), encoding="utf-8")
    env = {**os.environ, "BEACON_PROJECT_FILE": str(tmp_path / ".beacon" / "project.json"),
           "BEACON_NO_BASH": no_bash, "PYTHONPATH": REPO}
    front = ([sys.executable, "-m", "beacon_cli.main"] if no_bash
             else ["bash", os.path.join(REPO, "bin", "beacon")])

    def period(*flags):
        done = subprocess.run([*front, "retro", "--prepare", *flags], cwd=tmp_path, env=env,
                              capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        got = json.loads(done.stdout[done.stdout.index("{"):])["period"]
        return got["since"], got["until"]

    spec = "2026-11-01..2026-11-05"
    assert period("--since", spec) == ("2026-11-01", "2026-11-05")
    assert period("--since", spec, "--until", "2026-11-30") == ("2026-11-01", "2026-11-30")
