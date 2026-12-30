from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

import bus_liveness

POLL_LIMIT = 1800
NO_HISTORY_LIMIT = 10800


def _suppress(ws_live=True, poll_healthy=False, has_history=False,
              ages=(None,), session_age=None):
    return bus_liveness.ws_only_liveness_suppression(
        ws_live=ws_live,
        poll_healthy=poll_healthy,
        has_poll_history=has_history,
        evidence_ages_seconds=ages,
        max_age_seconds=POLL_LIMIT,
        max_age_seconds_no_history=NO_HISTORY_LIMIT,
        session_age_seconds=session_age,
    )


class TestScope:
    def test_poll_healthy_is_never_touched(self):
        assert _suppress(poll_healthy=True, ages=(None,), session_age=10**6) is None

    @pytest.mark.parametrize("ws_live", [False, None])
    def test_not_ws_live_is_never_touched(self, ws_live):
        assert _suppress(ws_live=ws_live, ages=(None,), session_age=10**6) is None


class TestObservedZombie:
    def test_orphan_with_no_poll_history_is_suppressed(self):
        assert _suppress(
            has_history=False, ages=(None, 500 * 3600, 500 * 3600),
            session_age=25 * 86400,
        ) == bus_liveness.WS_SUPPRESS_NO_EVIDENCE

    def test_no_evidence_at_all_on_an_old_session_is_suppressed(self):
        assert _suppress(
            has_history=False, ages=(None, None, None), session_age=25 * 86400,
        ) == bus_liveness.WS_SUPPRESS_NO_EVIDENCE


class TestExistingGuardPreserved:
    def test_poll_history_stale_keeps_the_original_reason(self):
        assert _suppress(
            has_history=True, ages=(POLL_LIMIT + 1, None, None),
            session_age=10**6,
        ) == bus_liveness.WS_SUPPRESS_POLL_STALE
        assert bus_liveness.WS_SUPPRESS_POLL_STALE == "ws-zombie-poll-stale"

    def test_poll_history_within_limit_is_saved(self):
        assert _suppress(
            has_history=True, ages=(POLL_LIMIT - 1, None, None), session_age=10**6,
        ) is None


class TestFailsTowardSavingTheRow:
    def test_boundary_age_is_saved(self):
        assert _suppress(
            has_history=True, ages=(POLL_LIMIT,), session_age=10**6) is None
        assert _suppress(
            has_history=False, ages=(NO_HISTORY_LIMIT,), session_age=10**6) is None

    def test_one_fresh_evidence_source_saves_the_row(self):
        assert _suppress(
            has_history=False, ages=(None, 5, 500 * 3600), session_age=25 * 86400,
        ) is None

    def test_young_session_is_not_judged(self):
        assert _suppress(
            has_history=False, ages=(None, None, None), session_age=3) is None

    def test_no_history_gets_the_longer_grace(self):
        assert _suppress(
            has_history=False, ages=(None, POLL_LIMIT + 60, None),
            session_age=10**6,
        ) is None
        assert _suppress(
            has_history=False, ages=(None, NO_HISTORY_LIMIT + 60, None),
            session_age=10**6,
        ) == bus_liveness.WS_SUPPRESS_NO_EVIDENCE

    @pytest.mark.parametrize("limit", [None, 0, -1])
    def test_misconfigured_threshold_does_nothing(self, limit):
        assert bus_liveness.ws_only_liveness_suppression(
            ws_live=True, poll_healthy=False, has_poll_history=True,
            evidence_ages_seconds=(10**6,), max_age_seconds=limit,
            max_age_seconds_no_history=limit, session_age_seconds=10**6) is None

    def test_empty_evidence_tuple_and_none_are_handled(self):
        assert _suppress(has_history=True, ages=(), session_age=10**6) \
            == bus_liveness.WS_SUPPRESS_POLL_STALE
        assert _suppress(has_history=True, ages=None, session_age=10**6) \
            == bus_liveness.WS_SUPPRESS_POLL_STALE


class TestKeywordOnly:
    def test_positional_call_is_refused(self):
        with pytest.raises(TypeError):
            bus_liveness.ws_only_liveness_suppression(
                True, False, True, (10**6,), POLL_LIMIT)

    def test_keyword_call_works(self):
        assert bus_liveness.ws_only_liveness_suppression(
            ws_live=True, poll_healthy=False, has_poll_history=True,
            evidence_ages_seconds=(10**6,), max_age_seconds=POLL_LIMIT,
        ) == bus_liveness.WS_SUPPRESS_POLL_STALE


class TestIsoParseIsSingleSourced:
    def test_parse_and_age_are_exported(self):
        assert callable(bus_liveness.parse_iso8601)
        assert callable(bus_liveness.iso_age_seconds)

    def test_unreadable_is_none_not_stale(self):
        import datetime
        now = datetime.datetime(2026, 10, 1, tzinfo=datetime.timezone.utc)
        for junk in ("", None, "not-a-date", 0):
            assert bus_liveness.iso_age_seconds(junk, now) is None

    def test_z_suffix_and_naive_are_both_utc(self):
        import datetime
        now = datetime.datetime(2026, 10, 1, tzinfo=datetime.timezone.utc)
        assert bus_liveness.iso_age_seconds("2026-09-30T23:00:00.000Z", now) == 3600
        assert bus_liveness.iso_age_seconds("2026-09-30T23:00:00", now) == 3600

    def test_server_does_not_reimplement_the_parse(self):
        app_src = (REPO_ROOT / "server" / "app.py").read_text(encoding="utf-8")
        assert "bus_liveness.iso_age_seconds(" in app_src, (
            "server が集約関数を使っていない")
        assert "def _iso_age_seconds" not in app_src, (
            "server に自前の ISO パーサが復活している (真値源が割れる)")


class TestServerWiring:
    @pytest.fixture(scope="class")
    def app_src(self) -> str:
        return (REPO_ROOT / "server" / "app.py").read_text(encoding="utf-8")

    def test_server_calls_the_pure_rule(self, app_src):
        assert "bus_liveness.ws_only_liveness_suppression(" in app_src, (
            "server が規則を呼んでいない = 保険が存在しない")

    def test_old_inline_guard_is_gone(self, app_src):
        assert 'session["live_suppressed_reason"] = "ws-zombie-poll-stale"' \
            not in app_src, "inline のガードが残っている (真値源が割れる)"

    def test_server_passes_multiple_evidence_sources(self, app_src):
        call_idx = app_src.index("bus_liveness.ws_only_liveness_suppression(")
        call = app_src[call_idx:call_idx + 900]
        for src in ("poll_health", "last_heartbeat_at", "last_active"):
            assert src in call, f"裏付けの源 {src} を渡していない"

    def test_server_passes_the_no_history_grace_and_session_age(self, app_src):
        call_idx = app_src.index("bus_liveness.ws_only_liveness_suppression(")
        call = app_src[call_idx:call_idx + 900]
        assert "max_age_seconds_no_history=" in call, (
            "履歴なし用の猶予を渡していない = 古い bridge を 30 分で誤爆する")
        assert "session_age_seconds=" in call, (
            "セッション年齢を渡していない = 起動直後に not-live の窓ができる")
