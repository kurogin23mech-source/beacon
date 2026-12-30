import os
import subprocess
import sys

import pytest

import acceptance
import terminal_gate
import work_model


class TestSplitClauses:
    def test_slash_separated_paragraph(self):
        assert acceptance.split_clauses("A が成り立つ / B が成り立つ / C が成り立つ") == [
            "A が成り立つ", "B が成り立つ", "C が成り立つ"]

    def test_numbered_lines(self):
        assert acceptance.split_clauses("1. 一つ目\n2. 二つ目\n3) 三つ目") == [
            "一つ目", "二つ目", "三つ目"]

    def test_bullet_lines(self):
        assert acceptance.split_clauses("- 一つ目\n- 二つ目") == ["一つ目", "二つ目"]

    def test_inline_parenthesised_numbers(self):
        assert acceptance.split_clauses("(1) 一つ目である (2) 二つ目である") == [
            "一つ目である", "二つ目である"]

    def test_separator_inside_parens_is_not_a_split(self):
        text = ("警告を出す (どの種別が存在するか / 綴りの近い候補を添える) / "
                "既知の種別の挙動は変えない")
        clauses = acceptance.split_clauses(text)
        assert len(clauses) == 2
        assert "綴りの近い候補" in clauses[0]

    def test_wrapped_lines_are_folded(self):
        clauses = acceptance.split_clauses("(1) 長い節が\n    折り返している (2) 次の節")
        assert clauses[0] == "長い節が 折り返している"

    def test_empty_means_no_clauses(self):
        assert acceptance.split_clauses("") == []
        assert acceptance.split_clauses("   ") == []

    def test_unsplittable_text_is_one_clause_not_zero(self):
        assert acceptance.split_clauses("割れない 1 文") == ["割れない 1 文"]

    def test_inline_number_late_in_text_is_not_a_split(self):
        text = "この規則は過去の判断 (1) と (2) を踏まえている"
        assert acceptance.split_clauses(text) == [text]


CRITERIA_3 = "A が成り立つ / B が成り立つ / C が成り立つ"


class TestVerdictParsing:
    def test_full_form(self):
        assert acceptance.parse_verdict_arg("2:partial:途中まで", 3) == (
            2, "partial", "途中まで")

    def test_evidence_is_optional(self):
        assert acceptance.parse_verdict_arg("1:met", 3) == (1, "met", "")

    def test_evidence_may_contain_colons(self):
        _, _, ev = acceptance.parse_verdict_arg("1:met:commit abc:def を見た", 3)
        assert ev == "commit abc:def を見た"

    @pytest.mark.parametrize("bad,needle", [
        ("", "空です"),
        ("met", "解けません"),
        ("x:met", "数字ではありません"),
        ("9:met", "範囲外"),
        ("0:met", "範囲外"),
        ("1:done", "未知"),
    ])
    def test_bad_forms_say_how_to_recover(self, bad, needle):
        with pytest.raises(ValueError) as exc:
            acceptance.parse_verdict_arg(bad, 3)
        assert needle in str(exc.value)


class TestAdjudicationCoversEveryClause:
    def test_all_clauses_adjudicated(self):
        adj = acceptance.build_adjudication(
            CRITERIA_3, ["1:met:根拠1", "2:met:根拠2", "3:not-met:まだ"])
        assert adj["state"] == "adjudicated"
        assert adj["clause_count"] == 3
        assert [c["verdict"] for c in adj["clauses"]] == ["met", "met", "not-met"]
        assert adj["clauses"][2]["clause"] == "C が成り立つ"

    def test_missing_clause_is_refused_and_named(self):
        with pytest.raises(ValueError) as exc:
            acceptance.build_adjudication(CRITERIA_3, ["1:met"])
        msg = str(exc.value)
        assert "2 節に判定がありません" in msg
        assert "B が成り立つ" in msg and "C が成り立つ" in msg

    def test_duplicate_verdict_for_one_clause_is_refused(self):
        with pytest.raises(ValueError) as exc:
            acceptance.build_adjudication(
                CRITERIA_3, ["1:met", "1:not-met", "2:met", "3:met"])
        assert "2 回" in str(exc.value)

    def test_verdicts_are_ordered_by_clause_not_by_argument(self):
        adj = acceptance.build_adjudication(
            CRITERIA_3, ["3:met", "1:partial", "2:met"])
        assert [c["index"] for c in adj["clauses"]] == [1, 2, 3]
        assert adj["clauses"][0]["verdict"] == "partial"


