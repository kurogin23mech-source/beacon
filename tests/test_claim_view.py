import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import claim_view


def _ms(id="ms-1", **extra):
    base = {"id": id, "title": "Sample", "status": "in_progress"}
    base.update(extra)
    return base


def _occ(session_id="sv-a", machine="mac", agent="claude"):
    return {"session_id": session_id, "machine": machine, "agent": agent,
            "claimed_at": "2026-07-23T00:00:00Z"}


def _focus(session_id="sv-f", machine="mac", agent="claude"):
    return {"session_id": session_id, "machine": machine, "agent": agent,
            "focused_at": "2026-07-24T00:00:00Z"}


class TestSplitAssigneesParity:
    def test_parity_with_core(self):
        import core
        cases = [
            "", None, "alice", "alice,bob", " alice , bob ",
            ["alice", "bob"], ["  ", "carol"], "a,,b", [],
        ]
        for c in cases:
            assert claim_view._split_assignees(c) == core._split_assignees(c), c


class TestSingleView:
    def test_unclaimed_target(self):
        v = claim_view.build_claim_view(_ms())
        assert v["target_id"] == "ms-1"
        assert v["target_kind"] == "milestone"
        assert v["live"] == []
        assert v["assignees"] == []
        assert v["flags"]["unclaimed"] is True
        assert v["flags"]["live"] is False
        assert v["flags"]["assigned"] is False

    def test_live_verified_healthy_by_other(self):
        ms = _ms(occupation=_occ(session_id="sv-other"))
        v = claim_view.build_claim_view(
            ms, live_session_ids={"sv-other"}, my_session_id="sv-me")
        assert v["flags"]["live"] is True
        assert v["flags"]["live_by_others"] is True
        assert v["flags"]["live_by_me"] is False
        assert v["live"][0]["healthy"] is True
        assert v["flags"]["unclaimed"] is False

    def test_live_verified_stale_does_not_count(self):
        ms = _ms(occupation=_occ(session_id="sv-dead"))
        v = claim_view.build_claim_view(
            ms, live_session_ids={"sv-someone-else"}, my_session_id="sv-me")
        assert v["live"][0]["healthy"] is False
        assert v["flags"]["live"] is False
        assert v["flags"]["live_by_others"] is False
        assert v["flags"]["unclaimed"] is True

    def test_live_unverified_local_mode(self):
        ms = _ms(occupation=_occ(session_id="sv-other"))
        v = claim_view.build_claim_view(ms, my_session_id="sv-me")
        assert v["live"][0]["healthy"] is None
        assert v["flags"]["live"] is True
        assert v["flags"]["live_by_others"] is True

    def test_live_by_me(self):
        ms = _ms(occupation=_occ(session_id="sv-me"))
        v = claim_view.build_claim_view(
            ms, live_session_ids={"sv-me"}, my_session_id="sv-me")
        assert v["flags"]["live_by_me"] is True
        assert v["flags"]["live_by_others"] is False

    def test_assignee_layer_me_vs_others(self):
        ms = _ms(assignee="alice,bob")
        v = claim_view.build_claim_view(ms, my_identities={"ALICE"})
        assert v["assignees"] == ["alice", "bob"]
        assert v["flags"]["assigned"] is True
        assert v["flags"]["assigned_to_me"] is True
        assert v["flags"]["assigned_to_others"] is True

    def test_ac6_assignee_fallback_without_live(self):
        ms = _ms(assignee="carol")
        v = claim_view.build_claim_view(
            ms, live_session_ids=set(), my_identities={"me"})
        assert v["flags"]["live"] is False
        assert v["flags"]["assigned"] is True
        assert v["flags"]["unclaimed"] is False


class TestTargetClassAgnostic:
    def test_opportunity_target(self):
        opp = {"id": "opp-3", "label": "Big deal", "assignee": "seller"}
        v = claim_view.build_claim_view(opp, my_identities={"seller"})
        assert v["target_kind"] == "opportunity"
        assert v["label"] == "Big deal"
        assert v["flags"]["assigned_to_me"] is True

    def test_account_target(self):
        acc = {"id": "acc-9", "name": "AcmeCo", "assignee": "rep"}
        v = claim_view.build_claim_view(acc)
        assert v["target_kind"] == "account"
        assert v["label"] == "AcmeCo"


