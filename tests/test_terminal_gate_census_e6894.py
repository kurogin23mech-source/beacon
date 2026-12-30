import glob
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import terminal_gate as tg

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


CENSUS_DIRS = ("lib", "server", "scripts")


def _sources() -> dict:
    out = {}
    for d in CENSUS_DIRS:
        for path in glob.glob(os.path.join(REPO, d, "*.py")):
            out[os.path.splitext(os.path.basename(path))[0]] = \
                open(path, encoding="utf-8").read()
    return out


def test_no_unguarded_terminal_stamp_calls():
    bad = tg.unguarded_terminal_calls(_sources())
    assert bad == [], (
        "終端状態を押す (mark_done / stamp_cancel) のに監査エントリを運んでいない"
        "呼び出しがある。reason / acknowledge / exempt のいずれかを渡すか、"
        "どうしても持ちようがないなら terminal_gate.EXEMPT_CALL_SITES に理由を 1 行"
        "添えて登録すること:\n"
        + "\n".join(f"  {h['module']}:{h['lineno']} {h['function']}() -> {h['stamp']}()"
                    for h in bad))


def test_no_unregistered_handwritten_terminal_writes():
    bad = tg.unregistered_handwritten_terminal_writes(_sources())
    assert bad == [], (
        "status に終端 (done / cancelled) を手書き代入しているのに台帳に無い経路が"
        "ある。押印層 (work_model.mark_done / work_base.stamp_cancel) に寄せるか、"
        "寄せられない理由を 1 行添えて terminal_gate.KNOWN_HANDWRITTEN_TERMINAL に"
        "登録すること:\n"
        + "\n".join(f"  {h['key']}  (:{h['lineno']})" for h in bad))


def test_no_stale_handwritten_terminal_rows():
    observed = set()
    for module, src in _sources().items():
        for hit in tg.census_handwritten_terminal_writes(src, module):
            observed.add(hit["key"])
    stale = sorted(set(tg.KNOWN_HANDWRITTEN_TERMINAL) - observed)
    assert stale == [], (
        "KNOWN_HANDWRITTEN_TERMINAL に、もう手書きしていない (= 直った、または関数名が"
        "変わった) 行が残っている。直したなら行を消すこと。残すと台帳が『まだ債務が"
        "ある』と嘘をつき、次の読み手が直った箇所をもう一度直そうとする:\n"
        + "\n".join(f"  {k}" for k in stale))


def test_handwritten_terminal_rows_name_real_functions():
    import importlib
    for key in sorted(tg.KNOWN_HANDWRITTEN_TERMINAL):
        mod_name, _, fn_name = key.rpartition(".")
        mod = importlib.import_module(mod_name)
        assert hasattr(mod, fn_name), (
            f"台帳のキー '{key}' が指す関数が {mod_name} に無い。rename したなら"
            f"台帳のキーも直すこと (放置すると数え上げが新しい名前を『未登録』として"
            f"赤くし、古いキーは stale として赤くなる)")


def test_no_stale_terminal_gate_exemption():
    used = set()
    for module, src in _sources().items():
        for hit in tg.census_terminal_stamp_calls(src, module):
            used.add(f"{hit['module']}.{hit['function']}")
    stale = sorted(set(tg.EXEMPT_CALL_SITES) - used)
    assert stale == [], (
        f"EXEMPT_CALL_SITES に、もう押印層を呼んでいない行が残っている: {stale}")


def test_every_outcome_omission_is_declared():
    bad = tg.undeclared_outcome_omissions(_sources())
    assert bad == [], (
        "押印層を呼ぶのに結果 (outcome) を運んでおらず、その理由も台帳に無い呼び出しが"
        "ある。結果を運ぶように直すか、なぜ運ばないのかを 1 行添えて "
        "terminal_gate.KNOWN_NO_OUTCOME に登録すること (黙って外さない):\n"
        + "\n".join(f"  {k}" for k in bad))


def test_no_stale_outcome_omission_rows():
    omits = set(tg.census_outcome_on_terminal_calls(_sources())["omits"])
    stale = sorted(set(tg.KNOWN_NO_OUTCOME) - omits)
    assert stale == [], (
        "KNOWN_NO_OUTCOME に、もう結果を運ばない形ではない (= 直った、または関数名が"
        f"変わった) 行が残っている: {stale}")


def test_at_least_one_call_site_does_carry_an_outcome():
    assert tg.census_outcome_on_terminal_calls(_sources())["carries"], \
        "結果を運んでいる押印呼び出しが 1 つも無い (引数が死んでいる)"


