from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIRESTORE_PY = ROOT / "server" / "firestore_client.py"
APP_PY = ROOT / "server" / "app.py"
ROUTERS_ME_PY = ROOT / "server" / "routers_me.py"
ROUTERS_ADMIN_PY = ROOT / "server" / "routers_admin.py"
ROUTERS_PROJECTS_PY = ROOT / "server" / "routers_projects.py"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


class TestListProjectsDenyByDefault:
    def setup_method(self, _method):
        self.src = _read(FIRESTORE_PY)

    def test_migration_period_fallthrough_removed(self):
        assert (
            "Projects without owner are visible to all (migration period)"
            not in self.src
        ), "leaky fallthrough comment must not resurface"

    def test_deny_by_default_when_owner_missing(self):
        m = re.search(
            r"def list_projects\([^)]*\)[^:]*:(.*?)\n\n\n",
            self.src,
            re.DOTALL,
        )
        assert m, "could not locate list_projects body"
        body = m.group(1)
        assert re.search(
            r"if\s+not\s+owner\s*:\s*\n(?:.*\n){0,6}?\s*continue",
            body,
        ), "list_projects must skip ownerless projects (deny by default)"


class TestCreateProjectRequiresSub:
    def setup_method(self, _method):
        self.src = _read(ROUTERS_PROJECTS_PY)

    def test_create_project_rejects_missing_sub(self):
        m = re.search(
            r"def create_project\([^)]*\)[^:]*:(.*?)return\s*\{[^}]*\"status\":\s*\"created\"",
            self.src,
            re.DOTALL,
        )
        assert m, "could not locate create_project body"
        body = m.group(1)
        assert 'user.get("sub", "")' not in body, (
            "create_project must not silently fall back to empty owner"
        )
        assert re.search(
            r"owner_sub\s*=\s*user\.get\(['\"]sub['\"]\)",
            body,
        ), "must read sub via a named variable so it can be checked"
        assert re.search(
            r"if\s+not\s+owner_sub\s*:\s*\n\s*raise\s+HTTPException\(\s*status_code\s*=\s*401",
            body,
        ), "must 401 when sub is missing instead of writing owner=''"


class TestMeListProjectsNoMemberFallback:
    def setup_method(self, _method):
        self.src = _read(ROUTERS_ME_PY)

    def test_migration_member_fallback_removed(self):
        m = re.search(
            r"def me_list_projects\([^)]*\)[^:]*:(.*?)return\s+result",
            self.src,
            re.DOTALL,
        )
        assert m, "could not locate me_list_projects body"
        body = m.group(1)
        assert "Migration-period projects without owner are visible" not in body, (
            "the legacy migration-period fallback comment must be gone"
        )
        assert re.search(
            r"if\s+not\s+role\s*:\s*\n(?:.*\n){0,8}?\s*continue",
            body,
        ), "unresolved role must skip the project, not fall back to 'member'"


class TestAdminOwnerlessEndpoint:
    def setup_method(self, _method):
        self.src = _read(ROUTERS_ADMIN_PY)

    def test_endpoint_registered(self):
        assert '@router.get("/api/admin/projects/ownerless")' in self.src, (
            "audit endpoint must be registered so admins can inventory the residue"
        )

    def test_endpoint_requires_admin(self):
        m = re.search(
            r'@router\.get\("/api/admin/projects/ownerless"\)\s*\n'
            r"\s*def\s+admin_list_ownerless_projects\([^)]*\)[^:]*:(.*?)return\s+\{",
            self.src,
            re.DOTALL,
        )
        assert m, "could not locate admin_list_ownerless_projects body"
        body = m.group(1)
        assert "require_admin(user)" in body, (
            "endpoint must gate on _require_admin so stolen user tokens "
            "cannot enumerate ownerless projects"
        )


class TestGetRoleOwnerlessFallOpenRemoved:
    def setup_method(self, _method):
        self.src = _read(APP_PY)

    def test_migration_comment_removed(self):
        assert "Migration: ownerless projects are accessible to all" not in self.src, (
            "the fail-open ownerless->editor fallthrough comment must be gone "
            "(ms-158 / e-5757)"
        )

    def test_get_role_has_no_ownerless_editor_grant(self):
        m = re.search(
            r"def _get_role\([^)]*\)[^:]*:(.*?)\n\n\ndef ",
            self.src,
            re.DOTALL,
        )
        assert m, "could not locate _get_role body"
        body = m.group(1)
        assert not re.search(
            r"if\s+not\s+data\.get\(['\"]owner['\"]\)\s*:\s*\n\s*return\s+['\"]editor['\"]",
            body,
        ), "_get_role must not grant editor to non-members of ownerless projects"


import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import app as app_module


class TestGetRoleOwnerlessDenyByDefault:
    def test_stranger_denied_on_ownerless_project(self, monkeypatch):
        monkeypatch.setattr(app_module, "_auth_enabled", True)
        proj = {"name": "orphan", "members": []}
        assert app_module._get_role(proj, {"sub": "stranger"}) == "", (
            "ownerless project must not grant editor to a non-member"
        )

    def test_stranger_denied_when_owner_is_blank(self, monkeypatch):
        monkeypatch.setattr(app_module, "_auth_enabled", True)
        proj = {"name": "orphan", "owner": "", "members": []}
        assert app_module._get_role(proj, {"sub": "stranger"}) == ""

    def test_member_of_ownerless_project_unaffected(self, monkeypatch):
        monkeypatch.setattr(app_module, "_auth_enabled", True)
        proj = {"name": "orphan",
                "members": [{"user_id": "u2", "role": "editor"}]}
        assert app_module._get_role(proj, {"sub": "u2"}) == "editor"

    def test_owned_project_stranger_still_denied(self, monkeypatch):
        monkeypatch.setattr(app_module, "_auth_enabled", True)
        proj = {"name": "p", "owner": "u1", "members": []}
        assert app_module._get_role(proj, {"sub": "stranger"}) == ""

    def test_dev_mode_unaffected(self, monkeypatch):
        monkeypatch.setattr(app_module, "_auth_enabled", False)
        proj = {"name": "orphan", "members": []}
        assert app_module._get_role(proj, {"sub": "anyone"}) == "owner"


class TestIsMemberPredicate:
    def test_owner_is_member(self):
        assert app_module._is_member({"owner": "u1", "members": []}, "u1") is True

    def test_listed_member_is_member(self):
        proj = {"owner": "u1", "members": [{"user_id": "u2", "role": "editor"}]}
        assert app_module._is_member(proj, "u2") is True

    def test_stranger_is_not_member(self):
        proj = {"owner": "u1", "members": [{"user_id": "u2"}]}
        assert app_module._is_member(proj, "stranger") is False

    def test_ownerless_stranger_is_not_member(self):
        assert app_module._is_member({"members": []}, "stranger") is False
        assert app_module._is_member({"owner": "", "members": []}, "stranger") is False

    def test_ownerless_member_is_member(self):
        proj = {"members": [{"user_id": "u2", "role": "editor"}]}
        assert app_module._is_member(proj, "u2") is True

    def test_empty_uid_is_not_member(self):
        assert app_module._is_member({"owner": "", "members": []}, "") is False
