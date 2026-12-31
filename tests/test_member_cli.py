from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
BEACON = REPO / "bin" / "beacon"


def _run(args, *, cwd=None, env=None, input_text=None):
    full_env = os.environ.copy()
    if env:
        full_env.update(env)
    full_env["PATH"] = f"{REPO / 'bin'}:" + full_env.get("PATH", "")
    p = subprocess.run(
        [str(BEACON), *args],
        cwd=str(cwd) if cwd else None,
        env=full_env,
        input=input_text,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return p.returncode, p.stdout, p.stderr


def test_member_help_lists_new_subcommands(tmp_path):
    rc, out, err = _run(["member"], cwd=tmp_path)
    combined = out + err
    for needle in ("invite", "invitation", "join", "whoami"):
        assert needle in combined, (
            f"`beacon member` usage missing '{needle}': {combined!r}"
        )


def test_member_invite_requires_email(tmp_path):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(
        json.dumps({"name": "t", "milestones": []})
    )
    rc, out, err = _run(["member", "invite"], cwd=tmp_path)
    assert rc != 0
    assert "email is required" in (out + err) or "Usage" in (out + err)


def test_member_join_requires_token(tmp_path):
    rc, out, err = _run(["member", "join"], cwd=tmp_path)
    assert rc != 0
    assert "--token is required" in (out + err) or "Usage" in (out + err)


def test_member_invitation_subhelp_when_no_arg(tmp_path):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(
        json.dumps({"name": "t", "milestones": []})
    )
    rc, out, err = _run(["member", "invitation"], cwd=tmp_path)
    combined = out + err
    assert "list" in combined and "cancel" in combined


def test_member_invitation_cancel_requires_id(tmp_path):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(
        json.dumps({"name": "t", "milestones": []})
    )
    rc, out, err = _run(["member", "invitation", "cancel"], cwd=tmp_path)
    assert rc != 0
    assert "invitation id required" in (out + err) or "Usage" in (out + err)


def test_member_list_prefers_display_name(tmp_path):
    project = {
        "name": "t",
        "milestones": [],
        "members": [
            {"id": "alice", "name": "Alice Anderson",
             "display_name": "Alice", "email": "alice@example.com",
             "role": "owner"},
            {"id": "bob", "email": "bob@example.com", "role": "viewer"},
        ],
    }
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps(project))
    rc, out, err = _run(["member", "list"], cwd=tmp_path)
    assert rc == 0, err
    assert "Alice" in out
    assert "alice@example.com" in out
    assert "bob" in out and "bob@example.com" in out


def test_member_list_owner_prepended_text_mode(tmp_path):
    project = {
        "name": "t",
        "owner": "100953901118675629504",
        "milestones": [],
        "members": [
            {"id": "dolphin", "display_name": "dolphin",
             "email": "dolphin@example.com", "role": "editor"},
            {"id": "whale", "display_name": "whale",
             "email": "whale@example.com", "role": "viewer"},
        ],
    }
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps(project))
    rc, out, err = _run(["member", "list"], cwd=tmp_path)
    assert rc == 0, err

    assert "owner" in out, f"owner role missing: {out!r}"
    assert "100953901118675629504" in out, (
        f"owner user_id missing — silent omission regression: {out!r}"
    )

    assert "Members (3):" in out, (
        f"expected combined count of 3 (owner + 2 members): {out!r}"
    )

    owner_pos = out.find("100953901118675629504")
    dolphin_pos = out.find("dolphin")
    whale_pos = out.find("whale")
    assert owner_pos != -1
    assert dolphin_pos != -1
    assert whale_pos != -1
    assert owner_pos < dolphin_pos, (
        f"owner must appear before dolphin: owner@{owner_pos} dolphin@{dolphin_pos}"
    )
    assert dolphin_pos < whale_pos


def test_member_list_owner_prepended_json_mode(tmp_path):
    project = {
        "name": "t",
        "owner": "100953901118675629504",
        "milestones": [],
        "members": [
            {"id": "dolphin", "display_name": "dolphin",
             "email": "dolphin@example.com", "role": "editor"},
        ],
    }
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps(project))
    rc, out, err = _run(["member", "list", "--json"], cwd=tmp_path)
    assert rc == 0, err
    rows = json.loads(out)
    assert isinstance(rows, list)
    assert len(rows) == 2, f"expected owner + 1 member, got {rows!r}"

    owner = rows[0]
    assert owner.get("role") == "owner", f"row 0 must be owner: {owner!r}"
    assert owner.get("user_id") == "100953901118675629504"
    assert owner.get("source") == "project.owner"

    assert rows[1].get("id") == "dolphin"
    assert rows[1].get("role") == "editor"


def test_member_list_owner_already_in_members_no_dup(tmp_path):
    project = {
        "name": "t",
        "owner": "100953901118675629504",
        "milestones": [],
        "members": [
            {"user_id": "100953901118675629504", "id": "ownerguy",
             "display_name": "Owner Guy",
             "email": "owner@example.com", "role": "owner"},
            {"id": "dolphin", "email": "dolphin@example.com",
             "role": "editor"},
        ],
    }
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps(project))
    rc, out, err = _run(["member", "list", "--json"], cwd=tmp_path)
    assert rc == 0, err
    rows = json.loads(out)
    assert len(rows) == 2, f"unexpected duplication: {rows!r}"
    owner_rows = [r for r in rows if r.get("role") == "owner"]
    assert len(owner_rows) == 1
    assert owner_rows[0].get("email") == "owner@example.com"


def test_member_list_no_owner_no_members_keeps_empty_path(tmp_path):
    project = {"name": "t", "milestones": [], "members": []}
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps(project))
    rc, out, err = _run(["member", "list"], cwd=tmp_path)
    assert rc == 0, err
    assert "no members" in out, (
        f"empty-project path regressed: {out!r}"
    )
