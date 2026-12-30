from __future__ import annotations

import ast
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import textwrap

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
BIN = ROOT / "bin" / "beacon"
sys.path.insert(0, str(ROOT / "lib"))


def _checker():
    spec = importlib.util.spec_from_file_location(
        "print_before_save", ROOT / "scripts" / "check-print-before-save.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def project(tmp_path):
    beacon = tmp_path / ".beacon"
    beacon.mkdir()
    (beacon / "project.json").write_text(json.dumps({
        "name": "t",
        "milestones": [{
            "id": "ms-1", "title": "m", "status": "in_progress", "progress": 0,
            "entries": [{"id": "e-1", "type": "task", "status": "todo",
                         "description": "a task"}],
        }],
    }), encoding="utf-8")
    return tmp_path


def test_aborted_write_prints_no_success_line_and_exits_nonzero(project, monkeypatch, capsys):
    monkeypatch.chdir(project)
    import commands_shared
    import cmd_task
    from store_api import ConflictError

    class _Conflicting:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def save_project(self, data):
            raise ConflictError(
                "Cloud project changed since it was read — aborting to avoid "
                "overwriting another writer's changes. Re-run the command.")

    real_get_store = commands_shared.get_store
    monkeypatch.setattr(commands_shared, "get_store",
                        lambda *a, **k: _Conflicting(real_get_store(*a, **k)))
    monkeypatch.setenv("BEACON_ENTRY_ID", "e-1")
    monkeypatch.setenv("BEACON_REASON", "done for the test")

    with pytest.raises(SystemExit) as exc:
        cmd_task.cmd_task_done()
    out = capsys.readouterr()
    assert exc.value.code != 0, "an aborted write must exit non-zero"
    assert "Done:" not in out.out, (
        "stdout claimed completion for a write that was refused: " + repr(out.out))
    assert out.out.strip() == "", "nothing at all should reach stdout: " + repr(out.out)
    assert "aborting" in out.err, out.err


def test_successful_write_still_reports_completion(project, monkeypatch, capsys):
    monkeypatch.chdir(project)
    import cmd_task
    monkeypatch.setenv("BEACON_ENTRY_ID", "e-1")
    monkeypatch.setenv("BEACON_REASON", "done for the test")
    cmd_task.cmd_task_done()
    out = capsys.readouterr()
    assert "Done: [e-1]" in out.out, out.out
    data = json.loads((project / ".beacon" / "project.json").read_text(encoding="utf-8"))
    assert data["milestones"][0]["entries"][0]["status"] == "done"


def test_checker_is_clean_on_the_tree():
    mod = _checker()
    assert mod.collect() == [], mod.collect()


def test_checker_reports_the_original_task_done_ordering(tmp_path):
    mod = _checker()
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "cmd_x.py").write_text(textwrap.dedent('''
        def cmd_task_done():
            data = load_project()
            ms, entry = core.task_done(data, entry_id)
            print(f"Done: [{entry_id}] {entry['description']}")
            save_project(data)
    '''), encoding="utf-8")
    hits = mod.collect(lib)
    assert len(hits) == 1, hits
    assert hits[0][1] == "cmd_task_done"
    assert hits[0][3].startswith("Done:")


def test_checker_is_satisfied_once_the_print_moves_below_the_save(tmp_path):
    mod = _checker()
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "cmd_x.py").write_text(textwrap.dedent('''
        def cmd_task_done():
            data = load_project()
            ms, entry = core.task_done(data, entry_id)
            save_project(data)
            print(f"Done: [{entry_id}] {entry['description']}")
    '''), encoding="utf-8")
    assert mod.collect(lib) == []


MUST_REPORT = {
    "the historical bug: print then save":
        "def cmd_x():\n"
        "    print(f'Done: [{eid}]')\n"
        "    save_project(data)\n",
    "save in only one arm, print unconditional":
        "def cmd_x():\n"
        "    if needs_write:\n"
        "        save_project(data)\n"
        "    else:\n"
        "        pass\n"
        "    print(f'Done: [{eid}]')\n",
    "save in an if with no else":
        "def cmd_x():\n"
        "    if needs_write:\n"
        "        save_project(data)\n"
        "    print(f'Done: [{eid}]')\n",
    "try/except swallows the abort":
        "def cmd_x():\n"
        "    try:\n"
        "        save_project(data)\n"
        "    except ConflictError:\n"
        "        pass\n"
        "    print(f'Done: [{eid}]')\n",
    "save inside a loop (zero iterations is a real path)":
        "def cmd_x():\n"
        "    for item in items:\n"
        "        save_project(data)\n"
        "    print(f'Done: [{eid}]')\n",
    "the success line moved into a helper":
        "def _report_done(entry):\n"
        "    print(f'Done: {entry}')\n"
        "def cmd_x():\n"
        "    _report_done(entry)\n"
        "    save_project(data)\n",
    "defining a helper is not performing the write":
        "def cmd_x():\n"
        "    def _write():\n"
        "        save_project(data)\n"
        "    print(f'Done: [{eid}]')\n"
        "    _write()\n",
    "file=sys.stdout is stdout, not stderr":
        "def cmd_x():\n"
        "    print(f'Done: [{eid}]', file=sys.stdout)\n"
        "    save_project(data)\n",
    "file= an expression we cannot resolve stays in scope":
        "def cmd_x():\n"
        "    print(f'Done: [{eid}]', file=pick_stream())\n"
        "    save_project(data)\n",
}

