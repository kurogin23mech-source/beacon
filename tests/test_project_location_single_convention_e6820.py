from __future__ import annotations

import ast
import json
import os
import sys
from pathlib import Path

import pytest

_LIB = os.path.join(os.path.dirname(__file__), "..", "lib")
sys.path.insert(0, _LIB)

import session


@pytest.fixture
def pointed_elsewhere(tmp_path, monkeypatch):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir(parents=True, exist_ok=True)
    (beacon_dir / "project.json").write_text(
        json.dumps({"name": "t", "milestones": []}), encoding="utf-8")
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(beacon_dir / "project.json"))
    return beacon_dir


def test_env_var_decides_the_beacon_dir(pointed_elsewhere):
    assert session._beacon_dir() == pointed_elsewhere


def test_default_is_unchanged_when_the_env_var_is_absent(monkeypatch):
    monkeypatch.delenv("BEACON_PROJECT_FILE", raising=False)
    assert session._beacon_dir() == Path.cwd() / ".beacon"


def test_blank_env_var_falls_back_to_cwd(monkeypatch):
    for value in ("", "   "):
        monkeypatch.setenv("BEACON_PROJECT_FILE", value)
        assert session._beacon_dir() == Path.cwd() / ".beacon"


_PATH_ACCESSORS = (
    ("session.json", lambda: session._session_json_path()),
    ("bridge.json", lambda: session._bridge_claim_path()),
    ("bridges", lambda: session._bridges_dir()),
)


def _resolve(name: str):
    for n, fn in _PATH_ACCESSORS:
        if n == name:
            return fn()
    raise AssertionError(name)


def test_every_path_in_the_family_follows_the_env_var(pointed_elsewhere):
    for name, _ in _PATH_ACCESSORS:
        got = _resolve(name)
        assert Path(got).parent == pointed_elsewhere, (name, got)


def test_the_cloud_marker_is_read_from_the_same_place(pointed_elsewhere):
    assert session._is_cloud_mode() is False
    (pointed_elsewhere / "cloud.json").write_text(
        json.dumps({"project_id": "p", "api_url": "https://api.test"}), encoding="utf-8")
    assert session._is_cloud_mode() is True


def test_the_codex_receive_loop_path_follows_too(pointed_elsewhere):
    got = Path(session._codex_session_pointer_path())
    assert got.parent.parent == pointed_elsewhere, got


def test_cwd_is_still_used_where_it_means_where_am_i():
    src = open(os.path.join(_LIB, "session.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    cwd_users = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for sub in ast.walk(node):
            if (isinstance(sub, ast.Call)
                    and getattr(sub.func, "attr", "") == "cwd"):
                cwd_users.add(node.name)
    assert "_beacon_dir" in cwd_users, cwd_users
    assert len(cwd_users) >= 3, (
        "cwd を値として使う箇所まで置換された疑い (worktree 識別 / cwd 申告が"
        f"壊れていないか確認してください): {sorted(cwd_users)}")


def test_no_beacon_path_is_built_from_cwd_outside_the_resolver():
    src = open(os.path.join(_LIB, "session.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    offenders = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name == "_beacon_dir":
            continue
        for sub in ast.walk(node):
            if (isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.Div)
                    and isinstance(sub.left, ast.Call)
                    and getattr(sub.left.func, "attr", "") == "cwd"):
                offenders.append(f"{node.name}:{sub.lineno}")
    _IDENTITY_ONLY = {"_in_linked_worktree"}
    offenders = [o for o in offenders if o.split(":")[0] not in _IDENTITY_ONLY]
    assert not offenders, (
        "cwd から .beacon 配下のパスを組んでいる箇所が残っています "
        f"(session._beacon_dir() を通してください): {offenders}")


def test_the_guard_actually_fails_on_a_reintroduced_site():
    src = ("from pathlib import Path\n"
           "def leaked_path():\n"
           "    return Path.cwd() / '.beacon' / 'session.json'\n")
    tree = ast.parse(src)
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for sub in ast.walk(node):
            if (isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.Div)
                    and isinstance(sub.left, ast.Call)
                    and getattr(sub.left.func, "attr", "") == "cwd"):
                found.append(node.name)
    assert found == ["leaked_path"], found
