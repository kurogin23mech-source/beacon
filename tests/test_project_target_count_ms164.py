import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import occupation


def test_counts_dev_milestones():
    data = {"milestones": [
        {"id": "ms-1", "status": "in_progress", "title": "a"},
        {"id": "ms-2", "status": "done", "title": "b"},
    ]}
    assert occupation.project_target_count(data) == 2


def test_counts_sales_opportunities_not_milestones():
    data = {"profession": "sales", "opportunities": [
        {"id": "opp-1", "status": "in_progress"},
        {"id": "opp-2", "status": "in_progress"},
        {"id": "opp-3", "status": "won"},
    ]}
    n = occupation.project_target_count(data)
    assert n >= 3


def test_empty_project_is_zero():
    assert occupation.project_target_count({}) == 0
    assert occupation.project_target_count({"milestones": []}) == 0


def test_malformed_returns_zero_not_raise():
    assert occupation.project_target_count({"milestones": "not-a-list"}) == 0
