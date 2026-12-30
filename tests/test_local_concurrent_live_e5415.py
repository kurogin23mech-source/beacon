from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
LIB = REPO / "lib"


def _seed(tmp_path: Path) -> Path:
    beacon = tmp_path / ".beacon"
    beacon.mkdir(parents=True)
    pf = beacon / "project.json"
    pf.write_text(json.dumps({
        "name": "conc", "summary": "", "profession": "dev",
        "milestones": [{"id": "ms-1", "title": "m", "status": "in_progress",
                        "entries": []}],
    }), encoding="utf-8")
    return pf


_WORKER = r"""
import sys, os
sys.path.insert(0, {lib!r})
import operations
pf = {pf!r}
tag = sys.argv[1]
M = int(sys.argv[2])
def add(data):
    ms = data["milestones"][0]
    ids = [int(e["id"].split("-")[1]) for e in ms["entries"]]
    nxt = (max(ids) + 1) if ids else 1
    ms["entries"].append({{"id": "e-%d" % nxt, "type": "task",
                          "description": tag, "status": "todo"}})
    return data, None
for _ in range(M):
    operations.apply_operation("p", add, project_file=pf)
"""


def _spawn(pf: Path, tag: str, m: int) -> subprocess.Popen:
    script = _WORKER.format(lib=str(LIB), pf=str(pf))
    env = {**os.environ, "BEACON_OPERATIONS_BACKEND": "local",
           "BEACON_PROJECT_FILE": str(pf)}
    env.pop("BEACON_LOCAL_BACKEND", None)
    return subprocess.Popen([sys.executable, "-c", script, tag, str(m)], env=env)


def _load(pf: Path) -> dict:
    sys.path.insert(0, str(LIB))
    from store import get_store
    return get_store(project_file=str(pf)).load_project()


def test_concurrent_appends_no_loss_no_id_collision(tmp_path):
    pf = _seed(tmp_path)
    N, M = 6, 20
    procs = [_spawn(pf, f"w{i}", M) for i in range(N)]
    for p in procs:
        assert p.wait(timeout=120) == 0

    entries = _load(pf)["milestones"][0]["entries"]
    ids = [e["id"] for e in entries]
    assert len(ids) == N * M, f"lost updates: {len(ids)} != {N*M}"
    assert len(set(ids)) == N * M, "id collision under concurrency"


def test_kill_mid_write_leaves_valid_store(tmp_path):
    pf = _seed(tmp_path)
    victim = _spawn(pf, "victim", 400)
    time.sleep(0.6)
    victim.send_signal(signal.SIGKILL)
    victim.wait(timeout=30)

    data = _load(pf)
    entries = data["milestones"][0]["entries"]
    ids = [e["id"] for e in entries]
    assert len(ids) == len(set(ids)), "corruption: duplicate ids after kill"
    import core
    core.validate_project(data)

    assert _spawn(pf, "after", 3).wait(timeout=60) == 0
    assert len(_load(pf)["milestones"][0]["entries"]) == len(ids) + 3


def test_fire_and_forget_auto_record_is_not_dropped(tmp_path):
    pf = _seed(tmp_path)
    steady = _spawn(pf, "steady", 40)
    auto = subprocess.Popen(
        [sys.executable, "-c", _WORKER.format(lib=str(LIB), pf=str(pf)),
         "autorec", "40"],
        env={**os.environ, "BEACON_OPERATIONS_BACKEND": "local",
             "BEACON_PROJECT_FILE": str(pf)},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    steady.wait(timeout=120)
    auto.wait(timeout=120)
    assert steady.returncode == 0, "steady writer crashed"
    assert auto.returncode == 0, "auto-record writer crashed"

    entries = _load(pf)["milestones"][0]["entries"]
    autorec = [e for e in entries if e["description"] == "autorec"]
    assert len(autorec) == 40, (
        f"auto-record silently dropped: only {len(autorec)}/40 landed")
    assert len(entries) == 80
    assert len({e["id"] for e in entries}) == 80