class TestGate:
    def test_no_verdicts_is_refused(self):
        with pytest.raises(terminal_gate.AcceptanceAdjudicationRequired) as exc:
            terminal_gate.require_ac_adjudication("task done", CRITERIA_3)
        msg = str(exc.value)
        assert "3 節" in msg
        assert "--ac-verdict" in msg and "--ac-waive" in msg
        assert "A が成り立つ" in msg

    def test_unmet_clause_does_not_block(self):
        adj = terminal_gate.require_ac_adjudication(
            "task done", CRITERIA_3,
            verdicts=["1:met", "2:not-met:未着手", "3:partial:半分"])
        assert adj["state"] == "adjudicated"
        assert len(acceptance.unmet_clauses(adj)) == 2

    def test_waive_is_recorded_as_debt_not_silence(self):
        adj = terminal_gate.require_ac_adjudication(
            "task done", CRITERIA_3, waive="機械が解決を推定して閉じる経路")
        assert adj["state"] == acceptance.WAIVED
        assert adj["waive_reason"] == "機械が解決を推定して閉じる経路"
        assert adj["clause_count"] == 3

    def test_verdicts_and_waive_together_are_refused(self):
        with pytest.raises(ValueError) as exc:
            terminal_gate.require_ac_adjudication(
                "task done", CRITERIA_3, verdicts=["1:met"], waive="なぜか")
        assert "not both" in str(exc.value)

    def test_empty_criteria_is_recorded_not_waved_through(self):
        adj = terminal_gate.require_ac_adjudication("task done", "")
        assert adj["state"] == acceptance.NO_CRITERIA
        assert adj["clause_count"] == 0

    def test_gate_error_is_a_value_error(self):
        assert issubclass(terminal_gate.AcceptanceAdjudicationRequired, ValueError)


class TestWaiveBoundary:
    @pytest.mark.parametrize("empty", ["", "   ", "\n", "\t "])
    def test_empty_waive_does_not_bypass_the_gate(self, empty):
        with pytest.raises(terminal_gate.AcceptanceAdjudicationRequired):
            terminal_gate.require_ac_adjudication(
                "task done", CRITERIA_3, waive=empty)

    def test_empty_waive_with_verdicts_is_not_a_conflict(self):
        adj = terminal_gate.require_ac_adjudication(
            "task done", CRITERIA_3, verdicts=["1:met", "2:met", "3:met"],
            waive="   ")
        assert adj["state"] == "adjudicated"


class TestUncertainSplitIsNotSilent:
    E2445 = ("1) beacon CLI の write 系コマンドに最小 inter-call delay を入れる、"
             " または 2) server 側で user-scope rate limit を CLI / Web UI で"
             "別バケット化する、 のいずれか。 4) ms-95 で確認する")

    def test_irregular_numbering_is_not_split_on_slashes(self):
        clauses, confidence = acceptance.split_clauses_with_confidence(self.E2445)
        assert confidence == acceptance.UNCERTAIN
        assert len(clauses) == 1, (
            "番号が不規則なのに割ってしまった。項目の内側を切る危険がある: "
            + repr(clauses))

    def test_regular_bare_numbering_does_split(self):
        clauses, confidence = acceptance.split_clauses_with_confidence(
            "1) 一つ目をする 2) 二つ目をする 3) 三つ目をする")
        assert confidence == acceptance.CONFIDENT
        assert len(clauses) == 3

    def test_inline_number_reference_is_not_a_split(self):
        text = ("packaging/homebrew/beacon.rb の caveats が: "
                "(1) cloud 利用なら beacon setup (2) local なら init")
        clauses, _ = acceptance.split_clauses_with_confidence(text)
        assert len(clauses) == 1

    def test_uncertainty_is_recorded_on_the_adjudication(self):
        adj = terminal_gate.require_ac_adjudication(
            "task done", self.E2445, verdicts=["1:met:確認した"])
        assert adj["split_confidence"] == acceptance.UNCERTAIN

    def test_uncertainty_is_surfaced_to_the_reader(self):
        adj = terminal_gate.require_ac_adjudication(
            "task done", self.E2445, verdicts=["1:met:確認した"])
        warning = acceptance.format_adjudication_warning(adj)
        assert "確信が持てません" in warning

    def test_uncertainty_is_named_in_the_refusal(self):
        with pytest.raises(terminal_gate.AcceptanceAdjudicationRequired) as exc:
            terminal_gate.require_ac_adjudication("task done", self.E2445)
        assert "確信が持てません" in str(exc.value)