MUST_STAY_QUIET = {
    "validation error returns before the save":
        "def cmd_x():\n"
        "    if not entry_id:\n"
        "        print('Error: entry id required')\n"
        "        sys.exit(1)\n"
        "    save_project(data)\n",
    "no-op notice returns before the save":
        "def cmd_x():\n"
        "    if already:\n"
        "        print('already adopted')\n"
        "        return\n"
        "    save_project(data)\n",
    "write, report, then a follow-on write":
        "def cmd_x():\n"
        "    save_project(data)\n"
        "    print(f'Renamed {a} to {b}')\n"
        "    if changed:\n"
        "        save_project(data)\n",
    "stderr warning is not a success claim":
        "def cmd_x():\n"
        "    print('Warning: odd state', file=sys.stderr)\n"
        "    save_project(data)\n",
    "print nested in a conditional is a maybe":
        "def cmd_x():\n"
        "    if verbose:\n"
        "        print('extra detail')\n"
        "    save_project(data)\n",
    "try saves and every handler saves too":
        "def cmd_x():\n"
        "    try:\n"
        "        save_project(data)\n"
        "    except ConflictError:\n"
        "        save_project(data)\n"
        "    print(f'Done: [{eid}]')\n",
    "finally always runs":
        "def cmd_x():\n"
        "    try:\n"
        "        work()\n"
        "    finally:\n"
        "        save_project(data)\n"
        "    print(f'Done: [{eid}]')\n",
    "both arms of the if save":
        "def cmd_x():\n"
        "    if cond:\n"
        "        save_project(data)\n"
        "    else:\n"
        "        save_project(data)\n"
        "    print(f'Done: [{eid}]')\n",
    "a with-block body always runs":
        "def cmd_x():\n"
        "    with lock():\n"
        "        save_project(data)\n"
        "    print(f'Done: [{eid}]')\n",
    "a verb that never writes makes no write claim":
        "def cmd_x():\n"
        "    print('listing')\n"
        "    print('more')\n",
    "print after a plain save":
        "def cmd_x():\n"
        "    save_project(data)\n"
        "    print(f'Done: [{eid}]')\n",
}


def _collect_src(tmp_path, src):
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "cmd_x.py").write_text(src, encoding="utf-8")
    return _checker().collect(lib)


@pytest.mark.parametrize("name", sorted(MUST_REPORT))
def test_checker_reports_every_unbacked_success_line(tmp_path, name):
    hits = _collect_src(tmp_path, MUST_REPORT[name])
    assert hits, "MISSED: " + name + " — the guard would wave this through"


@pytest.mark.parametrize("name", sorted(MUST_STAY_QUIET))
def test_checker_does_not_cry_wolf(tmp_path, name):
    hits = _collect_src(tmp_path, MUST_STAY_QUIET[name])
    assert hits == [], "FALSE POSITIVE: " + name + " -> " + repr(hits)


def test_scope_is_stated_in_the_success_message():
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check-print-before-save.py")],
        capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "lib/*.py" in r.stdout and "save_project()" in r.stdout, r.stdout
    assert "NOT checked" in r.stdout, r.stdout


def test_unparseable_file_is_reported_not_treated_as_clean(tmp_path):
    mod = _checker()
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "broken.py").write_text("def cmd_x(:\n", encoding="utf-8")
    hits = mod.collect(lib)
    assert hits and "parsed" in hits[0][3], hits


def test_task_done_prints_completion_after_the_save_in_both_paths():
    tree = ast.parse((ROOT / "lib" / "cmd_task.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "cmd_task_done")
    saves, claims = [], []
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", None)
            if name == "save_project":
                saves.append(node.lineno)
            elif name == "print" and not any(k.arg == "file" for k in node.keywords):
                a = node.args[0] if node.args else None
                text = ""
                if isinstance(a, ast.JoinedStr):
                    text = "".join(v.value for v in a.values
                                   if isinstance(v, ast.Constant) and isinstance(v.value, str))
                elif isinstance(a, ast.Constant):
                    text = str(a.value)
                if text.startswith(("Done:", "Merged PR")):
                    claims.append((text, node.lineno))
    assert len(saves) == 2, saves
    assert len(claims) == 2, claims
    for text, lineno in claims:
        assert any(s < lineno for s in saves), (
            f"{text!r} at line {lineno} is printed before any save: {saves}")

def test_no_stale_allow_entries_today():
    hits, stale = _checker().collect(with_stale=True)
    assert stale == [], (
        "ALLOW にもう何も免除していない行が残っています: " + repr(stale))
    assert hits == [], hits


def test_stale_check_reports_an_entry_that_matches_nothing(monkeypatch, tmp_path):
    mod = _checker()
    dummy = ("cmd_nonexistent.py", "cmd_never_defined", "Done: ")
    monkeypatch.setitem(mod.ALLOW, dummy, "a deliberately stale row")
    hits, stale = mod.collect(with_stale=True)
    assert any("cmd_never_defined" in row for row in stale), (
        "stale 行が報告されていません: " + repr(stale))


def test_stale_check_does_not_flag_an_entry_that_is_still_exempting(tmp_path):
    mod = _checker()
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "cmd_x.py").write_text(
        "def cmd_x():\n"
        "    print('Keepme: informational')\n"
        "    save_project(data)\n", encoding="utf-8")
    saved = dict(mod.ALLOW)
    mod.ALLOW.clear()
    mod.ALLOW[("cmd_x.py", "cmd_x", "Keepme:")] = "still exempting a real print"
    try:
        hits, stale = mod.collect(lib, with_stale=True)
    finally:
        mod.ALLOW.clear()
        mod.ALLOW.update(saved)
    assert hits == [], hits
    assert stale == [], "生きている行を stale と誤報告しました: " + repr(stale)


def test_main_exits_nonzero_on_a_stale_entry_alone(monkeypatch):
    mod = _checker()
    monkeypatch.setitem(mod.ALLOW,
                        ("cmd_nonexistent.py", "cmd_never_defined", "Done: "),
                        "a deliberately stale row")
    assert mod.main() == 1