class TestAllTargets:
    def test_build_views_across_collections(self):
        data = {
            "milestones": [_ms("ms-1", occupation=_occ("sv-x")), _ms("ms-2")],
            "opportunities": [{"id": "opp-1", "label": "Deal", "assignee": "s"}],
        }
        views = claim_view.build_claim_views(
            data, live_session_ids={"sv-x"}, my_session_id="sv-x")
        assert set(views) == {"ms-1", "ms-2", "opp-1"}
        assert views["ms-1"]["flags"]["live_by_me"] is True
        assert views["ms-2"]["flags"]["unclaimed"] is True
        assert views["opp-1"]["flags"]["assigned"] is True

    def test_skips_targets_without_id(self):
        data = {"milestones": [{"title": "no id"}, _ms("ms-1")]}
        views = claim_view.build_claim_views(data)
        assert set(views) == {"ms-1"}


class TestConsumerHelpers:
    def test_format_line_empty_when_unclaimed(self):
        v = claim_view.build_claim_view(_ms())
        assert claim_view.format_claim_line(v) == ""

    def test_format_line_live_by_me(self):
        ms = _ms(occupation=_occ("sv-me"))
        v = claim_view.build_claim_view(
            ms, live_session_ids={"sv-me"}, my_session_id="sv-me")
        assert "あなたが作業中" in claim_view.format_claim_line(v)

    def test_format_line_live_by_other_verified(self):
        ms = _ms(occupation=_occ("sv-o", machine="win", agent="codex"))
        v = claim_view.build_claim_view(
            ms, live_session_ids={"sv-o"}, my_session_id="sv-me")
        line = claim_view.format_claim_line(v)
        assert "別セッションが作業中" in line
        assert "win/codex" in line

    def test_format_line_unverified_hedges(self):
        ms = _ms(occupation=_occ("sv-o"))
        v = claim_view.build_claim_view(ms, my_session_id="sv-me")
        assert "liveness 未確認" in claim_view.format_claim_line(v)

    def test_format_line_assignee_without_live(self):
        ms = _ms(assignee="carol")
        v = claim_view.build_claim_view(ms, live_session_ids=set())
        assert "担当 carol (LIVE claimer なし)" == claim_view.format_claim_line(v)

    def test_warns_collision_non_exclusive(self):
        ms = _ms(occupation=_occ("sv-o"))
        v = claim_view.build_claim_view(
            ms, live_session_ids={"sv-o"}, my_session_id="sv-me")
        assert claim_view.claim_warns_collision(v) is True

        ms2 = _ms(occupation=_occ("sv-me"), assignee="me")
        v2 = claim_view.build_claim_view(
            ms2, live_session_ids={"sv-me"}, my_session_id="sv-me",
            my_identities={"me"})
        assert claim_view.claim_warns_collision(v2) is False

    def test_warns_collision_assignee_other(self):
        ms = _ms(assignee="alice")
        v = claim_view.build_claim_view(ms, my_identities={"me"})
        assert claim_view.claim_warns_collision(v) is True


class TestRobustness:
    def test_non_dict_target(self):
        v = claim_view.build_claim_view(None)
        assert v["target_id"] == ""
        assert v["flags"]["unclaimed"] is True

    def test_malformed_occupation_ignored(self):
        ms = _ms(occupation={"machine": "mac"})
        v = claim_view.build_claim_view(ms)
        assert v["live"] == []


