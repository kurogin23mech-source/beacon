from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import sales_entities as se
import target_disclosure as td
import disclosure


def _project(owner="u1"):
    return {"owner": owner, "accounts": []}


def test_account_add_sets_owner_org_and_empty_links():
    data = _project(owner="u1")
    acc_id = se.account_add(data, "取引先A", phase="リード")
    acc = se.find_account(data, acc_id)
    assert acc[disclosure.OWNER_ORG_FIELD] == "org-p-u1"
    assert acc[disclosure.PROJECT_LINKS_FIELD] == []


def test_account_add_explicit_owner_org_wins():
    data = _project(owner="u1")
    acc_id = se.account_add(data, "取引先B", phase="リード", owner_org_id="org-team-9")
    acc = se.find_account(data, acc_id)
    assert acc[disclosure.OWNER_ORG_FIELD] == "org-team-9"


def test_home_read_is_unchanged_even_without_links():
    data = _project()
    se.account_add(data, "A", phase="リード")
    se.account_add(data, "B", phase="リード")
    visible = se.accounts_disclosable_from(data["accounts"], "proj-home", is_home=True)
    assert len(visible) == 2


def test_cross_project_unlinked_is_invisible_failclosed():
    data = _project()
    se.account_add(data, "A", phase="リード")
    visible = se.accounts_disclosable_from(data["accounts"], "proj-dev", is_home=False)
    assert visible == []


def test_cross_project_linked_is_visible():
    data = _project()
    acc_id = se.account_add(data, "A", phase="リード")
    assert td.disclose_target(data, acc_id, "proj-dev") is True
    visible = se.accounts_disclosable_from(data["accounts"], "proj-dev", is_home=False)
    assert len(visible) == 1
    assert visible[0]["id"] == acc_id
    assert se.accounts_disclosable_from(data["accounts"], "proj-other", is_home=False) == []


def test_unlink_revokes_immediately():
    data = _project()
    acc_id = se.account_add(data, "A", phase="リード")
    td.disclose_target(data, acc_id, "proj-dev")
    assert len(se.accounts_disclosable_from(data["accounts"], "proj-dev")) == 1
    assert td.undisclose_target(data, acc_id, "proj-dev") is True
    assert se.accounts_disclosable_from(data["accounts"], "proj-dev") == []


def test_link_is_idempotent_and_identity_not_duplicated():
    data = _project()
    acc_id = se.account_add(data, "A", phase="リード")
    assert td.disclose_target(data, acc_id, "proj-dev") is True
    assert td.disclose_target(data, acc_id, "proj-dev") is False
    assert len(data["accounts"]) == 1
    assert set(se.find_account(data, acc_id)[disclosure.PROJECT_LINKS_FIELD]) == {"proj-dev"}


def test_link_unknown_account_raises():
    data = _project()
    try:
        td.disclose_target(data, "acc-999", "proj-x")
        assert False, "expected ValueError"
    except ValueError:
        pass
