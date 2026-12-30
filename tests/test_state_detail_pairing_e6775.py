from __future__ import annotations

import bus_liveness
import working_target


class TestCanonicalSet:
    def test_wait_states_are_awaiting_human_and_blocked(self):
        assert bus_liveness.WAIT_DETAIL_STATES == frozenset(
            {bus_liveness.STATE_AWAITING_HUMAN, bus_liveness.STATE_BLOCKED})

    def test_consumer_reuses_the_canonical_set_not_a_copy(self):
        assert working_target._WAIT_DETAIL_STATES is bus_liveness.WAIT_DETAIL_STATES

    def test_consumer_does_not_redefine_the_set(self):
        from pathlib import Path
        src = (Path(working_target.__file__)).read_text(encoding="utf-8")
        assert "frozenset({\n    bus_liveness.STATE_AWAITING_HUMAN" not in src, (
            "消費側が待ち状態の集合を再定義している (定義が 2 箇所になる)")

    def test_predicate_matches_the_set(self):
        for s in bus_liveness.ALL_STATES:
            assert bus_liveness.state_carries_wait_detail(s) == (
                s in bus_liveness.WAIT_DETAIL_STATES)


class TestDetailForDeclaration:
    def test_non_wait_state_clears_the_stale_detail(self):
        assert bus_liveness.state_detail_for_declaration(
            "running", "Claude needs your permission") == ""

    def test_every_non_wait_state_clears(self):
        for s in sorted(bus_liveness.ALL_STATES - bus_liveness.WAIT_DETAIL_STATES):
            assert bus_liveness.state_detail_for_declaration(s, "残骸") == "", s

    def test_wait_state_detail_passes_through(self):
        assert bus_liveness.state_detail_for_declaration(
            "awaiting_human", "Claude needs your permission") \
            == "Claude needs your permission"
        assert bus_liveness.state_detail_for_declaration(
            "blocked", "外部要因で停止") == "外部要因で停止"

    def test_wait_state_without_detail_stays_empty(self):
        assert bus_liveness.state_detail_for_declaration("awaiting_human", None) == ""
        assert bus_liveness.state_detail_for_declaration("awaiting_human", "") == ""

    def test_no_declaration_touches_nothing(self):
        for missing in (None, "", 0):
            assert bus_liveness.state_detail_for_declaration(missing, "本物の待ち") is None


class TestServerWiring:
    @classmethod
    def setup_class(cls):
        from pathlib import Path
        cls.src = (Path(bus_liveness.__file__).resolve().parents[1]
                   / "server" / "routers_projects.py").read_text(encoding="utf-8")

    def test_upsert_applies_the_invariant(self):
        assert "bus_liveness.state_detail_for_declaration(" in self.src, (
            "保存口が不変条件を適用していない = 古い待機内容が残り続ける")
        i = self.src.index("bus_liveness.state_detail_for_declaration(")
        block = self.src[i:i + 300]
        assert 'payload["state_detail"] = ' in block, (
            "判定結果を payload に書いていない = 判定が走るだけで行は直らない")

    def test_applied_inside_the_session_upsert(self):
        i = self.src.index("def upsert_session(")
        j = self.src.index("def upsert_session_log(")
        assert i < self.src.index("bus_liveness.state_detail_for_declaration(") < j

    def test_none_result_does_not_write(self):
        i = self.src.index("bus_liveness.state_detail_for_declaration(")
        block = self.src[i:i + 300]
        assert "is not None" in block, (
            "宣言なしでも payload を書いている = 本物の待機内容を消す")
