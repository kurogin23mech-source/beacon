from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

import commands_shared


def test_budget_path_honours_the_override(tmp_path, monkeypatch):
    target = tmp_path / "elsewhere" / "bus-budget.json"
    monkeypatch.setenv("BEACON_BUS_BUDGET_PATH", str(target))
    assert commands_shared._get_bus_budget_path() == str(target)


def test_budget_path_falls_back_to_the_project_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("BEACON_BUS_BUDGET_PATH", raising=False)
    proj = tmp_path / ".beacon" / "project.json"
    proj.parent.mkdir(parents=True)
    proj.write_text(json.dumps({"name": "t", "milestones": []}), encoding="utf-8")
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(proj))
    assert commands_shared._get_bus_budget_path() == str(
        tmp_path / ".beacon" / "bus-budget.json")


def test_isolating_the_project_root_moves_the_budget_with_it(tmp_path, monkeypatch):
    monkeypatch.delenv("BEACON_BUS_BUDGET_PATH", raising=False)
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir(parents=True)
    (beacon_dir / "project.json").write_text(
        json.dumps({"name": "t", "milestones": []}), encoding="utf-8")
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(beacon_dir / "project.json"))
    commands_shared._write_bus_budget({"total": 1, "used": 0, "channels": []})
    assert (beacon_dir / "bus-budget.json").exists()
    assert not (ROOT / ".beacon" / "bus-budget.json").exists()


def test_granting_budget_does_not_touch_the_repo(tmp_path, monkeypatch):
    monkeypatch.setenv("BEACON_BUS_BUDGET_PATH", str(tmp_path / "bus-budget.json"))
    repo_budget = ROOT / ".beacon" / "bus-budget.json"
    existed = repo_budget.exists()
    commands_shared._write_bus_budget(
        {"total": 20, "used": 0, "channels": [], "trek_id": "tk-fake01"})
    assert commands_shared._read_bus_budget()["trek_id"] == "tk-fake01"
    assert repo_budget.exists() is existed, (
        "writing a budget reached the repository's own .beacon/")


def test_two_consecutive_runs_see_the_same_budget():
    code = (
        "import sys; sys.path.insert(0, %r)\n" % str(ROOT / "lib")
        + "import commands_shared as cs\n"
        "print('BEFORE' if cs._read_bus_budget() is None else 'INHERITED')\n"
        "cs._write_bus_budget({'total': 20, 'used': 0, 'channels': []})\n"
    )
    env = {**os.environ, "BEACON_TEST_MODE": "1"}
    seen = []
    for _ in range(2):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            env["BEACON_BUS_BUDGET_PATH"] = os.path.join(d, "bus-budget.json")
            r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                               text=True, env=env, cwd=str(ROOT))
            seen.append(r.stdout.strip())
    assert seen == ["BEFORE", "BEFORE"], (
        "the second run inherited the first run's budget: " + repr(seen))


class _ProbeIn_tests:
    def __init__(self, body: str, name: str):
        self.path = ROOT / "tests" / name
        self.body = body

    def __enter__(self) -> Path:
        self.path.write_text(self.body, encoding="utf-8")
        return self.path

    def __exit__(self, *exc):
        if self.path.exists():
            self.path.unlink()
        return False


def _run_one(body: str, name: str, watch_dir: Path) -> subprocess.CompletedProcess:
    with _ProbeIn_tests(body, name) as t:
        return subprocess.run(
            [sys.executable, "-m", "pytest", str(t), "-q", "-p", "no:cacheprovider"],
            capture_output=True, text=True, cwd=str(ROOT),
            env={**os.environ,
                 "BEACON_TEST_REPO_BEACON_DIR": str(watch_dir),
                 "PYTHONPATH": os.pathsep.join(
                     [str(ROOT / "lib"), str(ROOT / "tests")])})


def test_the_leak_guard_fires_and_names_the_file(tmp_path):
    watch = tmp_path / "watched"
    watch.mkdir()
    body = (
        "import os\n"
        f"WATCH = {str(watch)!r}\n"
        "def test_leaks():\n"
        "    open(os.path.join(WATCH, 'e6621-probe.json'), 'w').write('{}')\n"
    )
    r = _run_one(body, "test_e6621_probe_leak.py", watch)
    assert r.returncode != 0, (
        "the leak guard did not fail the test that wrote the watched dir:\n"
        + r.stdout + r.stderr)
    assert "e6621-probe.json" in (r.stdout + r.stderr), (
        "the guard fired but did not name the file:\n" + r.stdout + r.stderr)
    assert not (ROOT / ".beacon" / "e6621-probe.json").exists(), (
        "verifying the guard must not write the real repository")


