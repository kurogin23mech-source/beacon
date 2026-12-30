import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import cmd_claim
import claim_view


REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

CONSUMER_FLAG_KEYS = {
    "live", "live_by_me", "live_by_others",
    "assigned", "assigned_to_me", "assigned_to_others",
    "unclaimed",
}


def _mixed_project():
    return {
        "milestones": [
            {"id": "ms-1", "title": "A", "assignee": "bob",
             "occupation": {"session_id": "sv-bob", "machine": "win",
                            "agent": "codex", "claimed_at": "2026-07-23T00:00:00Z"}},
            {"id": "ms-2", "title": "B", "assignee": "me"},
            {"id": "ms-3", "title": "C"},
            {"id": "ms-4", "title": "D",
             "occupation": {"session_id": "sv-me", "machine": "mac",
                            "agent": "claude", "claimed_at": "2026-07-23T00:00:00Z"}},
        ],
        "opportunities": [
            {"id": "opp-1", "label": "Deal", "assignee": "seller"},
            {"id": "opp-2", "label": "Mine", "assignee": "me"},
        ],
        "accounts": [
            {"id": "acc-1", "name": "Acme", "assignee": "rep"},
        ],
    }


class TestNonExclusiveGuarantee:
    def test_public_surface_has_no_block_path(self):
        forbidden = ("block", "forbid", "reject", "lock", "deny",
                     "remove", "release", "acquire", "take", "reserve")
        public = [n for n in dir(claim_view) if not n.startswith("_")]
        offenders = [n for n in public
                     if any(tok in n.lower() for tok in forbidden)]
        assert offenders == [], f"non-exclusive surface gained a gate: {offenders}"

    def test_collision_configs_only_advise(self):
        data = _mixed_project()
        views = claim_view.build_claim_views(
            data, live_session_ids={"sv-bob", "sv-me"},
            my_session_id="sv-me", my_identities={"me"})
        for tid, view in views.items():
            advice = claim_view.claim_warns_collision(view)
            assert advice in (True, False)
            assert view["target_id"] == tid

    def test_warns_but_target_still_actionable(self):
        data = _mixed_project()
        views = claim_view.build_claim_views(
            data, live_session_ids={"sv-bob"}, my_session_id="sv-me",
            my_identities={"me"})
        v = views["ms-1"]
        assert claim_view.claim_warns_collision(v) is True
        assert v["flags"]["live_by_others"] is True
        assert v["flags"]["assigned_to_others"] is True
        assert v["flags"]["unclaimed"] is False
        assert claim_view.format_claim_line(v)


class TestTwoLayerFallbackAcrossClasses:
    def test_fallback_verified_no_live(self):
        data = _mixed_project()
        views = claim_view.build_claim_views(
            data, live_session_ids=set(), my_identities={"me"})
        for tid in ("ms-1", "opp-1", "acc-1"):
            v = views[tid]
            assert v["flags"]["live"] is False, tid
            assert v["flags"]["assigned"] is True, tid
            assert v["flags"]["unclaimed"] is False, tid
        assert views["ms-3"]["flags"]["unclaimed"] is True

    def test_fallback_is_class_agnostic(self):
        data = _mixed_project()
        views = claim_view.build_claim_views(data, live_session_ids=set())
        assert views["ms-2"]["target_kind"] == "milestone"
        assert views["opp-2"]["target_kind"] == "opportunity"
        assert views["ms-2"]["flags"]["unclaimed"] is False
        assert views["opp-2"]["flags"]["unclaimed"] is False


class TestConsumerFlagContract:
    def test_every_view_carries_the_contract(self):
        data = _mixed_project()
        for live in (None, set(), {"sv-bob", "sv-me"}):
            views = claim_view.build_claim_views(
                data, live_session_ids=live, my_session_id="sv-me",
                my_identities={"me"})
            for view in views.values():
                assert CONSUMER_FLAG_KEYS <= set(view["flags"]), (
                    live, set(view["flags"]))
                assert all(isinstance(view["flags"][k], bool)
                           for k in CONSUMER_FLAG_KEYS)


