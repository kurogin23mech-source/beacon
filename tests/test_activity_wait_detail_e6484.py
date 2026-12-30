from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import bus_liveness as bl
import working_target as wt


class TestDeriveActivityStateAware:
    def test_declared_wins_even_when_awaiting(self):
        assert wt.derive_activity(
            "レビュー待ち中", head_subject="fix: x",
            state=bl.STATE_AWAITING_HUMAN, state_detail="別の待機") == "レビュー待ち中"

    def test_awaiting_human_uses_wait_detail(self):
        assert wt.derive_activity(
            None, head_subject="feat: last commit",
            state=bl.STATE_AWAITING_HUMAN,
            state_detail="cmd_bus.py の編集許可待ち") == "cmd_bus.py の編集許可待ち"

    def test_awaiting_human_without_detail_is_empty_not_head_subject(self):
        assert wt.derive_activity(
            None, head_subject="Merge pull request #747",
            state=bl.STATE_AWAITING_HUMAN, state_detail="") == ""

    def test_blocked_uses_wait_detail(self):
        assert wt.derive_activity(
            None, head_subject="fix: x", state=bl.STATE_BLOCKED,
            state_detail="外部 API レート制限") == "外部 API レート制限"

    def test_blocked_without_detail_is_empty(self):
        assert wt.derive_activity(
            None, head_subject="fix: x", state=bl.STATE_BLOCKED) == ""

    def test_running_still_uses_head_subject(self):
        assert wt.derive_activity(
            None, head_subject="feat(ms-159): produce D data",
            state=bl.STATE_RUNNING) == "feat(ms-159): produce D data"

    def test_idle_uses_head_subject(self):
        assert wt.derive_activity(
            None, head_subject="last thing", state=bl.STATE_IDLE) == "last thing"

    def test_terminated_uses_head_subject(self):
        assert wt.derive_activity(
            None, head_subject="last thing",
            state=bl.STATE_TERMINATED) == "last thing"

    def test_empty_state_is_backcompat_head_subject(self):
        assert wt.derive_activity(None, head_subject="hs") == "hs"
        assert wt.derive_activity(None, head_subject="hs", state="") == "hs"

    def test_unknown_state_falls_to_head_subject(self):
        assert wt.derive_activity(
            None, head_subject="hs", state=bl.STATE_UNKNOWN) == "hs"

    def test_wait_detail_ignored_for_non_wait_states(self):
        assert wt.derive_activity(
            None, head_subject="hs", state=bl.STATE_RUNNING,
            state_detail="should be ignored") == "hs"


class TestActivityForRowStateAware:
    def _row(self, **over):
        row = {"git": {"head_subject": "feat: last commit"}}
        row.update(over)
        return row

    def test_awaiting_row_shows_state_detail(self):
        row = self._row(state=bl.STATE_AWAITING_HUMAN,
                        state_detail="page.html の編集許可待ち")
        assert wt.activity_for_row(row) == "page.html の編集許可待ち"

    def test_awaiting_row_without_detail_is_empty(self):
        row = self._row(state=bl.STATE_AWAITING_HUMAN)
        assert wt.activity_for_row(row) == ""

    def test_running_row_shows_head_subject(self):
        row = self._row(state=bl.STATE_RUNNING)
        assert wt.activity_for_row(row) == "feat: last commit"

    def test_wait_row_activity_without_kind_is_proxy_not_self_report(self):
        row = self._row(state=bl.STATE_AWAITING_HUMAN, activity="Merge pull request #757",
                        state_detail="選択肢への応答待ち")
        assert wt.activity_for_row(row) == "選択肢への応答待ち"

    def test_stamped_kind_makes_row_activity_authoritative(self):
        row = self._row(state=bl.STATE_AWAITING_HUMAN, activity="明示 activity",
                        activity_kind=wt.ACTIVITY_KIND_WORK,
                        state_detail="使われない")
        assert wt.activity_for_row(row) == "明示 activity"
        assert wt.activity_kind_for_row(row) == wt.ACTIVITY_KIND_WORK

    def test_no_state_row_backcompat(self):
        row = self._row()
        assert wt.activity_for_row(row) == "feat: last commit"


