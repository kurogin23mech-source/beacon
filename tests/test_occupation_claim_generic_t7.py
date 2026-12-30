import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import core
import claim_view as cv


def _project():
    return {
        "profession": "dev",
        "milestones": [{"id": "ms-1", "status": "in_progress"}],
        "operations": [{"id": "op-1", "status": "open"}],
        "release_targets": [
            {"id": "rel-1", "kind": "release", "status": "in_progress",
             "phase": "draft"}],
    }


def test_claim_occupation_stamps_every_target_class():
    data = _project()
    for tid in ("ms-1", "op-1", "rel-1"):
        rec, previous = core.claim_occupation(
            data, tid, session_id="sv-A", machine="m", agent="a")
        assert previous is None
        assert rec["occupation"]["session_id"] == "sv-A"
        assert rec["occupation"]["machine"] == "m"


def test_claim_returns_previous_for_collision_warning():
    data = _project()
    core.claim_occupation(data, "op-1", session_id="sv-A")
    _rec, previous = core.claim_occupation(data, "op-1", session_id="sv-B")
    assert previous is not None and previous["session_id"] == "sv-A"


def test_release_occupation_clears_any_target_class():
    data = _project()
    core.claim_occupation(data, "rel-1", session_id="sv-A")
    rec, released = core.release_occupation(data, "rel-1", reason="close")
    assert released["session_id"] == "sv-A"
    assert "occupation" not in rec
    _rec2, again = core.release_occupation(data, "rel-1")
    assert again is None


def test_claim_not_found_raises():
    data = _project()
    import pytest
    with pytest.raises(ValueError, match="not found"):
        core.claim_occupation(data, "nope-9", session_id="s")


def test_release_leaves_status_untouched():
    data = _project()
    core.claim_occupation(data, "op-1", session_id="sv-A")
    core.release_occupation(data, "op-1", reason="x")
    assert data["operations"][0]["status"] == "open"


def test_claim_view_flags_live_collision_for_non_milestone():
    data = _project()
    core.claim_occupation(data, "op-1", session_id="sv-other")
    core.claim_occupation(data, "rel-1", session_id="sv-other")
    views = cv.build_claim_views(data, live_session_ids=["sv-other"])
    for tid in ("op-1", "rel-1"):
        assert tid in views, tid
        assert views[tid]["flags"]["live_by_others"] is True, tid


def test_milestone_wrappers_delegate_to_generic():
    data = _project()
    _ms, prev = core.milestone_claim_occupation(data, "ms-1", session_id="sv-A")
    assert prev is None
    assert data["milestones"][0]["occupation"]["session_id"] == "sv-A"
    _ms2, released = core.milestone_release_occupation(data, "ms-1")
    assert released["session_id"] == "sv-A"


def test_claim_for_work_is_noop_without_a_session(monkeypatch):
    import commands_shared as cs
    monkeypatch.setattr(cs, "_resolve_session_id", lambda: "")
    data = _project()
    stamped = cs._claim_occupation_for_work(data, "op-1")
    assert stamped is False
    assert "occupation" not in data["operations"][0]


def test_claim_for_work_stamps_when_session_resolves(monkeypatch):
    import commands_shared as cs
    import agent
    monkeypatch.setattr(cs, "_resolve_session_id", lambda: "sv-me")
    monkeypatch.setattr(agent, "get_actor", lambda: {"machine": "m", "agent": "a"})
    data = _project()
    stamped = cs._claim_occupation_for_work(data, "rel-1")
    assert stamped is True
    assert data["release_targets"][0]["occupation"]["session_id"] == "sv-me"


def test_claim_for_work_warns_on_cross_session_collision(monkeypatch, capsys):
    import commands_shared as cs
    import agent
    monkeypatch.setattr(cs, "_resolve_session_id", lambda: "sv-me")
    monkeypatch.setattr(agent, "get_actor", lambda: {})
    data = _project()
    core.claim_occupation(data, "op-1", session_id="sv-other", machine="box")
    stamped = cs._claim_occupation_for_work(data, "op-1")
    assert stamped is True
    assert data["operations"][0]["occupation"]["session_id"] == "sv-me"
    err = capsys.readouterr().err
    assert "occupation" in err and "sv-other"[:8] in err
