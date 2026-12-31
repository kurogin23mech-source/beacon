from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import bus_delivery as bd

KNOWN_GATED_CHANNELS = frozenset({
    "operation-trigger",
    "trek-trigger",
    "trek-progress-check",
    "trek-task-review",
    "trek-leader-digest",
})

_T1 = {"tier": "T1-system", "issuer": "beacon-system"}

_OP = {"tier": "T2", "issuer": "someone@example.com", "scope": "op-3"}


def _evt(channel: str, envelope=None) -> dict:
    ev = {"channel": channel, "delivery": "auto-execute",
          "payload": {"op_id": "op-3"}}
    if envelope is not None:
        ev["envelope"] = envelope
    return ev


class TestClassificationCoverage:
    def test_every_known_gated_channel_is_classified(self):
        classified = bd.GATED_PROVENANCE_CHANNELS | bd.RETIRED_PROVENANCE_CHANNELS
        unclassified = KNOWN_GATED_CHANNELS - classified
        assert not unclassified, (
            "gated channel "
            + ", ".join(sorted(unclassified))
            + " が、現役 (GATED_PROVENANCE_CHANNELS) にも引退済み "
            "(RETIRED_PROVENANCE_CHANNELS) にも居ません。provenance から名前を消すなら "
            "引退済みへ移してください。消すだけだと、その channel の古い opt-in が "
            "残っているプロジェクトで、署名の無い自動実行が通ります (ms-185 e-7077)。"
        )

    def test_the_two_sets_do_not_overlap(self):
        both = bd.GATED_PROVENANCE_CHANNELS & bd.RETIRED_PROVENANCE_CHANNELS
        assert not both, (
            "channel " + ", ".join(sorted(both))
            + " が現役と引退済みの両方に居ます。どちらか一方にしてください。"
        )


class TestRetiredChannelIsDowngraded:
    def test_retired_channel_downgraded_even_when_allowlisted(self):
        delivery, downgraded_from, reason = bd.classify_auto_execute(
            _evt("trek-trigger"),
            allowlist=["operation-trigger", "trek-trigger"],
            provenance_channels=frozenset({"operation-trigger"}),
            retired_channels=frozenset({"trek-trigger"}),
        )
        assert delivery == bd.PROPOSE_TO_AI
        assert downgraded_from == bd.AUTO_EXECUTE
        assert reason == bd.DOWNGRADE_RETIRED_CHANNEL

    def test_retired_channel_downgraded_even_with_a_t1_system_envelope(self):
        _d, _f, reason = bd.classify_auto_execute(
            _evt("trek-trigger", envelope=_T1),
            allowlist=["trek-trigger"],
            provenance_channels=frozenset({"operation-trigger"}),
            retired_channels=frozenset({"trek-trigger"}),
        )
        assert reason == bd.DOWNGRADE_RETIRED_CHANNEL

    def test_retired_wins_over_provenance_when_a_caller_passes_both(self):
        _d, _f, reason = bd.classify_auto_execute(
            _evt("trek-trigger"),
            allowlist=["trek-trigger"],
            provenance_channels=frozenset({"trek-trigger"}),
            retired_channels=frozenset({"trek-trigger"}),
        )
        assert reason == bd.DOWNGRADE_RETIRED_CHANNEL, (
            "引退の判定は provenance の判定より先に効かなければならない。順序が逆だと "
            "理由が non-system-envelope になり、消費側が「直せません」と案内して "
            "古い opt-in を外すべきことが伝わらない。"
        )

    def test_advice_honours_an_injected_retired_set(self):
        advice_injected = bd.downgrade_advice(
            "", "dm", retired_channels=frozenset({"dm"}))
        advice_default = bd.downgrade_advice("", "dm")
        assert "引退" in advice_injected, (
            "注入した引退集合が効いていません: " + repr(advice_injected))
        assert "引退" not in advice_default, (
            "既定では dm は引退扱いでないはずです: " + repr(advice_default))

    def test_module_level_substitution_does_not_reach_the_default(self, monkeypatch):
        monkeypatch.setattr(bd, "RETIRED_PROVENANCE_CHANNELS", frozenset({"dm"}))
        assert "引退" not in bd.downgrade_advice("", "dm"), (
            "モジュール変数の差し替えが既定値に届いています。届くようになったなら "
            "docstring の注記 (定義時束縛なので引数で渡す) を直すこと"
        )

    def test_allowlist_miss_still_wins_over_retired(self):
        _d, _f, reason = bd.classify_auto_execute(
            _evt("trek-trigger"),
            allowlist=[],
            retired_channels=frozenset({"trek-trigger"}),
        )
        assert reason == "", "allowlist-miss の理由タグは空文字列のままでなければならない"