class TestEnrichRowStateAware:
    def test_awaiting_row_enriched_activity_empty(self):
        row = {"session_id": "s1", "state": bl.STATE_AWAITING_HUMAN,
               "git": {"head_subject": "Merge pull request #999"}}
        out = wt.enrich_row(row)
        assert out["activity"] == ""

    def test_awaiting_row_enriched_activity_detail(self):
        row = {"session_id": "s1", "state": bl.STATE_AWAITING_HUMAN,
               "state_detail": "cmd_bus.py の編集許可待ち",
               "git": {"head_subject": "Merge pull request #999"}}
        out = wt.enrich_row(row)
        assert out["activity"] == "cmd_bus.py の編集許可待ち"


class TestDeriveActivityKind:
    def test_awaiting_human_is_wait(self):
        assert wt.derive_activity_kind(
            None, state=bl.STATE_AWAITING_HUMAN) == wt.ACTIVITY_KIND_WAIT

    def test_blocked_is_wait(self):
        assert wt.derive_activity_kind(
            None, state=bl.STATE_BLOCKED) == wt.ACTIVITY_KIND_WAIT

    def test_running_is_work(self):
        assert wt.derive_activity_kind(
            None, state=bl.STATE_RUNNING) == wt.ACTIVITY_KIND_WORK

    def test_idle_is_work(self):
        assert wt.derive_activity_kind(
            None, state=bl.STATE_IDLE) == wt.ACTIVITY_KIND_WORK

    def test_unknown_is_work_not_a_third_kind(self):
        assert wt.derive_activity_kind(
            None, state=bl.STATE_UNKNOWN) == wt.ACTIVITY_KIND_WORK

    def test_empty_state_is_work(self):
        assert wt.derive_activity_kind(None, state="") == wt.ACTIVITY_KIND_WORK

    def test_declared_activity_is_work_even_when_waiting(self):
        assert wt.derive_activity_kind(
            "手動で調査中", state=bl.STATE_AWAITING_HUMAN) == wt.ACTIVITY_KIND_WORK


class TestActivityKindForRow:
    def test_awaiting_row_is_wait(self):
        row = {"state": bl.STATE_AWAITING_HUMAN,
               "git": {"head_subject": "feat: x"}}
        assert wt.activity_kind_for_row(row) == wt.ACTIVITY_KIND_WAIT

    def test_running_row_is_work(self):
        row = {"state": bl.STATE_RUNNING}
        assert wt.activity_kind_for_row(row) == wt.ACTIVITY_KIND_WORK

    def test_wait_row_activity_without_stamped_kind_is_wait(self):
        row = {"state": bl.STATE_AWAITING_HUMAN, "activity": "明示"}
        assert wt.activity_kind_for_row(row) == wt.ACTIVITY_KIND_WAIT

    def test_stamped_kind_is_authoritative_over_state(self):
        row = {"state": bl.STATE_AWAITING_HUMAN, "activity": "明示",
               "activity_kind": wt.ACTIVITY_KIND_WORK}
        assert wt.activity_kind_for_row(row) == wt.ACTIVITY_KIND_WORK

    def test_enrich_row_stamps_kind_wait_for_empty_waiting(self):
        row = {"session_id": "s1", "state": bl.STATE_AWAITING_HUMAN,
               "git": {"head_subject": "Merge pull request #999"}}
        out = wt.enrich_row(row)
        assert out["activity"] == ""
        assert out["activity_kind"] == wt.ACTIVITY_KIND_WAIT

    def test_enrich_row_stamps_kind_work_for_running(self):
        row = {"session_id": "s1", "state": bl.STATE_RUNNING,
               "git": {"head_subject": "feat: y"}}
        out = wt.enrich_row(row)
        assert out["activity_kind"] == wt.ACTIVITY_KIND_WORK
