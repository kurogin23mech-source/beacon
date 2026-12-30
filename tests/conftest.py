import json
import os
import sys
import time

import pytest

_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
for _sub in ("lib", "scripts"):
    _p = os.path.abspath(os.path.join(_TESTS_DIR, "..", _sub))
    if _p not in sys.path:
        sys.path.insert(0, _p)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

os.environ.setdefault("BEACON_SESSION_KIND", "human")

os.environ.setdefault("BEACON_TEST_MODE", "1")

_GRPC_IMPORTED_BEFORE_GUARD = "grpc" in sys.modules
os.environ.setdefault("GRPC_ENABLE_FORK_SUPPORT", "0")


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "allow_repo_beacon_write: this test's subject is the repository's own "
        ".beacon/ directory, so the leak guard is waived for it")
    config.addinivalue_line(
        "markers",
        "allow_real_firestore: this test deliberately talks to a real "
        "Firestore instance, so the no-real-client guard is waived for it")
    config.addinivalue_line(
        "markers",
        "real_issued_bundle_dir: this test resolves the cross-worktree "
        "issued-bundle directory for real (ms-119 e-7527), so the per-test tmp "
        "redirect is waived for it")


@pytest.fixture(autouse=True)
def _ban_real_firestore_client(request, monkeypatch):
    if request.node.get_closest_marker("allow_real_firestore"):
        return
    try:
        from google.cloud import firestore
    except ImportError:
        return

    def _refuse(*args, **kwargs):
        raise AssertionError(
            "本物の firestore.Client() がテスト内で生成されました。"
            "traceback の直近の呼び出し元が生成箇所です。そこを stub / fixture "
            "経由に変えてください (よくある経路は server/firestore_client の "
            "get_db())。実接続が主題のテストは "
            "@pytest.mark.allow_real_firestore を付与してください。")

    for _name in ("Client", "AsyncClient"):
        monkeypatch.setattr(firestore, _name, _refuse, raising=False)


@pytest.fixture(autouse=True)
def _isolate_issued_bundle_dir(request, tmp_path, monkeypatch):
    if request.node.get_closest_marker("real_issued_bundle_dir"):
        return
    target = str(tmp_path / "git-common" / "beacon-review-issued")
    monkeypatch.setattr("commands_shared._issued_bundle_dir", lambda: target)


@pytest.fixture(autouse=True)
def _isolate_bus_sent_log(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "BEACON_BUS_SENT_LOG_PATH", str(tmp_path / "bus-sent-log.json"))


def _is_sqlite_sidecar(name: str, present: "set[str]") -> bool:
    base, sep, suffix = name.rpartition("-")
    return (bool(sep) and bool(suffix)
            and base.endswith(".db") and base in present)


_NOT_THE_TESTS_FAULT = frozenset({
    ".DS_Store",
    "triggers",
    "bridges",
    "fork-notes-backup",
})

KNOWN_LEAKS = frozenset({
    "session.json",
    "project.db",
})

_OBSERVED_LEAKS: "set[str]" = set()


def _snapshot_beacon_dir(beacon_dir: str) -> "set[str]":
    out: "set[str]" = set()
    for root, dirs, files in os.walk(beacon_dir):
        dirs[:] = [d for d in dirs if d not in _NOT_THE_TESTS_FAULT]
        here = set(files)
        for name in files:
            if name in _NOT_THE_TESTS_FAULT or _is_sqlite_sidecar(name, here):
                continue
            out.add(os.path.relpath(os.path.join(root, name), beacon_dir))
    return out


def _report_persisting(beacon_dir: str, created: "set[str]") -> "set[str]":
    return {name for name in created
            if os.path.exists(os.path.join(beacon_dir, name))}


_CENSUS_ON = os.environ.get("BEACON_LEAK_CENSUS", "") == "1"
_CENSUS: "dict" = {}