class TestNothingElseChanged:
    def test_authorized_live_provenance_channel_still_kept(self):
        assert bd.classify_auto_execute(
            _evt("operation-trigger", envelope=_OP),
            allowlist=["operation-trigger"],
        ) == (bd.AUTO_EXECUTE, "", "")

    def test_unsigned_live_provenance_channel_still_downgraded(self):
        _d, _f, reason = bd.classify_auto_execute(
            _evt("operation-trigger"), allowlist=["operation-trigger"])
        assert reason == bd.DOWNGRADE_NON_SYSTEM_ENVELOPE

    def test_opted_in_custom_channel_still_kept_without_a_signature(self):
        assert bd.classify_auto_execute(
            _evt("dm"), allowlist=["dm"],
        ) == (bd.AUTO_EXECUTE, "", "")

    def test_non_auto_execute_event_untouched(self):
        assert bd.classify_auto_execute(
            {"channel": "dm", "delivery": "propose-to-ai"}, allowlist=["dm"],
        ) == ("propose-to-ai", "", "")


class TestReasonTagIsConsumable:
    def test_reason_tag_is_exported_and_distinct(self):
        assert "DOWNGRADE_RETIRED_CHANNEL" in bd.__all__
        assert bd.DOWNGRADE_RETIRED_CHANNEL
        assert bd.DOWNGRADE_RETIRED_CHANNEL != bd.DOWNGRADE_NON_SYSTEM_ENVELOPE
        assert bd.DOWNGRADE_RETIRED_CHANNEL != ""


SATISFYING_ENVELOPES = {
    "operation-trigger": _OP,
}


class TestGatedChannelsAreActuallySatisfiable:
    def test_every_gated_channel_has_a_satisfying_sample(self):
        assert set(SATISFYING_ENVELOPES) == set(bd.GATED_PROVENANCE_CHANNELS), (
            "ゲートした channel と『満たせる封筒の見本』がズレています。"
            "見本を書けない channel は、誰も満たせない証拠を要求しています。"
        )

    @pytest.mark.parametrize("channel", sorted(bd.GATED_PROVENANCE_CHANNELS))
    def test_the_declared_predicate_accepts_its_own_minters_shape(self, channel):
        requirement = bd.PROVENANCE_REQUIREMENTS[channel]
        ev = _evt(channel, envelope=SATISFYING_ENVELOPES[channel])
        assert requirement.predicate(ev) is True, (
            f"{channel} の述語が、本物の発行者が作る封筒を拒否しています "
            "(= 誰も満たせない門)。"
        )

    @pytest.mark.parametrize("channel", sorted(bd.GATED_PROVENANCE_CHANNELS))
    def test_a_properly_proven_event_is_kept_with_default_args(self, channel):
        ev = _evt(channel, envelope=SATISFYING_ENVELOPES[channel])
        assert bd.classify_auto_execute(ev, allowlist=[channel]) == (
            bd.AUTO_EXECUTE, "", ""), (
            f"{channel} が正しい証拠を持っているのに降格されました "
            "(= 本番で自律実行が一度も成立しない状態)。"
        )

    @pytest.mark.parametrize("channel", sorted(bd.GATED_PROVENANCE_CHANNELS))
    def test_the_advice_points_at_something_actionable_or_says_it_cannot(
            self, channel):
        advice = bd.PROVENANCE_REQUIREMENTS[channel].advice
        names_a_command = "beacon " in advice
        says_it_cannot_be_fixed = "直せるものではありません" in advice \
            or "直りません" in advice
        assert names_a_command or says_it_cannot_be_fixed, (
            f"{channel} の回復手段が、実在するコマンドの名指しでも "
            "「operator には直せない」の明言でもありません: {advice!r}"
        )