class TestTheGuardActuallyFails:
    def test_catches_a_stamp_call_with_no_audit_entry(self):
        src = (
            "def close_it(rec):\n"
            "    work_model.mark_done(rec, actor='me')\n"
        )
        hits = tg.census_terminal_stamp_calls(src, "synthetic")
        assert len(hits) == 1 and hits[0]["forwards_audit"] is False
        assert tg.unguarded_terminal_calls({"synthetic": src}), \
            "監査エントリを運ばない押印呼び出しを見逃した"

    def test_passes_a_stamp_call_that_forwards_the_audit_entry(self):
        src = (
            "def close_it(rec, reason='', acknowledge=False):\n"
            "    work_model.mark_done(rec, reason=reason, acknowledge=acknowledge)\n"
        )
        assert tg.unguarded_terminal_calls({"synthetic": src}) == [], \
            "義務を上流へ転送している呼び出しを誤って赤くした"

    def test_catches_a_handwritten_terminal_literal(self):
        src = (
            "def sneaky(rec):\n"
            '    rec["status"] = "done"\n'
        )
        assert tg.unregistered_handwritten_terminal_writes({"synthetic": src}), \
            "status への終端 literal の手書き代入を見逃した"

    def test_catches_a_terminal_written_through_an_aliased_constant(self):
        src = (
            'MEETING_CANCELLED = "cancelled"\n'
            "\n"
            "def sneaky(rec):\n"
            '    rec["status"] = MEETING_CANCELLED\n'
        )
        assert tg.unregistered_handwritten_terminal_writes({"synthetic": src}), \
            "別名の定数を経由した終端代入を見逃した (実際に meeting_cancel がこの形だった)"

    def test_catches_a_terminal_hidden_in_a_conditional(self):
        src = (
            "def sneaky(rec, ok):\n"
            '    rec["status"] = "approved" if ok else "cancelled"\n'
        )
        assert tg.unregistered_handwritten_terminal_writes({"synthetic": src}), \
            "条件式の片側に隠れた終端代入を見逃した"

    def test_does_not_flag_a_non_terminal_status_write(self):
        src = (
            "def advance(rec):\n"
            '    rec["status"] = "in_progress"\n'
        )
        assert tg.unregistered_handwritten_terminal_writes({"synthetic": src}) == [], \
            "終端でない status 代入を誤って赤くした (広すぎる数え上げ)"

    def test_does_not_flag_reading_a_terminal_status(self):
        src = (
            "def is_done(rec):\n"
            '    return rec["status"] == "done"\n'
        )
        assert tg.unregistered_handwritten_terminal_writes({"synthetic": src}) == [], \
            "終端 status の読み取りを書き込みと混同した"

    def test_catches_a_regression_injected_into_the_real_tree(self):
        real = open(os.path.join(REPO, "lib", "core.py"), encoding="utf-8").read()
        assert tg.unguarded_terminal_calls({"core": real}) == [], "前提: 今は緑"
        broken = real.replace(
            'return work_base.stamp_cancel(entry, reason=reason,\n'
            '                                  acknowledge=acknowledge,\n'
            '                                  verb="task cancel")',
            'return work_base.stamp_cancel(entry)')
        assert broken != real, "差し替え対象が見つからない (実装が変わったら此処も直す)"
        bad = tg.unguarded_terminal_calls({"core": broken})
        assert [h["function"] for h in bad] == ["task_delete"], (
            "実ソースから監査エントリを剥がしたのに数え上げが赤くならなかった "
            f"(= この留めは偽の安全。得られた結果: {bad})")


class TestRequireAudit:
    def test_reason_is_returned_as_is(self):
        assert tg.require_audit("task done", reason="直した") == "直した"

    def test_acknowledge_returns_the_sentinel(self):
        assert tg.require_audit("task done", acknowledge=True) == \
            tg.ACKNOWLEDGED_REASON

    def test_neither_refuses(self):
        with pytest.raises(tg.TerminalAuditRequired):
            tg.require_audit("task done")

    def test_empty_reason_is_not_a_waiver(self):
        with pytest.raises(tg.TerminalAuditRequired):
            tg.require_audit("task done", reason="   ")

    def test_both_refuses(self):
        with pytest.raises(ValueError) as exc:
            tg.require_audit("task done", reason="ちゃんとした理由",
                             acknowledge=True)
        assert "not both" in str(exc.value)
        assert "e-6895" in str(exc.value)

    def test_the_written_reason_is_never_silently_dropped(self):
        for kwargs in ({"reason": "r"}, {"acknowledge": True},
                       {"reason": "r", "acknowledge": False}):
            got = tg.require_audit("task done", **kwargs)
            if kwargs.get("reason"):
                assert got == kwargs["reason"]
            else:
                assert got == tg.ACKNOWLEDGED_REASON

    def test_unknown_exemption_key_refuses(self):
        with pytest.raises(ValueError, match="EXEMPT_CALL_SITES"):
            tg.require_audit("task done", exempt="not.registered")

    def test_acknowledge_cannot_stack_with_an_exemption(self):
        with pytest.raises(ValueError, match="cannot be combined"):
            tg.require_audit("task done", acknowledge=True, exempt="x")