def test_the_leak_guard_does_not_cry_wolf(tmp_path):
    body = (
        "def test_clean(tmp_path):\n"
        "    (tmp_path / 'x.json').write_text('{}')\n"
    )
    watch = tmp_path / "watched"
    watch.mkdir()
    r = _run_one(body, "test_e6621_probe_clean.py", watch)
    assert r.returncode == 0, (
        "the guard failed a test that stayed inside tmp_path:\n"
        + r.stdout + r.stderr)


def test_the_opt_out_marker_is_registered():
    r = subprocess.run([sys.executable, "-m", "pytest", "--markers"],
                       capture_output=True, text=True, cwd=str(ROOT))
    assert "allow_repo_beacon_write" in r.stdout, r.stdout[-600:]


def test_the_exclusion_set_is_exact_names_not_prefixes():
    import conftest
    for name in conftest._NOT_THE_TESTS_FAULT:
        assert not "bus-budget.json".startswith(name), name
        assert not name.endswith("*"), (
            "the exclusion set must hold exact entry names, not patterns: " + name)


def test_the_guard_works_when_the_directory_does_not_exist_yet(tmp_path):
    watch = tmp_path / "not-created-yet"
    body = (
        "import os\n"
        f"WATCH = {str(watch)!r}\n"
        "def test_creates_the_dir_then_leaks():\n"
        "    os.makedirs(WATCH, exist_ok=True)\n"
        "    open(os.path.join(WATCH, 'from-scratch.json'), 'w').write('{}')\n"
    )
    r = _run_one(body, "test_e6621_probe_absent_dir.py", watch)
    assert r.returncode != 0, (
        "the guard skipped the check because the directory did not exist yet — "
        "that is CI's condition:\n" + r.stdout + r.stderr)
    assert "from-scratch.json" in (r.stdout + r.stderr), r.stdout + r.stderr


def test_the_guard_sees_writes_into_existing_subdirectories(tmp_path):
    watch = tmp_path / "watched"
    (watch / "documents").mkdir(parents=True)
    (watch / "documents" / "pre-existing.json").write_text("{}", encoding="utf-8")
    body = (
        "import os\n"
        f"WATCH = {str(watch)!r}\n"
        "def test_leaks_into_a_subdir():\n"
        "    open(os.path.join(WATCH, 'documents', 'nested-leak.json'), 'w').write('{}')\n"
    )
    r = _run_one(body, "test_e6621_probe_nested.py", watch)
    assert r.returncode != 0, (
        "a write into an existing subdirectory went unreported:\n"
        + r.stdout + r.stderr)
    assert "nested-leak.json" in (r.stdout + r.stderr), r.stdout + r.stderr


def test_pruned_directories_are_not_walked_but_still_excluded(tmp_path):
    import conftest
    watch = tmp_path / "watched"
    (watch / "triggers").mkdir(parents=True)
    before = conftest._snapshot_beacon_dir(str(watch))
    (watch / "triggers" / "fired.json").write_text("{}", encoding="utf-8")
    assert conftest._snapshot_beacon_dir(str(watch)) == before, (
        "a file under an excluded directory changed the snapshot")


