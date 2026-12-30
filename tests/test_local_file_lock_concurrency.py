from __future__ import annotations

import errno
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import operations
from _file_lock import lock_exclusive, lock_shared, unlock


@pytest.fixture
def local_project(monkeypatch):
    tmp = tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False, encoding="utf-8"
    )
    json.dump({"name": "test", "milestones": [], "summary": ""}, tmp)
    tmp.close()
    monkeypatch.setenv("BEACON_PROJECT_FILE", tmp.name)
    monkeypatch.setenv("BEACON_OPERATIONS_BACKEND", "local")
    monkeypatch.delitem(sys.modules, "firestore_client", raising=False)
    yield tmp.name
    Path(tmp.name).unlink(missing_ok=True)


@pytest.fixture
def lock_file():
    tmp = tempfile.NamedTemporaryFile(
        mode="w", suffix=".lock", delete=False, encoding="utf-8"
    )
    tmp.write("x")
    tmp.close()
    yield tmp.name
    Path(tmp.name).unlink(missing_ok=True)


def test_lock_exclusive_handles_high_contention(lock_file):
    THREADS = 30
    OPS_PER_THREAD = 20

    errors: list[BaseException] = []
    counter = {"value": 0}
    counter_lock = threading.Lock()

    def worker():
        try:
            for _ in range(OPS_PER_THREAD):
                with open(lock_file, "r+", encoding="utf-8") as f:
                    lock_exclusive(f)
                    try:
                        with counter_lock:
                            counter["value"] += 1
                    finally:
                        unlock(f)
        except BaseException as e:
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(THREADS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    edeadlk = [e for e in errors if isinstance(e, OSError) and e.errno == errno.EDEADLK]
    assert not edeadlk, (
        f"OSError(EDEADLK) leaked from lock layer despite retry wrapper: {edeadlk}"
    )
    assert errors == [], f"Unexpected worker errors: {errors}"
    assert counter["value"] == THREADS * OPS_PER_THREAD


def test_lock_shared_handles_high_contention(lock_file):
    THREADS = 30
    OPS_PER_THREAD = 20

    errors: list[BaseException] = []

    def worker():
        try:
            for _ in range(OPS_PER_THREAD):
                with open(lock_file, "r", encoding="utf-8") as f:
                    lock_shared(f)
                    try:
                        _ = f.read(1)
                    finally:
                        unlock(f)
        except BaseException as e:
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(THREADS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    edeadlk = [e for e in errors if isinstance(e, OSError) and e.errno == errno.EDEADLK]
    assert not edeadlk, f"OSError(EDEADLK) from shared lock: {edeadlk}"
    assert errors == [], f"Unexpected worker errors: {errors}"


def test_apply_operation_no_edeadlk_under_extreme_concurrency(local_project):
    THREADS = 20
    OPS_PER_THREAD = 10

    def init(data):
        data["counter"] = 0
        return data, None
    operations.apply_operation("p-test", init, actor="tester")

    def increment(data):
        data["counter"] = data.get("counter", 0) + 1
        return data, data["counter"]

    errors: list[BaseException] = []

    def worker():
        try:
            for _ in range(OPS_PER_THREAD):
                operations.apply_operation(
                    "p-test", increment, op_name="counter.inc", actor="tester"
                )
        except BaseException as e:
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(THREADS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    edeadlk = [e for e in errors if isinstance(e, OSError) and e.errno == errno.EDEADLK]
    assert not edeadlk, (
        f"e-855 regression: OSError(EDEADLK) escaped operations._apply_local "
        f"despite the _file_lock retry wrapper. Errors: {edeadlk}"
    )
    assert errors == [], f"Worker errors: {errors}"

    with open(local_project) as f:
        final = json.load(f)
    assert final["counter"] == THREADS * OPS_PER_THREAD, (
        f"Lost updates: expected {THREADS * OPS_PER_THREAD}, "
        f"got {final['counter']}"
    )


def test_retry_lock_absorbs_transient_edeadlk():
    import _file_lock as fl

    calls = {"n": 0}

    def acquire():
        calls["n"] += 1
        if calls["n"] < 3:
            raise OSError(errno.EDEADLK, "Resource deadlock avoided")

    fl._retry_lock(acquire)
    assert calls["n"] == 3, f"expected 3 attempts, got {calls['n']}"


def test_retry_lock_absorbs_transient_eagain_and_eintr():
    import _file_lock as fl

    for code in (errno.EAGAIN, errno.EINTR, errno.EACCES):
        calls = {"n": 0}

        def acquire(_code=code):
            calls["n"] += 1
            if calls["n"] < 2:
                raise OSError(_code, f"transient errno {_code}")

        fl._retry_lock(acquire)
        assert calls["n"] == 2, f"errno {code}: expected 2 attempts, got {calls['n']}"


def test_retry_lock_propagates_non_transient_errno():
    import _file_lock as fl

    calls = {"n": 0}

    def acquire():
        calls["n"] += 1
        raise OSError(errno.EBADF, "Bad file descriptor")

    with pytest.raises(OSError) as exc_info:
        fl._retry_lock(acquire)
    assert exc_info.value.errno == errno.EBADF
    assert calls["n"] == 1, "non-transient errno must not trigger retry"


def test_retry_lock_gives_up_after_budget(monkeypatch):
    import time

    import _file_lock as fl

    monkeypatch.setattr(fl, "_LOCK_TOTAL_TIMEOUT_S", 0.3)

    calls = {"n": 0}

    def always_fails():
        calls["n"] += 1
        raise OSError(errno.EDEADLK, "Resource deadlock avoided")

    start = time.monotonic()
    with pytest.raises(OSError) as exc_info:
        fl._retry_lock(always_fails)
    elapsed = time.monotonic() - start

    assert exc_info.value.errno == errno.EDEADLK, (
        "Last transient errno should be re-raised verbatim"
    )
    assert 0.2 < elapsed < 1.5, (
        f"Retry loop didn't respect 0.3s budget (elapsed={elapsed:.2f}s)"
    )
    assert calls["n"] >= 3, f"too few retries before giving up: {calls['n']}"
