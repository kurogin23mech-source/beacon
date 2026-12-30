from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import master_binding as mb


def test_default_binding_derives_org_from_owner():
    proj = {"owner": "u1"}
    b = mb.resolve_master_binding(proj)
    assert b["system"] == "beacon-default"
    assert b["org_id"] == "org-p-u1"
    assert mb.MASTER_BINDING_FIELD not in proj


def test_default_binding_prefers_explicit_org_id():
    proj = {"owner": "u1", "org_id": "org-t-team9"}
    assert mb.master_binding_org_id(proj) == "org-t-team9"


def test_owner_less_project_has_empty_org():
    assert mb.master_binding_org_id({}) == ""
    assert mb.is_beacon_default({})


def test_explicit_binding_overrides_derivation():
    proj = {"owner": "u1", "master_binding": {"system": "salesforce", "org_id": "org-t-x"}}
    b = mb.resolve_master_binding(proj)
    assert b == {"system": "salesforce", "org_id": "org-t-x"}
    assert not mb.is_beacon_default(proj)


def test_partial_binding_fills_missing_side_from_default():
    proj = {"owner": "u1", "master_binding": {"system": "hubspot"}}
    b = mb.resolve_master_binding(proj)
    assert b["system"] == "hubspot"
    assert b["org_id"] == "org-p-u1"


def test_ensure_writes_default_binding():
    proj = {"owner": "u1"}
    b = mb.ensure_master_binding(proj)
    assert proj["master_binding"] == b == {"system": "beacon-default", "org_id": "org-p-u1"}


def test_ensure_is_idempotent_on_existing():
    proj = {"owner": "u1", "master_binding": {"system": "salesforce", "org_id": "org-t-x"}}
    b1 = mb.ensure_master_binding(proj)
    b2 = mb.ensure_master_binding(proj)
    assert b1 == b2 == {"system": "salesforce", "org_id": "org-t-x"}


def test_set_binding_updates_only_given_side():
    proj = {"owner": "u1"}
    mb.set_master_binding(proj, system="salesforce")
    assert proj["master_binding"] == {"system": "salesforce", "org_id": "org-p-u1"}
    mb.set_master_binding(proj, org_id="org-t-z")
    assert proj["master_binding"] == {"system": "salesforce", "org_id": "org-t-z"}


def test_set_binding_rejects_empty_system():
    proj = {}
    mb.set_master_binding(proj, system="")
    assert proj["master_binding"]["system"] == "beacon-default"


def test_module_is_wired_to_production():
    assert getattr(mb, "WIRED_TO_PRODUCTION", "missing") is True


def _production_sources() -> list[str]:
    lib_dir = REPO / "lib"
    server_dir = REPO / "server"
    paths = [lib_dir / "commands.py", server_dir / "app.py"]
    return [p.read_text(encoding="utf-8") for p in paths if p.exists()]


def test_master_binding_is_wired_into_production():
    server_src = (REPO / "server" / "routers_projects.py").read_text(encoding="utf-8")
    assert "master_binding" in server_src, (
        "server/routers_projects.py の ingest から master_binding 参照が消えた。"
        "未配線に戻すなら本テストと WIRED_TO_PRODUCTION マーカーを併せて更新すること。"
    )
    assert "resolve_master_binding" in server_src
