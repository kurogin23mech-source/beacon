import importlib.util
import os
import re
import shutil
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import terminal_gate as tg

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def _load_drift_module():
    path = os.path.join(REPO, "scripts", "check-cli-help-drift.py")
    spec = importlib.util.spec_from_file_location("cli_help_drift", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _pr_handler_source() -> str:
    return open(os.path.join(REPO, "lib", "cmd_pr.py"), encoding="utf-8").read()


def _pr_frontend_sources() -> dict:
    return {
        "bin/lib/cmd_pr.sh": open(
            os.path.join(REPO, "bin", "lib", "cmd_pr.sh"), encoding="utf-8").read(),
        "beacon_cli/dispatch.py": open(
            os.path.join(REPO, "beacon_cli", "dispatch.py"), encoding="utf-8").read(),
    }


def test_pr_rationale_contract_matches_implementation():
    bad = tg.pr_rationale_contract_violations(
        _pr_handler_source(), _pr_frontend_sources())
    assert bad == [], (
        "terminal_gate.PR_RATIONALE_CONTRACT の宣言と実装が食い違っている。宣言を"
        "直すか実装を直すこと。**散文だけ直して済ませてはならない** —— "
        "KNOWN_HANDWRITTEN_TERMINAL の PR 3 行の理由文は、この宣言の言い換えである"
        "必要がある:\n" + "\n".join(f"  {b}" for b in bad))


def test_ledger_prose_and_contract_agree_on_which_pr_rows_are_debt():
    prose_debt = {
        key.split(".", 1)[1]
        for key, text in tg.KNOWN_HANDWRITTEN_TERMINAL.items()
        if key.startswith("core.pr_") and tg.LEDGER_TAG_DEBT in text
    }
    declared_debt = {v for v, claim in tg.PR_RATIONALE_CONTRACT.items()
                     if claim == "absent"}
    ledger_verbs = {key.split(".", 1)[1] for key in tg.KNOWN_HANDWRITTEN_TERMINAL
                    if key.startswith("core.pr_")}
    assert prose_debt == (declared_debt & ledger_verbs), (
        "台帳の散文が『未整理の債務』と書く PR 行と、PR_RATIONALE_CONTRACT が "
        f"'absent' と宣言する行が一致しない。散文={sorted(prose_debt)} / "
        f"宣言={sorted(declared_debt & ledger_verbs)}")


class TestThePrContractGuardActuallyFails:
    def test_catches_a_required_verb_losing_its_refusal(self):
        src = _pr_handler_source()
        mutated = src.replace(
            '    if not rationale:\n'
            '        print("Error: rationale is required for approve. '
            'Decision trail must be complete.", file=sys.stderr)\n'
            '        sys.exit(1)\n', "", 1)
        assert mutated != src, "変異が当たっていない (実装が変わったら変異も直す)"
        bad = tg.pr_rationale_contract_violations(mutated, _pr_frontend_sources())
        assert any("pr_approve" in b for b in bad)

    def test_catches_an_absent_verb_starting_to_read_the_reason(self):
        src = _pr_handler_source()
        mutated = src.replace(
            'def cmd_pr_close():\n'
            '    entry_id = os.environ.get("BEACON_ENTRY_ID", "")',
            'def cmd_pr_close():\n'
            '    entry_id = os.environ.get("BEACON_ENTRY_ID", "")\n'
            '    rationale = os.environ.get("BEACON_RATIONALE", "")', 1)
        assert mutated != src
        bad = tg.pr_rationale_contract_violations(mutated, _pr_frontend_sources())
        assert any("pr_close" in b for b in bad)

    def test_catches_one_frontend_forwarding_the_reason_for_an_absent_verb(self):
        fronts = _pr_frontend_sources()
        before = fronts["bin/lib/cmd_pr.sh"]
        fronts["bin/lib/cmd_pr.sh"] = before.replace(
            'BEACON_ENTRY_ID="$entry_id" BEACON_JSON="$json_flag" '
            'python3 "$COMMANDS_PY" pr_close',
            'BEACON_ENTRY_ID="$entry_id" BEACON_RATIONALE="$rationale" '
            'BEACON_JSON="$json_flag" python3 "$COMMANDS_PY" pr_close', 1)
        assert fronts["bin/lib/cmd_pr.sh"] != before
        bad = tg.pr_rationale_contract_violations(_pr_handler_source(), fronts)
        assert any("pr_close" in b and "cmd_pr.sh" in b for b in bad)

    def test_catches_a_renamed_handler(self):
        src = _pr_handler_source().replace(
            "def cmd_pr_approve():", "def cmd_pr_approve_renamed():", 1)
        bad = tg.pr_rationale_contract_violations(src, _pr_frontend_sources())
        assert any("見つからない" in b for b in bad)

    def test_catches_the_python_frontend_passing_the_reason_via_a_literal_call(self):
        fronts = _pr_frontend_sources()
        before = fronts["beacon_cli/dispatch.py"]
        fronts["beacon_cli/dispatch.py"] = before.replace(
            '            root, "pr_merge",\n'
            '            {"BEACON_ENTRY_ID": args.entry_id, "BEACON_JSON": json_env,',
            '            root, "pr_merge",\n'
            '            {"BEACON_ENTRY_ID": args.entry_id, '
            '"BEACON_RATIONALE": args.rationale or "", "BEACON_JSON": json_env,', 1)
        assert fronts["beacon_cli/dispatch.py"] != before, (
            "変異が当たっていない (dispatch.py の pr_merge 起動の書き方が変わったなら"
            "この変異も直すこと)")
        bad = tg.pr_rationale_contract_violations(_pr_handler_source(), fronts)
        assert any("pr_merge" in b and "dispatch.py" in b for b in bad), bad

    def test_catches_an_absent_verb_routed_through_the_dynamic_dispatch(self):
        fronts = _pr_frontend_sources()
        before = fronts["beacon_cli/dispatch.py"]
        fronts["beacon_cli/dispatch.py"] = before.replace(
            'if cmd in ("approve", "reject", "request-changes"):',
            'if cmd in ("approve", "reject", "request-changes", "merge"):', 1)
        assert fronts["beacon_cli/dispatch.py"] != before, "変異が当たっていない"
        bad = tg.pr_rationale_contract_violations(_pr_handler_source(), fronts)
        assert any("pr_merge" in b for b in bad), (
            "動的 handler 名の分岐に 'absent' の verb が合流したのに黙っている "
            f"(= 偽の安全): {bad}")

    def test_reports_a_dynamic_dispatch_whose_scope_cannot_be_read(self):
        fronts = _pr_frontend_sources()
        before = fronts["beacon_cli/dispatch.py"]
        fronts["beacon_cli/dispatch.py"] = before.replace(
            'if cmd in ("approve", "reject", "request-changes"):',
            'if cmd in SOME_RUNTIME_SET:', 1)
        assert fronts["beacon_cli/dispatch.py"] != before, "変異が当たっていない"
        bad = tg.pr_rationale_contract_violations(_pr_handler_source(), fronts)
        assert any("絞れない" in b for b in bad), (
            f"到達 verb が読めない動的起動を黙って通した: {bad}")

    def test_stays_quiet_when_the_dynamic_dispatch_only_reaches_required_verbs(self):
        assert tg.pr_rationale_contract_violations(
            _pr_handler_source(), _pr_frontend_sources()) == []

    def test_does_not_fire_on_the_env_name_in_a_docstring(self):
        src = _pr_handler_source().replace(
            "def cmd_pr_close():\n",
            'def cmd_pr_close():\n    """BEACON_RATIONALE は受け取らない。"""\n', 1)
        assert tg.pr_rationale_contract_violations(
            src, _pr_frontend_sources()) == []


def test_audit_contract_reaches_every_surface():
    mod = _load_drift_module()
    report = mod.collect_audit_contract_drift()
    assert report["ok"], (
        "終端遷移の監査の旗 (--reason / --acknowledge) が 4 面で揃っていない。"
        "`python3 scripts/check-cli-help-drift.py` が直し方を出す:\n"
        + "\n".join(f"  {k}: {v}" for k, v in report.items()
                    if k != "ok" and v))


def test_the_population_is_not_empty():
    mod = _load_drift_module()
    parser = mod._audit_parser()
    if parser is None:
        pytest.skip("python フロントのパーサを読めない環境")
    leaves = mod._audit_leaf_flags(parser)
    alias_map = mod._noun_alias_map(parser) or {}
    alias_nouns = {k for k, v in alias_map.items() if k != v}
    gated = [p for p, o in leaves.items()
             if p and "--acknowledge" in o and p[0] not in alias_nouns]
    assert len(gated) >= 8, (
        f"監査の旗を受ける動詞が {len(gated)} 件しか見えていない。検査が母集団を"
        "取り落としている疑い (= 違反ゼロではなく、見ていないだけ)")


class TestTheAuditSurfaceGuardActuallyFails:
    @staticmethod
    def _readme_copy(tmp_path, transform):
        src = os.path.join(REPO, "README.md")
        text = open(src, encoding="utf-8").read()
        mutated = transform(text)
        assert mutated != text, "変異が当たっていない"
        dest = tmp_path / "README.md"
        dest.write_text(mutated, encoding="utf-8")
        return dest

    @staticmethod
    def _strip_flags_from_row(text, verb):
        import re
        pattern = re.compile(
            r"^\| `beacon " + re.escape(verb) + r" <id>[^`]*` \|.*$",
            re.M)
        return pattern.sub(
            "| `beacon " + verb + " <id> [-p progress]` | row with no flags |",
            text, count=1)

    def test_catches_a_readme_row_losing_the_flags(self, tmp_path):
        mod = _load_drift_module()
        dest = self._readme_copy(
            tmp_path, lambda t: self._strip_flags_from_row(t, "task done"))
        report = mod.collect_audit_contract_drift(readme_path=dest)
        assert "task done" in report["missing_from_readme"]

    def test_catches_a_readme_row_deleted_entirely(self, tmp_path):
        mod = _load_drift_module()
        dest = self._readme_copy(
            tmp_path,
            lambda t: re.sub(r"^\| `beacon meeting cancel .*\n", "", t,
                             count=1, flags=re.M))
        report = mod.collect_audit_contract_drift(readme_path=dest)
        assert "meeting cancel" in report["missing_from_readme"]

    def test_catches_the_help_registry_losing_the_flags(self, tmp_path):
        mod = _load_drift_module()
        src = os.path.join(REPO, "lib", "commands.py")
        text = open(src, encoding="utf-8").read()
        mutated = text.replace(
            '{"command": "beacon meeting cancel <mtg-id>", '
            '"flags": ["--reason <text>", "--acknowledge"]',
            '{"command": "beacon meeting cancel <mtg-id>", "flags": []', 1)
        assert mutated != text, "変異が当たっていない"
        dest = tmp_path / "commands.py"
        dest.write_text(mutated, encoding="utf-8")
        report = mod.collect_audit_contract_drift(commands_path=dest)
        assert "meeting cancel" in report["missing_from_help"]

    def test_catches_bash_losing_the_acknowledge_flag(self, tmp_path):
        mod = _load_drift_module()
        shutil.copytree(os.path.join(REPO, "bin"), tmp_path / "bin")
        fam = tmp_path / "bin" / "lib" / "cmd_task.sh"
        text = fam.read_text(encoding="utf-8")
        mutated = text.replace(
            '            --acknowledge) acknowledge="1"; shift ;;', "", 1)
        assert mutated != text, "変異が当たっていない"
        fam.write_text(mutated, encoding="utf-8")
        report = mod.collect_audit_contract_drift(
            bin_path=tmp_path / "bin" / "beacon")
        assert "task done" in report["missing_from_bash"]

    def test_catches_a_stale_exemption(self):
        mod = _load_drift_module()
        mod.AUDIT_SURFACE_EXEMPT["task nonexistent"] = "腐った免除"
        try:
            report = mod.collect_audit_contract_drift()
        finally:
            del mod.AUDIT_SURFACE_EXEMPT["task nonexistent"]
        assert "task nonexistent" in report["stale_exempt"]


def test_audit_drift_is_wired_into_the_overall_report():
    mod = _load_drift_module()
    report = mod.collect_drift()
    for key in ("audit_missing_from_readme", "audit_missing_from_help",
                "audit_missing_from_bash", "audit_suspicious_acknowledge",
                "audit_stale_exempt"):
        assert key in report, f"collect_drift の報告に {key} が無い (配線漏れ)"


def _dispatch_module():
    sys.path.insert(0, REPO)
    import importlib
    return importlib.import_module("beacon_cli.dispatch")


@pytest.fixture
def opportunity_cli(tmp_path, monkeypatch):
    import contextlib
    import io
    mod = _dispatch_module()

    project = tmp_path / "project.json"
    project.write_text('{"name": "t", "milestones": []}', encoding="utf-8")
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(project))

    launched = []

    def _fake_run(root, subcmd, env=None, **kwargs):
        launched.append((subcmd, dict(env or {})))
        return 0

    monkeypatch.setattr(mod, "_run_commands_py", _fake_run)

    def run(argv):
        ns = mod.build_parser().parse_args(argv)
        err, out = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            rc = mod._handle_opportunity(tmp_path, ns)
        return rc, err.getvalue() + out.getvalue(), launched

    return run