class TestFocusLiveSource:
    def test_focus_alone_reads_as_live(self):
        v = claim_view.build_claim_view(
            _ms(), live_session_ids={"sv-f"}, focus_sessions=[_focus("sv-f")],
            my_session_id="sv-me")
        assert v["flags"]["live"] is True
        assert v["flags"]["live_by_others"] is True
        assert v["flags"]["unclaimed"] is False
        assert len(v["live"]) == 1
        assert v["live"][0]["source"] == "focus"
        assert v["live"][0]["healthy"] is True

    def test_focus_detects_live_when_occupation_is_stale(self):
        ms = _ms(occupation=_occ("sv-dead"))
        v = claim_view.build_claim_view(
            ms, live_session_ids={"sv-live"},
            focus_sessions=[_focus("sv-live")], my_session_id="sv-me")
        occ = [e for e in v["live"] if e["source"] == "occupation"][0]
        foc = [e for e in v["live"] if e["source"] == "focus"][0]
        assert occ["healthy"] is False
        assert foc["healthy"] is True
        assert v["flags"]["live"] is True
        assert v["flags"]["live_by_others"] is True

    def test_focus_by_me(self):
        v = claim_view.build_claim_view(
            _ms(), live_session_ids={"sv-me"}, focus_sessions=[_focus("sv-me")],
            my_session_id="sv-me")
        assert v["flags"]["live_by_me"] is True
        assert v["flags"]["live_by_others"] is False

    def test_dedup_same_session_in_both_sources(self):
        ms = _ms(occupation=_occ("sv-x"))
        v = claim_view.build_claim_view(
            ms, live_session_ids={"sv-x"}, focus_sessions=[_focus("sv-x")],
            my_session_id="sv-me")
        assert len(v["live"]) == 1
        assert v["live"][0]["source"] == "occupation"

    def test_focus_ignored_malformed(self):
        v = claim_view.build_claim_view(
            _ms(), live_session_ids=set(),
            focus_sessions=[{}, {"session_id": ""}, None])
        assert v["live"] == []
        assert v["flags"]["unclaimed"] is True

    def test_build_views_routes_focus_by_target_id(self):
        data = {"milestones": [_ms("ms-1"), _ms("ms-2")]}
        directory = {"ms-2": [_focus("sv-f")]}
        views = claim_view.build_claim_views(
            data, live_session_ids={"sv-f"}, focus_directory=directory,
            my_session_id="sv-me")
        assert views["ms-1"]["flags"]["live"] is False
        assert views["ms-2"]["flags"]["live"] is True
        assert views["ms-2"]["live"][0]["source"] == "focus"

    def test_focus_none_is_occupation_only(self):
        ms = _ms(occupation=_occ("sv-o"))
        v = claim_view.build_claim_view(ms, live_session_ids={"sv-o"})
        assert len(v["live"]) == 1
        assert v["live"][0]["source"] == "occupation"

    def test_live_row_uses_source_neutral_as_of(self):
        ms = _ms(occupation=_occ("sv-o"))
        v = claim_view.build_claim_view(
            ms, live_session_ids={"sv-o", "sv-f"},
            focus_sessions=[_focus("sv-f")])
        for e in v["live"]:
            assert "as_of" in e and "claimed_at" not in e
        occ = [e for e in v["live"] if e["source"] == "occupation"][0]
        foc = [e for e in v["live"] if e["source"] == "focus"][0]
        assert occ["as_of"] == "2026-07-23T00:00:00Z"
        assert foc["as_of"] == "2026-07-24T00:00:00Z"

    def test_focus_healthy_cross_checked_not_stamped_on_trust(self):
        v = claim_view.build_claim_view(
            _ms(), live_session_ids={"sv-other"},
            focus_sessions=[_focus("sv-f")])
        foc = [e for e in v["live"] if e["source"] == "focus"][0]
        assert foc["healthy"] is False
        assert v["flags"]["live"] is False

    def test_dedup_same_session_consistent_healthy(self):
        ms = _ms(occupation=_occ("sv-x"))
        v = claim_view.build_claim_view(
            ms, live_session_ids={"sv-x"}, focus_sessions=[_focus("sv-x")])
        assert len(v["live"]) == 1
        assert v["live"][0]["source"] == "occupation"
        assert v["live"][0]["healthy"] is True
        assert v["flags"]["live"] is True


def test_exists_false_forces_not_unclaimed():
    v = claim_view.build_claim_view({"id": "ms-999"}, live_session_ids=set(),
                                    exists=False)
    assert v["exists"] is False
    assert v["flags"]["unclaimed"] is False


def test_exists_true_is_default_and_can_be_unclaimed():
    v = claim_view.build_claim_view({"id": "ms-1"}, live_session_ids=set())
    assert v["exists"] is True
    assert v["flags"]["unclaimed"] is True
