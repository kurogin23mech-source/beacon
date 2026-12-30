from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "lib"))

import session


@pytest.fixture
def project_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".beacon").mkdir()
    monkeypatch.delenv(session.ENV_SESSION_ID, raising=False)
    return tmp_path


def _read_session_file(root: Path) -> dict:
    p = root / ".beacon" / "session.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def test_get_session_id_does_not_mutate_last_active_on_reuse(project_dir):
    sid = session.get_session_id()
    first = _read_session_file(project_dir)
    assert first["session_id"] == sid

    for _ in range(5):
        assert session.get_session_id() == sid

    second = _read_session_file(project_dir)
    assert first == second, (
        "get_session_id mutated session.json on a pure read — "
        "responsibility separation broken; heartbeat belongs to the bridge"
    )


def test_get_session_id_does_not_cloud_sync(project_dir, monkeypatch):
    monkeypatch.setenv("BEACON_CLOUD", "1")
    calls = []
    monkeypatch.setattr(session, "_cloud_sync", lambda payload: calls.append(payload) or True)

    for _ in range(3):
        session.get_session_id()

    assert calls == [], (
        "get_session_id triggered a cloud sync — that path now belongs to the bridge"
    )


def test_cmd_session_id_uses_pure_getter(project_dir, monkeypatch, capsys):
    sys.path.insert(0, str(REPO_ROOT / "lib"))
    import commands

    update_calls = []
    real_update = session.update_last_active

    def _spy_update():
        update_calls.append(1)
        return real_update()

    monkeypatch.setattr(session, "update_last_active", _spy_update)

    commands.cmd_session_id()
    out = capsys.readouterr().out.strip()
    assert out, "cmd_session_id printed nothing"
    assert update_calls == [], (
        "cmd_session_id called the deprecated update_last_active path — "
        "post e-1319 it should resolve via the pure getter only"
    )


def test_cmd_session_id_does_not_bump_last_active(project_dir, capsys):
    sys.path.insert(0, str(REPO_ROOT / "lib"))
    import commands

    commands.cmd_session_id()
    capsys.readouterr()
    snapshot_a = _read_session_file(project_dir)

    commands.cmd_session_id()
    capsys.readouterr()
    snapshot_b = _read_session_file(project_dir)

    assert snapshot_a == snapshot_b, (
        "two cmd_session_id calls mutated session.json — pure-getter contract broken"
    )


def test_session_start_skill_step_0b_is_no_op():
    skill = REPO_ROOT / "skills" / "beacon-session-start.md"
    assert skill.exists(), "session-start Skill doc missing from repo"
    body = skill.read_text(encoding="utf-8")

    assert "Step 0b: bus heartbeat — 廃止" in body, (
        "Step 0b retirement marker not found in SKILL.md — the doc was "
        "reverted without updating this test"
    )

    import re
    bash_blocks = re.findall(r"```bash\n(.*?)\n```", body, re.DOTALL)
    for block in bash_blocks:
        for line in block.splitlines():
            stripped = line.strip()
            if stripped.startswith("beacon session id"):
                pytest.fail(
                    f"SKILL.md still contains a `beacon session id` bash "
                    f"invocation: {stripped!r} — Step 0b should be a no-op"
                )


def test_list_sessions_attaches_bridge_field():
    sys.path.insert(0, str(REPO_ROOT / "server"))

    import types
    fake_db = types.SimpleNamespace(
        list_sessions=lambda pid: [
            {"session_id": "with-bridge", "actor": {},
             "last_active": "2026-06-09T00:00:00Z",
             "last_poll_at": "2026-06-09T00:00:00Z",
             "poll_interval_ms": 2000},
            {"session_id": "no-bridge", "actor": {},
             "last_active": "2026-06-09T00:00:00Z"},
        ],
    )

    import server.app as app_module
    import routers_projects as rp
    import store_router

    class _StubUser(dict):
        pass

    real_store_list = store_router.list_sessions
    store_router.list_sessions = fake_db.list_sessions

    def _find_endpoint(router, path, method):
        for r in router.routes:
            if getattr(r, "path", None) == path and method in getattr(
                    r, "methods", set()):
                return r.endpoint
        raise LookupError(path)

    try:
        router = rp.make_collab_router(
            app_module.require_auth,
            _load=lambda pid, user=None: None,
            _load_meta_only=lambda *a, **k: None,
            _require_project_role=lambda *a, **k: None,
            _require_write=lambda *a, **k: None,
            _save=lambda *a, **k: None,
            _apply_op_and_broadcast=lambda *a, **k: None,
            _load_org_for_member=lambda *a, **k: None,
            _session_is_live=app_module._session_is_live,
            _stamp_session_liveness=app_module._stamp_session_liveness,
            is_auth_enabled=lambda: False,
        )
        list_sessions = _find_endpoint(
            router, "/api/projects/{project_id}/sessions", "GET")
        rows = list_sessions(
            project_id="proj-x",
            user_id="",
            machine="",
            agent="",
            live_only=False,
            since_minutes=5,
            healthy_only=False,
            user=_StubUser(),
        )
    finally:
        store_router.list_sessions = real_store_list

    by_id = {r["session_id"]: r for r in rows}

    assert by_id["with-bridge"]["bridge"] is True
    assert by_id["no-bridge"]["bridge"] is False

    assert "poll_health" in by_id["with-bridge"]
    assert "poll_health" in by_id["no-bridge"]


def test_session_upsert_accepts_and_forwards_transport():
    sys.path.insert(0, str(REPO_ROOT / "server"))
    import routers_projects as rp

    transport = {"ws_state": "reconnecting", "effective_poll_ms": 5000,
                 "ws_opens": 0, "ws_closes": 3, "ws_last_close_code": 1006}
    body = rp.SessionUpsert(last_active="2026-09-06T00:00:00Z", transport=transport)
    assert body.transport == transport
    forwarded = {k: v for k, v in body.model_dump().items() if v is not None}
    assert forwarded["transport"] == transport