def test_contract_cancel_with_only_a_reason_reaches_the_handler(opportunity_cli):
    rc, text, launched = opportunity_cli(
        ["opportunity", "contract", "cancel", "ctr-1", "--reason", "x"])
    assert launched, (
        "handler がサブプロセス起動まで到達していない (手前の関門で止まったか例外)。"
        f"rc={rc} 出力={text}")
    subcmd, env = launched[0]
    assert subcmd == "opportunity_contract_cancel", subcmd
    assert env.get("BEACON_REASON") == "x", env
    assert "AttributeError" not in text and "Traceback" not in text, text


def test_contract_cancel_does_not_forward_the_waiver_env(opportunity_cli):
    _, _, launched = opportunity_cli(
        ["opportunity", "contract", "cancel", "ctr-1", "--reason", "x"])
    assert launched
    _, env = launched[0]
    assert "BEACON_ACKNOWLEDGE" not in env, (
        f"免除の env を転送している (理由必須が崩れる): {env}")


def test_contract_cancel_refuses_the_acknowledge_waiver(opportunity_cli):
    rc, text, launched = opportunity_cli(
        ["opportunity", "contract", "cancel", "ctr-1", "--acknowledge"])
    assert rc == 2, f"拒否されていない: rc={rc} {text}"
    assert not launched, f"拒否したはずなのに起動している: {launched}"
    assert "--acknowledge" in text and "--reason" in text, (
        f"拒否文が「何が使えないか」と「代わりに何を渡すか」を言っていない:\n{text}")


def test_contract_add_refuses_the_audit_flag_too(opportunity_cli):
    rc, text, launched = opportunity_cli(
        ["opportunity", "contract", "add", "opp-1", "desc", "--acknowledge"])
    assert rc == 2, f"黙って受理された: rc={rc} {text}"
    assert not launched, launched


def test_activity_add_form_refuses_the_audit_flags(opportunity_cli):
    for flag, extra in (("--reason", ["v"]), ("--acknowledge", []),
                        ("--outcome", ["v"])):
        rc, text, launched = opportunity_cli(
            ["opportunity", "activity", "opp-1", "説明", flag] + extra)
        assert rc == 2, f"`activity <opp> <desc> {flag}` が黙って受理された: rc={rc} {text}"
        assert not launched, f"{flag}: 拒否したはずなのに起動している: {launched}"


def test_activity_add_form_without_audit_flags_still_works(opportunity_cli):
    rc, text, launched = opportunity_cli(
        ["opportunity", "activity", "opp-1", "説明", "--ball", "self"])
    assert rc != 2, f"正しい呼び出しを拒否した: rc={rc} {text}"
    assert launched, f"handler まで到達していない: rc={rc} {text}"
    assert launched[0][0] == "opportunity_activity", launched[0]