def _census_record(beacon_dir: str, names, window_start: float, test_id: str) -> None:
    for name in names:
        path = os.path.join(beacon_dir, name)
        try:
            if os.path.getmtime(path) >= window_start:
                _CENSUS.setdefault(name, []).append(test_id)
        except OSError:
            continue


def _census_dump() -> None:
    if not _CENSUS_ON:
        return
    out = os.path.join(_TESTS_DIR, "_leak_census.json")
    try:
        with open(out, "w", encoding="utf-8") as f:
            json.dump({k: sorted(set(v)) for k, v in sorted(_CENSUS.items())},
                      f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(f"\n[leak-census] {len(_CENSUS)} 名前 / "
              f"{sum(len(set(v)) for v in _CENSUS.values())} 作成者 → {out}")
    except OSError as e:
        print(f"\n[leak-census] 書き出せませんでした: {e}")


@pytest.fixture(autouse=True)
def _fail_on_repo_beacon_write(request):
    beacon_dir = os.environ.get("BEACON_TEST_REPO_BEACON_DIR", "").strip() or \
        os.path.join(os.path.dirname(_TESTS_DIR), ".beacon")
    if request.node.get_closest_marker("allow_repo_beacon_write"):
        yield
        return
    before = _snapshot_beacon_dir(beacon_dir)
    _window_start = time.time()
    yield
    if _CENSUS_ON:
        _census_record(beacon_dir, KNOWN_LEAKS, _window_start,
                       request.node.nodeid)
    created_all = _report_persisting(beacon_dir,
                                     _snapshot_beacon_dir(beacon_dir) - before)
    _OBSERVED_LEAKS.update(created_all & KNOWN_LEAKS)
    created = sorted(created_all - KNOWN_LEAKS)
    if created:
        raise AssertionError(
            "this test created {0} in the repository's own .beacon/ — it must "
            "write under tmp_path instead. A file left there changes how the "
            "NEXT run of the suite behaves, and the failure then looks like "
            "someone else's regression (ms-166 e-6621).\n"
            "Fix it in the module that writes, one of two ways:\n"
            "  * point BEACON_PROJECT_FILE at tmp in an autouse fixture — one "
            "redirect moves every side-file the bus family resolves (worked "
            "example: the isolated_project fixture below in this file);\n"
            "  * or set the specific override, e.g. BEACON_BUS_BUDGET_PATH or "
            "BEACON_BUS_SENT_LOG_PATH.\n"
            "If the real directory genuinely is this test's subject, mark it "
            "@pytest.mark.allow_repo_beacon_write.".format(", ".join(created)))


@pytest.fixture
def isolated_project(tmp_path, monkeypatch):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir(parents=True, exist_ok=True)
    (beacon_dir / "project.json").write_text(
        json.dumps({"name": "isolated", "milestones": []}), encoding="utf-8")
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(beacon_dir / "project.json"))
    monkeypatch.chdir(tmp_path)
    return beacon_dir


@pytest.fixture
def fake_cloud_config(tmp_path, monkeypatch):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir(parents=True, exist_ok=True)
    (beacon_dir / "cloud.json").write_text(
        json.dumps({"api_url": "https://api.test", "project_id": "proj-1"}))
    (beacon_dir / "project.json").write_text(
        json.dumps({"name": "t", "milestones": []}))
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(beacon_dir / "project.json"))
    return beacon_dir


def pytest_sessionfinish(session, exitstatus):
    _census_dump()
    opt = session.config.option
    filtered = bool(getattr(opt, "keyword", "") or getattr(opt, "markexpr", "")
                    or getattr(opt, "deselect", None) or getattr(opt, "file_or_dir", None) != ["tests/"])
    if filtered or exitstatus != 0:
        return
    fixed = sorted(KNOWN_LEAKS - _OBSERVED_LEAKS)
    if fixed:
        print("\n[repo-beacon-leaks] KNOWN_LEAKS entries that no longer happen: "
              + ", ".join(fixed)
              + "\n  -> delete them from tests/conftest.py; a fixed entry left in "
                "the list exempts the next regression at the same name (e-6833).")