class TestUnverifiedLivenessPath:
    def test_unverified_hedges_not_blocks(self):
        data = _mixed_project()
        views = claim_view.build_claim_views(
            data, live_session_ids=None, my_session_id="sv-me",
            my_identities={"me"})
        v = views["ms-1"]
        assert v["live"][0]["healthy"] is None
        assert v["flags"]["live_by_others"] is True
        assert claim_view.claim_warns_collision(v) is True


class TestCmdClaimViewIOShell:
    def _load_commands(self, monkeypatch, fixture, *, live_ids=None,
                       focus_directory=None):
        sys.path.insert(0, os.path.join(REPO_ROOT, "lib"))
        import commands
        monkeypatch.setattr(cmd_claim, "load_project", lambda: fixture)
        monkeypatch.setattr(cmd_claim, "_resolve_session_id", lambda: "sv-me")
        monkeypatch.setattr(
            cmd_claim, "_resolve_healthy_session_ids", lambda: live_ids)
        monkeypatch.setattr(
            cmd_claim, "_resolve_focus_directory", lambda _live: focus_directory)
        return commands

    def test_all_targets_json(self, monkeypatch, capsys):
        fixture = {
            "name": "smoke", "profession": "dev",
            "milestones": [
                {"id": "ms-1", "title": "Foo", "assignee": "someone"},
                {"id": "ms-2", "title": "Bar"},
            ],
        }
        commands = self._load_commands(monkeypatch, fixture, live_ids=None)
        monkeypatch.setenv("BEACON_JSON", "1")
        monkeypatch.delenv("BEACON_CLAIM_TARGET_ID", raising=False)
        monkeypatch.delenv("BEACON_CLAIM_TARGET_KIND", raising=False)
        commands.cmd_claim_view()
        views = json.loads(capsys.readouterr().out)
        assert set(views) == {"ms-1", "ms-2"}
        assert CONSUMER_FLAG_KEYS <= set(views["ms-1"]["flags"])
        assert views["ms-1"]["flags"]["assigned"] is True
        assert views["ms-1"]["flags"]["unclaimed"] is False
        assert views["ms-2"]["flags"]["unclaimed"] is True

    def test_single_target_json(self, monkeypatch, capsys):
        fixture = {
            "name": "smoke", "profession": "dev",
            "milestones": [{"id": "ms-1", "title": "Foo", "assignee": "someone"}],
        }
        commands = self._load_commands(monkeypatch, fixture, live_ids=set())
        monkeypatch.setenv("BEACON_JSON", "1")
        monkeypatch.setenv("BEACON_CLAIM_TARGET_ID", "ms-1")
        monkeypatch.setenv("BEACON_CLAIM_TARGET_KIND", "ms")
        commands.cmd_claim_view()
        view = json.loads(capsys.readouterr().out)
        assert view["target_id"] == "ms-1"
        assert CONSUMER_FLAG_KEYS <= set(view["flags"])
        assert view["flags"]["assigned"] is True

    def test_missing_target_is_not_unclaimed(self, monkeypatch, capsys):
        fixture = {"name": "smoke", "profession": "dev", "milestones": []}
        commands = self._load_commands(monkeypatch, fixture, live_ids=set())
        monkeypatch.setenv("BEACON_JSON", "1")
        monkeypatch.setenv("BEACON_CLAIM_TARGET_ID", "ms-999")
        monkeypatch.setenv("BEACON_CLAIM_TARGET_KIND", "ms")
        commands.cmd_claim_view()
        view = json.loads(capsys.readouterr().out)
        assert view["target_id"] == "ms-999"
        assert view["exists"] is False
        assert view["flags"]["unclaimed"] is False

    def test_focus_directory_flows_through_shell(self, monkeypatch, capsys):
        fixture = {
            "name": "smoke", "profession": "dev",
            "milestones": [{"id": "ms-1", "title": "Foo"}],
        }
        commands = self._load_commands(
            monkeypatch, fixture, live_ids={"sv-other"},
            focus_directory={"ms-1": [{
                "session_id": "sv-other", "machine": "mac",
                "agent": "claude", "focused_at": "2026-07-24T00:00:00Z"}]},
        )
        monkeypatch.setenv("BEACON_JSON", "1")
        monkeypatch.delenv("BEACON_CLAIM_TARGET_ID", raising=False)
        monkeypatch.delenv("BEACON_CLAIM_TARGET_KIND", raising=False)
        commands.cmd_claim_view()
        views = json.loads(capsys.readouterr().out)
        assert views["ms-1"]["flags"]["live"] is True
        assert views["ms-1"]["flags"]["live_by_others"] is True
        assert views["ms-1"]["flags"]["unclaimed"] is False
        assert views["ms-1"]["live"][0]["source"] == "focus"

    def test_missing_target_reads_focus(self, monkeypatch, capsys):
        fixture = {"name": "smoke", "profession": "dev", "milestones": []}
        commands = self._load_commands(
            monkeypatch, fixture, live_ids={"sv-other"},
            focus_directory={"ms-7": [{
                "session_id": "sv-other", "machine": "mac",
                "agent": "claude", "focused_at": "2026-07-24T00:00:00Z"}]},
        )
        monkeypatch.setenv("BEACON_JSON", "1")
        monkeypatch.setenv("BEACON_CLAIM_TARGET_ID", "ms-7")
        monkeypatch.setenv("BEACON_CLAIM_TARGET_KIND", "ms")
        commands.cmd_claim_view()
        view = json.loads(capsys.readouterr().out)
        assert view["flags"]["live"] is True
        assert view["live"][0]["source"] == "focus"

    def test_focus_source_status_disclosed(self, monkeypatch, capsys):
        fixture = {"name": "smoke", "profession": "dev",
                   "milestones": [{"id": "ms-1", "title": "Foo"}]}
        commands = self._load_commands(
            monkeypatch, fixture, live_ids={"sv-x"}, focus_directory=None)
        monkeypatch.setenv("BEACON_JSON", "1")
        monkeypatch.delenv("BEACON_CLAIM_TARGET_ID", raising=False)
        monkeypatch.delenv("BEACON_CLAIM_TARGET_KIND", raising=False)
        commands.cmd_claim_view()
        views = json.loads(capsys.readouterr().out)
        assert views["ms-1"]["focus_source"] == "unavailable"