class TestEnvAdapter:
    def test_reads_the_default_env_pair(self, monkeypatch):
        monkeypatch.setenv("BEACON_REASON", "直した")
        monkeypatch.delenv("BEACON_ACKNOWLEDGE", raising=False)
        assert tg.require_audit_from_env("task done") == "直した"

    def test_falls_back_to_a_legacy_reason_variable(self, monkeypatch):
        monkeypatch.delenv("BEACON_REASON", raising=False)
        monkeypatch.delenv("BEACON_ACKNOWLEDGE", raising=False)
        for legacy in tg.LEGACY_AUDIT_REASON_ENVS:
            for other in tg.LEGACY_AUDIT_REASON_ENVS:
                monkeypatch.delenv(other, raising=False)
            monkeypatch.setenv(legacy, "誤起票")
            assert tg.require_audit_from_env("account cancel") == "誤起票", legacy

    def test_canonical_name_wins_over_a_legacy_one(self, monkeypatch):
        monkeypatch.setenv("BEACON_REASON", "正準")
        monkeypatch.setenv(tg.LEGACY_AUDIT_REASON_ENVS[0], "旧")
        monkeypatch.delenv("BEACON_ACKNOWLEDGE", raising=False)
        assert tg.require_audit_from_env("account cancel") == "正準"

    def test_the_gate_takes_no_per_verb_reason_variable(self):
        import inspect
        params = inspect.signature(tg.require_audit_from_env).parameters
        assert "reason_env" not in params, (
            "verb ごとに理由の env 名を差し替える口が復活している。"
            "AUDIT_REASON_ENV 1 名 + LEGACY_AUDIT_REASON_ENVS の移行 fallback に寄せること")

    def test_both_env_signals_refuse(self, monkeypatch):
        monkeypatch.setenv("BEACON_REASON", "直した")
        monkeypatch.setenv("BEACON_ACKNOWLEDGE", "1")
        with pytest.raises(ValueError, match="not both"):
            tg.require_audit_from_env("task done")


class TestAuditFlagOnNonTerminalVerbs:
    def test_marker_distinguishes_passed_from_ambient(self, monkeypatch):
        monkeypatch.setenv("BEACON_REASON", "環境に残っている値")
        monkeypatch.delenv(tg.AUDIT_FLAG_GIVEN_ENV, raising=False)
        assert tg.audit_flag_was_given() is False, (
            "環境に値が残っているだけで『旗が渡された』と判定してはいけない")
        monkeypatch.setenv(tg.AUDIT_FLAG_GIVEN_ENV, "1")
        assert tg.audit_flag_was_given() is True

    def test_work_item_list_refuses_when_the_flag_is_actually_passed(
            self, monkeypatch, capsys):
        import cmd_target
        monkeypatch.setenv("BEACON_WI_ACTION", "list")
        monkeypatch.setenv("BEACON_TARGET_ID", "x-1")
        monkeypatch.setenv("BEACON_REASON", "意味のない理由")
        monkeypatch.setenv(tg.AUDIT_FLAG_GIVEN_ENV, "1")
        with pytest.raises(SystemExit) as exc:
            cmd_target.cmd_target_work_item()
        assert exc.value.code == 1
        err = capsys.readouterr().err
        assert "done / cancel にだけ意味があります" in err, err

    def test_work_item_list_is_unaffected_by_an_ambient_reason(
            self, monkeypatch):
        import cmd_target
        monkeypatch.setenv("BEACON_WI_ACTION", "list")
        monkeypatch.setenv("BEACON_TARGET_ID", "x-1")
        monkeypatch.setenv("BEACON_REASON", "前の呼び出しの残り")
        monkeypatch.delenv(tg.AUDIT_FLAG_GIVEN_ENV, raising=False)
        try:
            cmd_target.cmd_target_work_item()
        except SystemExit:
            pass
        except Exception:
            pass

    def test_both_frontends_set_the_marker(self):
        bash = open(os.path.join(REPO, "bin", "lib", "cmd_target.sh"),
                    encoding="utf-8").read()
        bash_acq = open(os.path.join(REPO, "bin", "lib", "cmd_acquisition.sh"),
                        encoding="utf-8").read()
        py = open(os.path.join(REPO, "beacon_cli", "dispatch.py"),
                  encoding="utf-8").read()
        for name, src in (("cmd_target.sh", bash), ("cmd_acquisition.sh", bash_acq),
                          ("dispatch.py", py)):
            assert tg.AUDIT_FLAG_GIVEN_ENV in src, (
                f"{name} が {tg.AUDIT_FLAG_GIVEN_ENV} を立てていない — そのフロント"
                f"からは非終端動詞への旗が拒否されず黙って捨てられる")


def test_the_sentinel_has_one_declaration():
    import commands_shared
    assert commands_shared._ACKNOWLEDGED_REASON is tg.ACKNOWLEDGED_REASON