class TestWaiveIsDisclosedNotSilent:
    def test_waive_appears_in_the_warning(self):
        adj = terminal_gate.require_ac_adjudication(
            "task done", CRITERIA_3, waive="機械が解決を推定して閉じる経路")
        warning = acceptance.format_adjudication_warning(adj)
        assert warning, "waive が出力に一切出ない"
        assert "判定を出さずに完了" in warning
        assert "機械が解決を推定" in warning

    def test_waive_warning_names_how_many_clauses_went_unchecked(self):
        adj = terminal_gate.require_ac_adjudication(
            "task done", CRITERIA_3, waive="なぜか")
        assert "3 節" in acceptance.format_adjudication_warning(adj)

    def test_fully_met_adjudication_warns_about_nothing(self):
        adj = terminal_gate.require_ac_adjudication(
            "task done", CRITERIA_3, verdicts=["1:met", "2:met", "3:met"])
        assert acceptance.format_adjudication_warning(adj) == ""


class TestExemptionLedgersAreSeparate:
    def test_two_distinct_ledgers_exist(self):
        assert terminal_gate.EXEMPT_CALL_SITES is not \
            terminal_gate.AC_EXEMPT_CALL_SITES

    def test_reason_exemption_key_does_not_waive_the_ac_gate(self):
        with pytest.raises(ValueError) as exc:
            terminal_gate.require_ac_adjudication(
                "task done", CRITERIA_3, ac_exempt="some.reason_only_key")
        assert "AC_EXEMPT_CALL_SITES" in str(exc.value)


class TestGateLivesInTheStampingLayer:
    def _item(self, criteria=CRITERIA_3):
        return {"id": "e-1", "status": "todo", "acceptance_criteria": criteria}

    def test_mark_done_refuses_without_verdicts(self):
        with pytest.raises(terminal_gate.AcceptanceAdjudicationRequired):
            work_model.mark_done(self._item(), reason="やった")

    def test_mark_done_records_the_adjudication(self):
        item = work_model.mark_done(
            self._item(), reason="やった",
            ac_verdicts=["1:met:根拠1", "2:met:根拠2", "3:met:根拠3"])
        adj = item["meta"]["ac_adjudication"]
        assert adj["state"] == "adjudicated"
        assert adj["clauses"][0]["evidence"] == "根拠1"

    def test_the_claim_is_retrievable_afterwards(self):
        item = work_model.mark_done(
            self._item(), reason="やった",
            ac_verdicts=["1:met:commit abc1234", "2:partial:半分", "3:not-met:未着手"])
        adj = item["meta"]["ac_adjudication"]
        by_clause = {c["clause"]: (c["verdict"], c["evidence"])
                     for c in adj["clauses"]}
        assert by_clause["A が成り立つ"] == ("met", "commit abc1234")
        assert by_clause["C が成り立つ"] == ("not-met", "未着手")

    def test_acknowledge_on_the_reason_gate_does_not_waive_this_one(self):
        with pytest.raises(terminal_gate.AcceptanceAdjudicationRequired):
            work_model.mark_done(self._item(), acknowledge=True)

    def test_item_without_criteria_still_closes(self):
        item = work_model.mark_done(
            {"id": "e-2", "status": "todo"}, reason="やった")
        assert item["status"] == "done"
        assert item["meta"]["ac_adjudication"]["state"] == acceptance.NO_CRITERIA


E6600_CRITERIA = (
    "activity の done/cancel が reason を必須で受ける(dev task と同一規則) / "
    "遷移が outcome を記録に運ぶ / "
    "規則が work-item class 共通(sales/dev で分岐しない)"
)


class TestTheRealUnmetExample:
    def test_the_criteria_splits_into_three_clauses(self):
        clauses = acceptance.split_clauses(E6600_CRITERIA)
        assert len(clauses) == 3
        assert "work-item class 共通" in clauses[2]

    def test_closing_it_blind_is_refused(self):
        item = {"id": "e-6600", "status": "todo",
                "acceptance_criteria": E6600_CRITERIA}
        with pytest.raises(terminal_gate.AcceptanceAdjudicationRequired):
            work_model.mark_done(item, reason="3 節を満たしたと判断")

    def test_the_retracted_claim_is_recorded_as_not_met(self):
        item = work_model.mark_done(
            {"id": "e-6600", "status": "todo",
             "acceptance_criteria": E6600_CRITERIA},
            reason="2 節は満たしたが 3 つ目は未達",
            ac_verdicts=[
                "1:met:共有の理由関門に寄せた",
                "2:met:outcome を記録に運ぶようにした",
                "3:not-met:cancel について開発と営業で規則が分岐しており、"
                "しかも営業の方が厳しい逆向きの非対称が残っている",
            ])
        unmet = acceptance.unmet_clauses(item["meta"]["ac_adjudication"])
        assert len(unmet) == 1
        assert unmet[0]["index"] == 3
        assert "分岐" in unmet[0]["evidence"]

    def test_the_unmet_clause_is_surfaced_not_buried(self):
        item = work_model.mark_done(
            {"id": "e-6600", "status": "todo",
             "acceptance_criteria": E6600_CRITERIA},
            reason="部分達成",
            ac_verdicts=["1:met", "2:met", "3:not-met:規則が分岐している"])
        warning = acceptance.format_unmet_warning(item["meta"]["ac_adjudication"])
        assert warning
        assert "work-item class 共通" in warning
        assert "3." in warning

    def test_no_warning_when_every_clause_is_met(self):
        item = work_model.mark_done(
            {"id": "e-6600", "status": "todo",
             "acceptance_criteria": E6600_CRITERIA},
            reason="全部満たした",
            ac_verdicts=["1:met", "2:met", "3:met"])
        assert acceptance.format_unmet_warning(
            item["meta"]["ac_adjudication"]) == ""


