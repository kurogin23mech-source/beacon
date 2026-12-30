from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "beacon_cli"))

import codex_session
from skills_helpers.identity_resolve import (
    current_sid,
    resolve_stable_identity,
    stable_identity_key,
)

PROJECT_ID = "proj-restart"
CWD = "/Users/dev/beacon"
MACHINE = "mc-dev-01"
PARENT_PID = 4242


def _restart_daemon(home: str) -> codex_session.CodexSession:
    sess = codex_session.acquire_codex_session(
        project_id=PROJECT_ID, cwd=CWD, parent_pid=PARENT_PID,
        pid=os.getpid(), home=home,
    )
    path = codex_session.codex_session_path(
        PROJECT_ID,
        codex_session.derive_stable_instance_key(CWD, PARENT_PID),
        home=home,
    )
    codex_session.close_codex_session(path, reason="restart-test")
    return sess


def _dir_row(sess: codex_session.CodexSession, *, last_poll_at: str) -> dict:
    return {
        "session_id": sess.session_id,
        "project_id": sess.project_id,
        "cwd": sess.cwd,
        "agent": {"kind": sess.agent_kind},
        "machine_id": MACHINE,
        "last_poll_at": last_poll_at,
    }


def test_three_restarts_mint_distinct_sids_but_one_stable_identity(tmp_path):
    home = str(tmp_path)
    sessions = [_restart_daemon(home) for _ in range(3)]
    sids = [s.session_id for s in sessions]

    assert len(set(sids)) == 3, f"expected 3 distinct sids, got {sids}"
    assert all(s.startswith("codex-") for s in sids)

    rows = [
        _dir_row(sessions[0], last_poll_at="2026-07-08T00:00:01Z"),
        _dir_row(sessions[1], last_poll_at="2026-07-08T00:00:02Z"),
        _dir_row(sessions[2], last_poll_at="2026-07-08T00:00:03Z"),
    ]
    keys = {stable_identity_key(r) for r in rows}
    assert len(keys) == 1, f"identity key drifted across restarts: {keys}"
    assert next(iter(keys)) == (PROJECT_ID, MACHINE, CWD, "codex")


def test_resolver_routes_to_current_sid_after_restarts(tmp_path):
    home = str(tmp_path)
    sessions = [_restart_daemon(home) for _ in range(3)]
    rows = [
        _dir_row(sessions[0], last_poll_at="2026-07-08T00:00:01Z"),
        _dir_row(sessions[1], last_poll_at="2026-07-08T00:00:02Z"),
        _dir_row(sessions[2], last_poll_at="2026-07-08T00:00:03Z"),
    ]

    resolved = current_sid(
        rows, machine=MACHINE, cwd=CWD, agent_kind="codex", project_id=PROJECT_ID,
    )
    assert resolved == sessions[2].session_id

    assert resolved != sessions[0].session_id
    assert resolved != sessions[1].session_id

    ranked = resolve_stable_identity(
        rows, machine=MACHINE, cwd=CWD, agent_kind="codex", project_id=PROJECT_ID,
    )
    assert [r["session_id"] for r in ranked] == [
        sessions[2].session_id, sessions[1].session_id, sessions[0].session_id,
    ]


def test_identity_does_not_leak_across_cwd_after_restart(tmp_path):
    home = str(tmp_path)
    mine = _restart_daemon(home)
    other = codex_session.acquire_codex_session(
        project_id=PROJECT_ID, cwd="/Users/dev/other-repo",
        parent_pid=PARENT_PID + 1, pid=os.getpid(), home=home,
    )
    rows = [
        _dir_row(mine, last_poll_at="2026-07-08T00:00:01Z"),
        {
            "session_id": other.session_id, "project_id": PROJECT_ID,
            "cwd": "/Users/dev/other-repo", "agent": {"kind": "codex"},
            "machine_id": MACHINE, "last_poll_at": "2026-07-08T00:00:09Z",
        },
    ]
    resolved = current_sid(
        rows, machine=MACHINE, cwd=CWD, agent_kind="codex", project_id=PROJECT_ID,
    )
    assert resolved == mine.session_id