class TestInvertFocusDirectory:
    def _load(self):
        sys.path.insert(0, os.path.join(REPO_ROOT, "lib"))
        import commands
        return commands

    def test_inverts_by_focus_milestone(self):
        commands = self._load()
        sessions = [
            {"session_id": "sv-a", "focus": {"milestone": {"id": "ms-1"}},
             "actor": {"machine": "mac", "agent": "claude"},
             "last_heartbeat_at": "2026-07-24T00:00:00Z"},
            {"session_id": "sv-b", "focus": {"milestone": {"id": "ms-1"}},
             "actor": {"machine": "win", "agent": "codex"},
             "last_heartbeat_at": "2026-07-24T00:01:00Z"},
        ]
        out = cmd_claim._invert_focus_directory(sessions)
        assert set(out) == {"ms-1"}
        assert {e["session_id"] for e in out["ms-1"]} == {"sv-a", "sv-b"}
        assert out["ms-1"][0]["machine"] == "mac"

    def test_skips_sessions_without_focus_or_sid(self):
        commands = self._load()
        sessions = [
            {"session_id": "sv-a"},
            {"focus": {"milestone": {"id": "ms-1"}}},
            {"session_id": "sv-c", "focus": {}},
            None,
        ]
        assert cmd_claim._invert_focus_directory(sessions) == {}

    def test_falls_back_to_last_active_for_timestamp(self):
        commands = self._load()
        sessions = [{"session_id": "sv-a",
                     "focus": {"milestone": {"id": "ms-2"}},
                     "last_active": "2026-07-24T09:00:00Z"}]
        out = cmd_claim._invert_focus_directory(sessions)
        assert out["ms-2"][0]["focused_at"] == "2026-07-24T09:00:00Z"