class TestScopeIsStatedNotOverstated:
    def test_the_handwritten_bypass_population_is_enumerated(self):
        assert hasattr(terminal_gate, "KNOWN_HANDWRITTEN_TERMINAL"), (
            "手書き終端経路の台帳が無い。関門の覆う範囲を述べられない")
        ledger = terminal_gate.KNOWN_HANDWRITTEN_TERMINAL
        assert len(ledger) > 0, (
            "台帳が空。本当に 0 件ならこのテストを消してよいが、"
            "0 件だと主張する前に census で測ること")
        for key, reason in (ledger.items() if isinstance(ledger, dict)
                            else [(k, "") for k in ledger]):
            assert key, "台帳のキーが空"


class TestNoReachableDeadEnd:
    @staticmethod
    def _descriptor_fields():
        import json as _json
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        names = set()
        for base, _dirs, files in os.walk(root):
            if any(part in base for part in
                   (".git", ".worktrees", "node_modules", ".venv")):
                continue
            for fn in files:
                if not fn.endswith(".json"):
                    continue
                path = os.path.join(base, fn)
                try:
                    with open(path, encoding="utf-8") as fh:
                        blob = _json.load(fh)
                except Exception:
                    continue
                stack = [blob]
                while stack:
                    node = stack.pop()
                    if isinstance(node, dict):
                        for k, v in node.items():
                            if k in ("fields", "work_item_fields",
                                     "item_fields", "extra_fields"):
                                if isinstance(v, dict):
                                    names.update(v.keys())
                                elif isinstance(v, list):
                                    names.update(
                                        x for x in v if isinstance(x, str))
                            stack.append(v)
                    elif isinstance(node, list):
                        stack.extend(node)
        return names

    def test_no_descriptor_declares_acceptance_criteria_yet(self):
        declared = self._descriptor_fields()
        assert "acceptance_criteria" not in declared, (
            "記述子が acceptance_criteria を宣言した。beacon target の "
            "complete-work-item / close に --ac-verdict / --ac-waive を足して "
            "から、このテストを更新すること (いまは旗が無く、関門に当たると"
            "回復手段が無い)")


class TestBothFrontsCarryTheFlags:
    def test_bash_front_declares_the_flags(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        src = open(os.path.join(root, "bin", "lib", "cmd_task.sh"),
                   encoding="utf-8").read()
        assert "--ac-verdict)" in src, "bash 側に --ac-verdict が無い"
        assert "--ac-waive)" in src, "bash 側に --ac-waive が無い"
        assert terminal_gate.AC_VERDICTS_ENV in src
        assert terminal_gate.AC_WAIVE_ENV in src

    def test_python_front_declares_the_flags(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        src = open(os.path.join(root, "beacon_cli", "dispatch.py"),
                   encoding="utf-8").read()
        assert 'dest="ac_verdicts"' in src, "python 側に --ac-verdict が無い"
        assert '"--ac-verdict"' in src, "python 側の旗名が --ac-verdict でない"
        assert 'dest="ac_waive"' in src, "python 側に --ac-waive が無い"
        assert terminal_gate.AC_VERDICTS_ENV in src

    @pytest.mark.allow_repo_beacon_write
    def test_help_registry_lists_the_flags(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        res = subprocess.run([os.path.join(root, "bin", "beacon"),
                              "help", "--json"],
                             capture_output=True, text=True, cwd=root,
                             timeout=120)
        assert res.returncode == 0, res.stderr
        import json as _json
        rows = [e for e in _json.loads(res.stdout)["commands"]
                if e.get("command", "").startswith("beacon task done")]
        assert rows, "help --json に beacon task done が無い"
        flags = [f.split()[0] for f in (rows[0].get("flags") or []) if f.strip()]
        assert "--ac-verdict" in flags, f"help に --ac-verdict が無い: {flags}"
        assert "--ac-waive" in flags, f"help に --ac-waive が無い: {flags}"
