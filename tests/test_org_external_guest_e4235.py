from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import org as org_mod


NOW = "2026-07-27T00:00:00+00:00"


def _team_org(members):
    return {"org_id": "org-t-abcd", "personal": False,
            "members": [{"user_id": u, "role": r} for u, r in members]}


def test_team_org_flags_non_members_as_guests():
    org = _team_org([("owner", "owner"), ("emp", "member")])
    guests = org_mod.external_guest_user_ids(org, ["owner", "emp", "guest1", "guest2"])
    assert guests == {"guest1", "guest2"}


def test_all_org_members_no_guests():
    org = _team_org([("owner", "owner"), ("emp", "member")])
    assert org_mod.external_guest_user_ids(org, ["owner", "emp"]) == set()


def test_personal_org_has_no_guests():
    personal = org_mod.build_personal_org("owner", "o@x", now=NOW)
    assert org_mod.external_guest_user_ids(personal, ["owner", "collab"]) == set()


def test_none_or_empty_inputs():
    assert org_mod.external_guest_user_ids(None, ["a"]) == set()
    assert org_mod.external_guest_user_ids(_team_org([("o", "owner")]), []) == set()
    assert org_mod.external_guest_user_ids(_team_org([("o", "owner")]), [""]) == set()


@pytest.fixture()
def commands_mod():
    import importlib
    mod = importlib.import_module("cmd_org")
    return mod


class _FakeStore:
    def __init__(self, org):
        self._org = org

    def get_org(self, org_id):
        if self._org is None or self._org.get("org_id") != org_id:
            raise ValueError(f"org '{org_id}' not found")
        return self._org


def _patch_store(commands_mod, monkeypatch, org):
    monkeypatch.setattr(commands_mod, "get_store", lambda *a, **k: _FakeStore(org))


def test_annotate_flags_guests_for_team_org(commands_mod, monkeypatch):
    org = _team_org([("owner", "owner"), ("emp", "member")])
    _patch_store(commands_mod, monkeypatch, org)
    project = {"project_id": "p1", "owner": "owner", "org_id": "org-t-abcd"}
    members = [
        {"user_id": "owner", "role": "owner"},
        {"user_id": "emp", "role": "editor"},
        {"user_id": "guest1", "role": "viewer"},
    ]
    commands_mod._annotate_external_guests(project, members)
    flags = {m["user_id"]: m["external_guest"] for m in members}
    assert flags == {"owner": False, "emp": False, "guest1": True}


def test_annotate_personal_org_no_guests(commands_mod, monkeypatch):
    _patch_store(commands_mod, monkeypatch, None)
    project = {"project_id": "p1", "owner": "owner"}
    members = [{"user_id": "owner", "role": "owner"},
               {"user_id": "collab", "role": "editor"}]
    commands_mod._annotate_external_guests(project, members)
    assert all(m["external_guest"] is False for m in members)


def test_annotate_org_load_failure_is_non_fatal(commands_mod, monkeypatch):
    _patch_store(commands_mod, monkeypatch, None)
    project = {"project_id": "p1", "owner": "owner", "org_id": "org-t-zzzz"}
    members = [{"user_id": "owner", "role": "owner"},
               {"user_id": "guest", "role": "viewer"}]
    commands_mod._annotate_external_guests(project, members)
    assert all(m["external_guest"] is False for m in members)


def test_annotate_local_id_schema(commands_mod, monkeypatch):
    org = _team_org([("owner", "owner")])
    _patch_store(commands_mod, monkeypatch, org)
    project = {"project_id": "p1", "owner": "owner", "org_id": "org-t-abcd"}
    members = [{"id": "owner", "role": "owner"}, {"id": "guest", "role": "viewer"}]
    commands_mod._annotate_external_guests(project, members)
    assert members[0]["external_guest"] is False
    assert members[1]["external_guest"] is True