def test_the_refusal_names_only_things_that_exist():
    src = (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    fn = src.split("def _fail_on_repo_beacon_write", 1)[1].split("\n@pytest.fixture", 1)[0]
    message = fn.split("raise AssertionError(", 1)[1]
    offered = set(re.findall(r"\b(BEACON_[A-Z_]+|_isolate_[a-z_]+)\b", message))
    assert offered, "the refusal offers no concrete handle at all"
    haystack = []
    for sub in ("tests", "lib"):
        for path in sorted((ROOT / sub).rglob("*.py")):
            if path.name == "conftest.py" or path.name == Path(__file__).name:
                continue
            haystack.append(path.read_text(encoding="utf-8", errors="ignore"))
    repo_text = "\n".join(haystack)
    missing = sorted(n for n in offered if n not in repo_text)
    assert not missing, (
        "the refusal points at {0}, which a reader cannot find anywhere in "
        "tests/ or lib/ — following the instructions leads nowhere. (This is what "
        "happened with _isolate_bus_budget, a fixture deleted during the "
        "redesign.)".format(", ".join(missing)))


def test_a_misspelled_opt_out_marker_cannot_be_silent():
    body = (
        "import pytest\n"
        "@pytest.mark.allow_repo_beacon_writes\n"
        "def test_typo():\n"
        "    pass\n"
    )
    r = _run_one(body, "test_e6621_probe_typo.py", ROOT / ".beacon")
    assert r.returncode != 0, (
        "a misspelled marker was accepted — the typo would read as an opt-out "
        "while doing nothing:\n" + r.stdout + r.stderr)
    assert "allow_repo_beacon_writes" in (r.stdout + r.stderr), r.stdout + r.stderr


def test_known_leaks_are_recorded_not_hidden():
    import conftest
    assert conftest.KNOWN_LEAKS, "an empty list means the gate is fully closed"
    src = (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    block = src.split("KNOWN_LEAKS = frozenset({", 1)[1].split("})", 1)[0]
    for name in conftest.KNOWN_LEAKS:
        assert name in block, name
    assert "e-6833" in src, "the debt must point at the task that burns it down"


def test_a_new_kind_of_leak_still_fails(tmp_path):
    watch = tmp_path / "watched"
    watch.mkdir()
    body = (
        "import os\n"
        f"WATCH = {str(watch)!r}\n"
        "def test_new_kind():\n"
        "    open(os.path.join(WATCH, 'brand-new-leak.json'), 'w').write('{}')\n"
    )
    r = _run_one(body, "test_e6621_probe_newkind.py", watch)
    assert r.returncode != 0, (
        "a leak of an unlisted kind was not reported:\n" + r.stdout + r.stderr)
    assert "brand-new-leak.json" in (r.stdout + r.stderr), r.stdout + r.stderr


def test_a_known_leak_does_not_fail(tmp_path):
    watch = tmp_path / "watched"
    watch.mkdir()
    body = (
        "import os\n"
        f"WATCH = {str(watch)!r}\n"
        "def test_known_kind():\n"
        "    open(os.path.join(WATCH, 'session.json'), 'w').write('{}')\n"
    )
    r = _run_one(body, "test_e6621_probe_knownkind.py", watch)
    assert r.returncode == 0, (
        "a recorded leak failed the suite — CI would stay red:\n"
        + r.stdout + r.stderr)


def test_a_file_gone_by_report_time_is_not_reported(tmp_path):
    import conftest
    watch = tmp_path / "watched"
    watch.mkdir()
    (watch / "stays.json").write_text("{}", encoding="utf-8")
    kept = conftest._report_persisting(
        str(watch), {"stays.json", "session-state.json.tmp"})
    assert kept == {"stays.json"}, (
        "消えたファイルを報告対象に残している (名前で免除していた時代の形): "
        + repr(kept))


def test_a_persisting_tmp_file_is_still_reported(tmp_path):
    watch = tmp_path / "watched"
    watch.mkdir()
    body = (
        "import os\n"
        f"WATCH = {str(watch)!r}\n"
        "def test_leaves_a_tmp():\n"
        "    open(os.path.join(WATCH, 'project.json.tmp'), 'w').write('{}')\n"
    )
    r = _run_one(body, "test_e6621_probe_persisting_tmp.py", watch)
    assert r.returncode != 0, (
        "置き去りにされた .tmp を見逃している:\n" + r.stdout + r.stderr)
    assert "project.json.tmp" in (r.stdout + r.stderr), (
        "発火したがファイル名を言っていない:\n" + r.stdout + r.stderr)


def test_no_transient_is_excused_by_name_any_more():
    import conftest
    offenders = [n for n in conftest._NOT_THE_TESTS_FAULT if n.endswith(".tmp")]
    assert offenders == [], (
        "途中半分を名前で免除している: " + repr(offenders) +
        " — 免除は _report_persisting (残ったかどうか) が所管する")


def test_the_guard_actually_routes_through_the_persistence_filter():
    import ast

    from _ast_structural import called_names_in_function

    src = (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    called = called_names_in_function(ast.parse(src), "_fail_on_repo_beacon_write")
    assert "_report_persisting" in called, (
        "ガードが永続性フィルタを通っていない — 報告は after スナップショットの "
        "差分そのままになり、窓に入った途中半分で無関係なテストを名指しする。"
        "実際に呼ばれている名前: " + repr(sorted(called)))


def test_the_census_is_off_by_default():
    import conftest
    import os as _os
    assert conftest._CENSUS_ON == (_os.environ.get("BEACON_LEAK_CENSUS") == "1")
    if not conftest._CENSUS_ON:
        assert not _os.path.exists(
            _os.path.join(_os.path.dirname(__file__), "_leak_census.json")), (
            "既定の実行で国勢調査の成果物が残っています")


def test_the_census_counts_every_writer_not_just_the_first(tmp_path):
    watch = tmp_path / "watched"
    watch.mkdir()
    body = (
        "import os, time\n"
        f"WATCH = {str(watch)!r}\n"
        "def test_writer_one():\n"
        "    time.sleep(0.01)\n"
        "    open(os.path.join(WATCH, 'session.json'), 'w').write('{}')\n"
        "def test_writer_two():\n"
        "    time.sleep(0.01)\n"
        "    open(os.path.join(WATCH, 'session.json'), 'w').write('{}')\n"
        "def test_not_a_writer():\n"
        "    pass\n"
    )
    with _ProbeIn_tests(body, "test_e6833_census_probe.py") as t:
        r = subprocess.run(
            [sys.executable, "-m", "pytest", str(t), "-q", "-p", "no:cacheprovider"],
            capture_output=True, text=True, cwd=str(ROOT),
            env={**os.environ,
                 "BEACON_LEAK_CENSUS": "1",
                 "BEACON_TEST_REPO_BEACON_DIR": str(watch),
                 "PYTHONPATH": os.pathsep.join(
                     [str(ROOT / "lib"), str(ROOT / "tests")])})
    out = r.stdout + r.stderr
    assert "[leak-census]" in out, "国勢調査が走っていません:\n" + out[-800:]
    census_file = ROOT / "tests" / "_leak_census.json"
    try:
        data = json.loads(census_file.read_text(encoding="utf-8"))
    finally:
        if census_file.exists():
            census_file.unlink()
    writers = data.get("session.json", [])
    assert len(writers) == 2, (
        "全作成者を数えていません (1 人目だけだと収束しない): " + repr(data))
    assert all("writer" in w for w in writers), repr(writers)
    assert not any("not_a_writer" in w for w in writers), (
        "書いていないテストを作成者に数えています: " + repr(writers))


def test_the_census_does_not_define_a_second_sessionfinish_hook():
    import ast
    src = (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    names = [n.name for n in ast.parse(src).body
             if isinstance(n, ast.FunctionDef) and n.name.startswith("pytest_")]
    dups = {n for n in names if names.count(n) > 1}
    assert not dups, (
        "同名の pytest hook が複数定義されています (後のものが前を黙って無効化します): "
        + repr(sorted(dups)))


def test_the_rollback_journal_companion_is_excused():
    import conftest
    assert conftest._is_sqlite_sidecar(
        "project.db-journal", {"project.db", "project.db-journal"})


def test_every_journal_mode_companion_is_excused():
    import conftest
    for name in ("project.db-journal", "project.db-wal", "project.db-shm",
                 "project.db-mjA1B2C3D4"):
        assert conftest._is_sqlite_sidecar(name, {"project.db", name}), name


def test_the_database_itself_is_still_reported():
    import conftest
    assert not conftest._is_sqlite_sidecar("project.db", {"project.db"})
    assert not conftest._is_sqlite_sidecar("other.db", {"other.db"})
    assert "project.db" in conftest.KNOWN_LEAKS, (
        "本体は負債台帳に載っているべき — 載っていなければ新種として即赤になる")


def test_the_predicate_does_not_excuse_unrelated_names():
    import conftest
    present = {"bus-budget.json", "bus-sent-log.json", "session.json",
               "cloud.json", "project.json", "my.db.backup",
               "notes-2026.json", "-journal", "project.db-", "project.db"}
    for name in sorted(present - {"project.db"}):
        assert not conftest._is_sqlite_sidecar(name, present), name


def test_no_sqlite_companion_is_excused_by_name_any_more():
    import conftest
    offenders = [n for n in conftest._NOT_THE_TESTS_FAULT
                 if conftest._is_sqlite_sidecar(
                     n, conftest._NOT_THE_TESTS_FAULT | {n.rpartition("-")[0]})]
    assert offenders == [], (
        "連れファイルを名前で免除している: " + repr(offenders) +
        " — 免除は _is_sqlite_sidecar (*.db から導出) が所管する")


def test_the_snapshot_actually_routes_through_the_sidecar_predicate():
    import ast

    from _ast_structural import called_names_in_function

    src = (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    called = called_names_in_function(ast.parse(src), "_snapshot_beacon_dir")
    assert "_is_sqlite_sidecar" in called, (
        "スナップショットが連れファイルの述語を通っていない — 書き込み途中の "
        "journal が漏れとして報告され、窓が重なった無関係なテストが名指しされる。"
        "実際に呼ばれている名前: " + repr(sorted(called)))


def test_the_guard_does_not_fire_on_a_real_rollback_journal_write(tmp_path):
    watch = tmp_path / "watched"
    watch.mkdir()
    body = (
        "import os, sqlite3\n"
        f"WATCH = {str(watch)!r}\n"
        "HELD = []  # teardown より長く生かす = 別 worker が書き込み中の窓を再現\n"
        "def test_rollback_journal_companion():\n"
        "    db = os.path.join(WATCH, 'project.db')\n"
        "    c = sqlite3.connect(db, isolation_level=None)\n"
        "    HELD.append(c)\n"
        "    c.execute('CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY)')\n"
        "    assert c.execute('PRAGMA journal_mode').fetchone()[0] == 'delete'\n"
        "    c.execute('BEGIN IMMEDIATE')\n"
        "    c.execute(\"INSERT INTO kv VALUES ('x')\")\n"
        "    assert os.path.exists(db + '-journal'), 'journal が出ていない'\n"
    )
    r = _run_one(body, "test_e6925_probe_journal.py", watch)
    assert "project.db-journal" not in (r.stdout + r.stderr), (
        "書き込み途中の rollback-journal を漏れとして報告した "
        "(= main を赤くした退行):\n" + r.stdout + r.stderr)
    import conftest
    if "project.db" in conftest.KNOWN_LEAKS:
        assert r.returncode == 0, (
            "連れファイル以外の何かが報告された:\n" + r.stdout + r.stderr)


def test_the_guard_still_fires_on_an_unlisted_database(tmp_path):
    watch = tmp_path / "watched"
    watch.mkdir()
    body = (
        "import os, sqlite3\n"
        f"WATCH = {str(watch)!r}\n"
        "def test_unlisted_db():\n"
        "    db = os.path.join(WATCH, 'sideboard.db')\n"
        "    c = sqlite3.connect(db, isolation_level=None)\n"
        "    c.execute('CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY)')\n"
        "    c.close()\n"
    )
    r = _run_one(body, "test_e6925_probe_unlisted_db.py", watch)
    assert r.returncode != 0, (
        "台帳に無い DB の漏れが報告されなかった:\n" + r.stdout + r.stderr)
    assert "sideboard.db" in (r.stdout + r.stderr), r.stdout + r.stderr


def test_a_companion_without_its_database_is_still_reported():
    import conftest
    for name in ("weird.db-export.json", "notes.db-backup", "release.db-old",
                 "project.db-journal"):
        assert not conftest._is_sqlite_sidecar(name, {name}), (
            name + " が本体の .db 不在で免除された")


def test_a_companion_is_excused_only_beside_its_own_database():
    import conftest
    assert conftest._is_sqlite_sidecar(
        "project.db-journal", {"project.db", "project.db-journal"})
    assert not conftest._is_sqlite_sidecar(
        "project.db-journal", {"other.db", "project.db-journal"})


def test_the_snapshot_excuses_a_companion_only_beside_its_database(tmp_path):
    import conftest
    d = tmp_path / ".beacon"
    d.mkdir()
    (d / "project.db").write_text("", encoding="utf-8")
    (d / "project.db-journal").write_text("", encoding="utf-8")
    (d / "orphan.db-backup").write_text("", encoding="utf-8")
    seen = conftest._snapshot_beacon_dir(str(d))
    assert "project.db-journal" not in seen, "本体の隣の連れが報告された"
    assert "project.db" in seen, "本体が報告されていない"
    assert "orphan.db-backup" in seen, "本体不在の .db- 形が免除された"
