from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import principal
import disclosure
import org


def test_client_effective_is_capped_by_participation():
    p = principal.make_principal("u1", "org-1",
                                 declared_scope=["p1", "p2", "p3"])
    eff = principal.client_effective_scope(p, participation={"p1", "p2"})
    assert eff == {"p1", "p2"}


def test_client_declared_scope_narrows():
    p = principal.make_principal("u1", declared_scope=["p1"])
    eff = principal.client_effective_scope(p, participation={"p1", "p2"})
    assert eff == {"p1"}


def test_client_focus_narrows_to_single_project():
    p = principal.make_principal("u1", focus="p2")
    eff = principal.client_effective_scope(p, participation={"p1", "p2", "p3"})
    assert eff == {"p2"}


def test_client_focus_on_non_participated_project_yields_empty():
    p = principal.make_principal("u1", focus="pX")
    eff = principal.client_effective_scope(p, participation={"p1"})
    assert eff == set()


def test_declared_none_means_unconstrained():
    p = principal.make_principal("u1", declared_scope=None)
    assert principal.client_effective_scope(p, {"p1", "p2"}) == {"p1", "p2"}
    p_empty = principal.make_principal("u1", declared_scope=[])
    assert principal.client_effective_scope(p_empty, {"p1", "p2"}) == set()


def test_backend_effective_is_min_of_three():
    eff = principal.backend_effective_scope(
        service_grant={"p1", "p2", "p3"},
        work_unit_scope={"p1", "p2"},
        originating_scope={"p2", "p3"},
    )
    assert eff == {"p2"}


def test_backend_cannot_exceed_originating_principal():
    eff = principal.backend_effective_scope(
        service_grant={"p1", "p2", "p3", "p9"},
        work_unit_scope={"p1", "p2", "p3"},
        originating_scope={"p1"},
    )
    assert eff == {"p1"}


def test_backend_missing_component_is_fail_closed():
    assert principal.backend_effective_scope({"p1"}, set(), {"p1"}) == set()


def test_effective_scope_facade_routes_by_agent_kind():
    client = principal.make_principal("u1", agent_kind=principal.AGENT_CLIENT)
    assert principal.effective_scope(client, participation={"p1"}) == {"p1"}
    backend = principal.make_principal("svc", agent_kind=principal.AGENT_BACKEND)
    assert principal.effective_scope(
        backend, service_grant={"p1", "p2"},
        work_unit_scope={"p1"}, originating_scope={"p1", "p2"}) == {"p1"}


def test_make_principal_rejects_bad_agent_kind():
    with pytest.raises(ValueError):
        principal.make_principal("u1", agent_kind="daemon")


def test_can_access_project():
    assert principal.can_access_project({"p1", "p2"}, "p1") is True
    assert principal.can_access_project({"p1"}, "p2") is False
    assert principal.can_access_project(set(), "p1") is False


def _account(links):
    return {"id": "acc-1", disclosure.OWNER_ORG_FIELD: "org-1",
            disclosure.PROJECT_LINKS_FIELD: list(links), "name": "取引先A"}


def test_disclose_requires_participation_in_a_linked_project():
    acc = _account(["p1", "p2"])
    assert disclosure.can_disclose(acc, {"p1"}) is True
    assert disclosure.can_disclose(acc, {"p3"}) is False


def test_unlinked_resource_is_disclosed_to_nobody():
    assert disclosure.can_disclose(_account([]), {"p1", "p2", "p3"}) is False


def test_filter_disclosable_only_returns_visible():
    resources = [_account(["p1"]), _account(["p2"]), _account([])]
    visible = disclosure.filter_disclosable(resources, {"p1"})
    assert len(visible) == 1
    assert visible[0][disclosure.PROJECT_LINKS_FIELD] == ["p1"]


def test_revocation_is_immediate_at_query_time():
    acc = _account(["p1"])
    eff_before = {"p1"}
    assert disclosure.can_disclose(acc, eff_before) is True
    eff_after = set()
    assert disclosure.can_disclose(acc, eff_after) is False


def test_relink_keeps_identity_only_changes_links():
    acc = _account(["p1"])
    original_id = acc["id"]
    assert disclosure.link_resource_to_project(acc, "p2") is True
    assert disclosure.unlink_resource_from_project(acc, "p1") is True
    assert acc["id"] == original_id
    assert acc[disclosure.OWNER_ORG_FIELD] == "org-1"
    assert set(acc[disclosure.PROJECT_LINKS_FIELD]) == {"p2"}


def test_link_and_unlink_are_idempotent_noops():
    acc = _account(["p1"])
    assert disclosure.link_resource_to_project(acc, "p1") is False
    assert disclosure.unlink_resource_from_project(acc, "pX") is False


def test_external_guest_sees_only_invited_project():
    o = org.build_personal_org("owner", now="2026-07-21T00:00:00+00:00")
    guest = "guest-user"
    assert org.is_external_guest(o, guest, participates_in_project=True) is True
    assert org.is_org_member(o, guest) is False
    shared = _account(["p-shared"])
    other = _account(["p-internal"])
    guest_participation = {"p-shared"}
    assert disclosure.can_disclose(shared, guest_participation) is True
    assert disclosure.can_disclose(other, guest_participation) is False


def test_org_member_is_not_a_guest():
    o = org.build_personal_org("owner", now="2026-07-21T00:00:00+00:00")
    assert org.is_external_guest(o, "owner", participates_in_project=True) is False


def test_inter_agent_filters_by_requester_participation():
    all_accounts = [_account(["p-sales"]), _account(["p-sales2"])]
    dev_only_participation = {"p-dev"}
    out = disclosure.compose_inter_agent_disclosure(all_accounts, dev_only_participation)
    assert out == []


def test_inter_agent_composes_with_sensitivity_gate():
    accounts = [_account(["p1"]), _account(["p1"])]
    accounts[0]["sensitive"] = True
    gate = lambda r: not r.get("sensitive")
    out = disclosure.compose_inter_agent_disclosure(
        accounts, {"p1"}, sensitivity_gate=gate)
    assert len(out) == 1
    assert out[0].get("sensitive") is not True
