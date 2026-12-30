from __future__ import annotations

import importlib.util
import os
import pathlib
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "lib"))

import bus_delivery as bd

CODEX_HOOK = REPO / "scripts" / "codex-inbox-hook.py"
CLAUDE_HOOK = REPO / "bin" / "beacon-bus-inbox-hook.py"


def _load(path: pathlib.Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def codex():
    return _load(CODEX_HOOK, "codex_hook_e7077")


@pytest.fixture(scope="module")
def claude():
    return _load(CLAUDE_HOOK, "claude_hook_e7077")


ALLOWLIST_MISS = ""
PROVENANCE = bd.DOWNGRADE_NON_SYSTEM_ENVELOPE
RETIRED = bd.DOWNGRADE_RETIRED_CHANNEL
UNKNOWN = "some-future-reason"


class TestCodexTallyIsWiredToTheRightCounter:
    @pytest.mark.parametrize("reason,expected_key", [
        (ALLOWLIST_MISS, "allowlist"),
        (PROVENANCE, "provenance"),
        (RETIRED, "retired_still_allowlisted"),
        (UNKNOWN, "other"),
    ])
    def test_each_reason_lands_in_its_own_counter(self, codex, reason, expected_key):
        counts = codex.tally_downgrade_reasons([(reason, "dm")], bd=bd)
        assert counts[expected_key] == 1, (
            "理由 %r が %s に積まれていません: %r" % (reason, expected_key, counts)
        )
        for key in ("allowlist", "retired_not_allowlisted", "provenance", "retired_still_allowlisted",
                    "other"):
            if key != expected_key:
                assert counts[key] == 0, (
                    "理由 %r が %s にも積まれています (配線の取り違え): %r"
                    % (reason, key, counts)
                )

    def test_mixed_batch_is_counted_independently(self, codex):
        counts = codex.tally_downgrade_reasons(
            [(RETIRED, "trek-trigger"), (PROVENANCE, "operation-trigger"),
             (ALLOWLIST_MISS, "dm"), (RETIRED, "trek-trigger"),
             (UNKNOWN, "dm")], bd=bd)
        assert counts["retired_still_allowlisted"] == 2
        assert counts["provenance"] == 1
        assert counts["allowlist"] == 1
        assert counts["other"] == 1

    def test_unknown_reason_is_not_folded_into_allowlist_miss(self, codex):
        counts = codex.tally_downgrade_reasons([(UNKNOWN, "dm")], bd=bd)
        assert counts["allowlist"] == 0
        assert counts["other"] == 1
        assert counts["other_reasons"] == {UNKNOWN}

    def test_empty_input_is_all_zero(self, codex):
        counts = codex.tally_downgrade_reasons([], bd=bd)
        assert all(counts[k] == 0 for k in
                   ("allowlist", "retired_not_allowlisted", "provenance", "retired_still_allowlisted",
                    "other"))
        assert counts["other_reasons"] == set()
        assert counts["retired_not_allowlisted_channels"] == set()


class TestCodexNoticeTextTellsTheRightFix:
    def test_retired_notice_points_at_removing_the_stale_optin(self, codex):
        out = codex.render_retired_advice(bd=bd)
        assert "auto-execute remove --channel" in out, (
            "引退した channel の直し方として `beacon bus auto-execute remove "
            "--channel <名前>` を案内していません。opt-in し直す案内では直りません。"
        )

    def test_retired_notice_is_byte_equal_to_the_shared_layer(self, codex):
        assert codex.render_retired_advice(bd=bd) == \
            bd.downgrade_advice(RETIRED, "")

    def test_codex_hook_follows_the_shared_source_for_retired(self, codex,
                                                              monkeypatch):
        sentinel = "__SHARED_LAYER_SENTINEL__"
        monkeypatch.setattr(bd, "downgrade_advice",
                            lambda reason, channel="": sentinel)
        assert codex.render_retired_advice(bd=bd) == sentinel, (
            "真値源を差し替えても Codex 側の引退案内が変わりません "
            "(= 独自コピーを持っている)。"
        )

    def test_codex_retired_advice_does_not_guess_without_the_shared_layer(
            self, codex):
        out = codex.render_retired_advice(bd=None)
        assert "auto-execute remove" not in out
        assert "回復手段を提示できません" in out

    def test_each_counter_has_its_own_notice_block(self, codex):
        import re
        src = CODEX_HOOK.read_text(encoding="utf-8")
        for counter in ("downgraded_allowlist", "downgraded_provenance",
                        "downgraded_retired", "downgraded_other"):
            assert re.search(r"if\s+" + counter + r"\s*:", src), (
                counter + " に対応する通知の分岐がありません"
            )


class TestClaudeHookRendersPerReasonAdvice:
    def _render(self, claude, reason: str, channel: str = "trek-trigger") -> str:
        ev = {
            "event_id": "ev-1", "channel": channel,
            "delivery": "propose-to-ai", "sender_session_id": "sv-x",
            "created_at": "2026-10-19T00:00:00Z", "payload": {"text": "x"},
            "_downgraded_from": "auto-execute", "_downgrade_reason": reason,
        }
        return claude._format_event(ev)

    def test_retired_output_points_at_removing_the_stale_optin(self, claude):
        out = self._render(claude, RETIRED)
        assert "auto-execute remove" in out, (
            "引退した channel の降格で「古い opt-in を外す」案内が出ていません。"
            "retired は channel が許可リストに**在る**ときしか起きないので、"
            "固定文「channel not in bus_auto_execute_channels」は事実と逆です。"
        )
        assert "not in bus_auto_execute_channels" not in out, (
            "retired の降格で「許可リストに無い」と案内しています = 事実と正反対。"
        )

    def test_provenance_output_says_it_cannot_be_fixed_by_opting_in(self, claude):
        out = self._render(claude, PROVENANCE, channel="operation-trigger")
        assert "operation approve" in out
        assert "not in bus_auto_execute_channels" not in out, (
            "署名欠落の降格で「許可リストに無い」と案内しています = 事実と逆 "
            "(channel は許可リストに在る)。"
        )

    def test_allowlist_miss_output_keeps_the_original_wording(self, claude):
        out = self._render(claude, ALLOWLIST_MISS, channel="dm")
        assert "not in bus_auto_execute_channels" in out

    def test_unknown_reason_is_surfaced_not_mislabelled(self, claude):
        out = self._render(claude, UNKNOWN)
        assert UNKNOWN in out, "未知の理由タグを出力に出していません"
        assert "not in bus_auto_execute_channels" not in out, (
            "未知の理由を許可リスト漏れとして案内しています = 誤案内。"
        )

    @pytest.mark.parametrize("channel", ["trek-trigger", "dm"])
    def test_all_four_reasons_render_differently(self, claude, channel):
        outs = [self._render(claude, r, channel=channel)
                for r in (ALLOWLIST_MISS, PROVENANCE, RETIRED, UNKNOWN)]
        assert len(set(outs)) == 4, (
            f"channel={channel} で 4 つの理由のうち同じ文言になっているものが "
            "あります = 区別できていない"
        )

    def test_no_downgrade_marker_means_no_advice_line(self, claude):
        ev = {"event_id": "ev-2", "channel": "dm", "delivery": "auto-execute",
              "sender_session_id": "sv-x", "created_at": "2026-10-19T00:00:00Z",
              "payload": {}}
        assert "downgraded from" not in claude._format_event(ev)

    def test_advice_survives_bus_delivery_being_unavailable(self, claude,
                                                            monkeypatch):
        monkeypatch.setattr(claude, "_import_bus_delivery", lambda: None)
        out = self._render(claude, RETIRED)
        assert RETIRED in out
        assert "not in bus_auto_execute_channels" not in out


class TestRetiredUnapprovedIsCountedApart:
    def test_retired_channel_without_optin_does_not_land_in_allowlist(self, codex):
        counts = codex.tally_downgrade_reasons(
            [(ALLOWLIST_MISS, "trek-trigger")], bd=bd)
        assert counts["retired_not_allowlisted"] == 1, counts
        assert counts["allowlist"] == 0, (
            "引退した channel の許可リスト漏れを allowlist に畳んでいます = "
            "「opt-in してください」という誤案内になります: %r" % (counts,)
        )
        assert counts["retired_not_allowlisted_channels"] == {"trek-trigger"}

    def test_live_channel_without_optin_still_lands_in_allowlist(self, codex):
        counts = codex.tally_downgrade_reasons([(ALLOWLIST_MISS, "dm")], bd=bd)
        assert counts["allowlist"] == 1, counts
        assert counts["retired_not_allowlisted"] == 0, counts

    def test_mixed_batch_splits_the_two_states(self, codex):
        counts = codex.tally_downgrade_reasons(
            [(ALLOWLIST_MISS, "trek-trigger"), (ALLOWLIST_MISS, "dm"),
             (ALLOWLIST_MISS, "trek-progress-check")], bd=bd)
        assert counts["retired_not_allowlisted"] == 2, counts
        assert counts["allowlist"] == 1, counts
        assert counts["retired_not_allowlisted_channels"] == \
            {"trek-trigger", "trek-progress-check"}

    def test_advice_lines_are_byte_equal_to_the_shared_layer(self, codex):
        chans = {"trek-trigger", "trek-task-review"}
        got = codex.render_retired_not_allowlisted_advice_lines(chans, bd=bd)
        want = "".join(
            f"\n    - channel={ch}: {bd.downgrade_advice('', ch)}"
            for ch in sorted(chans))
        assert got == want, got

    def test_no_lib_does_not_invent_a_recovery(self, codex):
        for args in (({"trek-trigger"}, None), (set(), bd)):
            chans, mod = args
            out = codex.render_retired_not_allowlisted_advice_lines(chans, bd=mod)
            assert "auto-execute" not in out, out
            assert "特定できない" in out, out


class TestRetiredChannelAwaitingApprovalIsNotToldToOptIn:
    RETIRED_CH = "trek-trigger"
    LIVE_CH = "dm"

    def test_retired_and_unapproved_says_retired_not_approve_me(self):
        delivery, downgraded, reason = bd.classify_auto_execute(
            {"channel": self.RETIRED_CH, "delivery": "auto-execute"},
            allowlist=frozenset())
        assert (delivery, downgraded) == ("propose-to-ai", "auto-execute")
        advice = bd.downgrade_advice(reason, self.RETIRED_CH)
        assert "引退" in advice, (
            "引退した channel が許可リストに無いとき、引退である旨を案内して "
            f"いません: {advice!r}"
        )
        assert advice != bd.downgrade_advice(reason, self.LIVE_CH), (
            "引退した channel と現役 channel で案内が同じです = 区別が付いて "
            "いません。人間はこれに従って `auto-execute add` で登録し、次の通知で "
            "「外してください」と逆を言われます"
        )

    def test_retired_and_approved_still_says_remove_the_stale_optin(self):
        _d, _f, reason = bd.classify_auto_execute(
            {"channel": self.RETIRED_CH, "delivery": "auto-execute"},
            allowlist=frozenset({self.RETIRED_CH}))
        assert reason == RETIRED, reason
        advice = bd.downgrade_advice(reason, self.RETIRED_CH)
        assert "auto-execute remove" in advice, (
            "許可リストに残った引退 channel の直し方 (外す) が変わっています"
        )

    def test_live_channel_awaiting_approval_is_unchanged(self):
        _d, _f, reason = bd.classify_auto_execute(
            {"channel": self.LIVE_CH, "delivery": "auto-execute"},
            allowlist=frozenset())
        assert bd.downgrade_advice(reason, self.LIVE_CH) == \
            "channel not in bus_auto_execute_channels (= 人間が許可する前)", (
            "引退していない channel の承認待ち案内が変わっています = 既存の "
            "読み手を壊しています"
        )

    def test_the_three_states_do_not_swap(self):
        states = {
            "retired+unapproved": (frozenset(), self.RETIRED_CH),
            "retired+approved": (frozenset({self.RETIRED_CH}), self.RETIRED_CH),
            "live+unapproved": (frozenset(), self.LIVE_CH),
        }
        advice = {}
        for name, (allowlist, ch) in states.items():
            _d, _f, reason = bd.classify_auto_execute(
                {"channel": ch, "delivery": "auto-execute"}, allowlist=allowlist)
            advice[name] = bd.downgrade_advice(reason, ch)
        assert len(set(advice.values())) == 3, (
            "3 状態のうち同じ案内になっているものがあります: "
            + repr(advice)
        )

    def test_retired_advice_does_not_invite_opting_in(self):
        _d, _f, reason = bd.classify_auto_execute(
            {"channel": self.RETIRED_CH, "delivery": "auto-execute"},
            allowlist=frozenset())
        retired_advice = bd.downgrade_advice(reason, self.RETIRED_CH)
        live_advice = bd.downgrade_advice(reason, self.LIVE_CH)
        assert retired_advice != live_advice
        assert "引退" in retired_advice and "引退" not in live_advice

    def test_both_hooks_surface_it(self, claude, codex):
        expected = bd.downgrade_advice(ALLOWLIST_MISS, self.RETIRED_CH)
        assert claude._downgrade_advice(ALLOWLIST_MISS, self.RETIRED_CH) == expected, (
            "Claude 側の受信フックが共有層の案内を運んでいません"
        )
        line = codex.render_retired_not_allowlisted_advice_lines(
            {self.RETIRED_CH}, bd=bd)
        assert line == f"\n    - channel={self.RETIRED_CH}: {expected}", (
            "Codex 側が共有層の案内を運んでいません: " + repr(line)
        )


class TestReasonTagsAreAllDistinct:
    def test_no_two_reason_tags_collide(self):
        tags = [PROVENANCE, RETIRED, ALLOWLIST_MISS]
        assert len(set(tags)) == len(tags), (
            "理由タグが衝突しています: " + repr(tags)
            + " — 消費側が理由を区別できず、誤った直し方を案内します。"
        )


class TestProvenanceAdviceIsChannelAware:
    def test_operation_trigger_names_the_approval_recovery(self):
        out = bd.downgrade_advice(PROVENANCE, bd.OPERATION_TRIGGER_CHANNEL)
        assert "beacon operation approve" in out, (
            "operation-trigger の降格で、実在する回復手段を名指していません。"
        )
        assert "T1-system" not in out, (
            "operation-trigger はサーバ署名を要求しません (#812 以前の語彙)。"
        )
        assert "直りません" not in out, (
            "回復手段が実在するのに「直らない」と断定しています。"
        )

    def test_every_gated_channel_declares_a_recovery(self):
        for channel, requirement in bd.PROVENANCE_REQUIREMENTS.items():
            assert callable(requirement.predicate), (
                f"{channel} の述語が呼び出せません")
            assert requirement.advice and requirement.advice.strip(), (
                f"{channel} は証拠を要求しているのに、operator への回復手段を "
                "宣言していません")
            assert bd.downgrade_advice(PROVENANCE, channel) == requirement.advice

    def test_undeclared_channel_does_not_claim_a_recovery(self):
        out = bd.downgrade_advice(PROVENANCE, "nobody-declares-me")
        assert "operation approve" not in out
        assert "auto-execute remove" not in out
        assert "nobody-declares-me" in out, "どの channel の話か示していません。"


class TestBothHooksShareOneAdviceSource:
    SENTINEL = "SENTINEL-ADVICE-7ca91f (試験中だけ差し替えた値)"

    @pytest.mark.parametrize("channel", sorted(bd.GATED_PROVENANCE_CHANNELS))
    def test_claude_hook_follows_the_shared_source(self, claude, channel,
                                                   monkeypatch):
        patched = dict(bd.PROVENANCE_REQUIREMENTS)
        patched[channel] = patched[channel]._replace(advice=self.SENTINEL)
        monkeypatch.setattr(bd, "PROVENANCE_REQUIREMENTS", patched)
        assert claude._downgrade_advice(PROVENANCE, channel) == self.SENTINEL, (
            "真値源を差し替えても Claude 側の案内が変わりません "
            "(= 独自コピーを持っている)。"
        )

    @pytest.mark.parametrize("channel", sorted(bd.GATED_PROVENANCE_CHANNELS))
    def test_codex_hook_follows_the_shared_source(self, codex, channel,
                                                  monkeypatch):
        patched = dict(bd.PROVENANCE_REQUIREMENTS)
        patched[channel] = patched[channel]._replace(advice=self.SENTINEL)
        monkeypatch.setattr(bd, "PROVENANCE_REQUIREMENTS", patched)
        rendered = codex.render_provenance_advice_lines([channel], bd=bd)
        assert rendered == f"\n    - channel={channel}: {self.SENTINEL}", (
            "真値源を差し替えても Codex 側の案内が変わりません "
            "(= 独自コピーを持っているか、整形が割れている)。"
        )

    @pytest.mark.parametrize("channel", sorted(bd.GATED_PROVENANCE_CHANNELS))
    @pytest.mark.parametrize("reason", [ALLOWLIST_MISS, RETIRED, UNKNOWN])
    def test_claude_hook_does_not_keep_its_own_copy_of_the_other_reasons(
            self, claude, reason, channel):
        assert claude._downgrade_advice(reason, channel) == \
            bd.downgrade_advice(reason, channel)

    def test_codex_hook_does_not_guess_a_recovery_without_the_shared_layer(
            self, codex):
        for channels, kw in (([], {"bd": bd}), (["operation-trigger"], {"bd": None})):
            out = codex.render_provenance_advice_lines(channels, **kw)
            assert "beacon operation approve" not in out
            assert "auto-execute remove" not in out
            assert "回復手段を提示できません" in out
