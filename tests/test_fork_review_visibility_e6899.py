import json
import os

import pytest

import commands_shared as cs


@pytest.fixture
def ledger_in_tmp(tmp_path, monkeypatch):
    shared = tmp_path / "shared-git"
    shared.mkdir()
    triggers = tmp_path / "cwd-beacon" / "triggers"
    triggers.mkdir(parents=True)
    monkeypatch.setattr(cs, "_worktree_shared_dir", lambda: str(shared))
    monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(triggers))
    return {"shared": shared, "triggers": triggers,
            "ledger": shared / cs._REVIEW_DONE_DIR}


def _fire_due(triggers, review_type, pr_number):
    path = triggers / cs.review_due_filename(review_type, pr_number)
    path.write_text(json.dumps({"review": review_type}), encoding="utf-8")
    return path


class TestLedger:
    def test_records_and_reads_back(self, ledger_in_tmp):
        assert cs.record_review_done_across_worktrees("ax", "796") == \
            cs.RECORDED_SHARED
        assert cs._read_review_done_ledger() == {(cs.REF_KIND_PR, "796"): ["ax"]}

    def test_is_idempotent(self, ledger_in_tmp):
        cs.record_review_done_across_worktrees("ax", "796")
        cs.record_review_done_across_worktrees("ax", "796")
        assert cs._read_review_done_ledger()[(cs.REF_KIND_PR, "796")] == ["ax"]

    def test_accumulates_multiple_types_per_pr(self, ledger_in_tmp):
        cs.record_review_done_across_worktrees("ax", "796")
        cs.record_review_done_across_worktrees("maintainability", "796")
        assert sorted(cs._read_review_done_ledger()[(cs.REF_KIND_PR, "796")]) == [
            "ax", "maintainability"]

    def test_separates_prs(self, ledger_in_tmp):
        cs.record_review_done_across_worktrees("ax", "796")
        cs.record_review_done_across_worktrees("ax", "797")
        assert set(cs._read_review_done_ledger()) == {
            (cs.REF_KIND_PR, "796"), (cs.REF_KIND_PR, "797")}

    def test_lives_in_the_shared_dir_not_the_cwd(self, ledger_in_tmp):
        cs.record_review_done_across_worktrees("ax", "796")
        assert (ledger_in_tmp["ledger"] / "pr-796-ax.json").exists()
        assert not (ledger_in_tmp["triggers"] / cs._REVIEW_DONE_DIR).exists()

    @pytest.mark.parametrize("rtype,pr", [("", "796"), ("ax", ""), ("", "")])
    def test_refuses_empty_inputs(self, ledger_in_tmp, rtype, pr):
        assert cs.record_review_done_across_worktrees(rtype, pr) == \
            cs.RECORDED_FAILED
        assert cs._read_review_done_ledger() == {}

    def test_missing_ledger_reads_as_empty_not_crash(self, ledger_in_tmp):
        assert cs._read_review_done_ledger() == {}

    def test_one_corrupt_file_does_not_blank_the_whole_ledger(self, ledger_in_tmp):
        cs.record_review_done_across_worktrees("ax", "796")
        (ledger_in_tmp["ledger"] / "pr-900-broken.json").write_text(
            "not json at all", encoding="utf-8")
        assert cs._read_review_done_ledger() == {(cs.REF_KIND_PR, "796"): ["ax"]}

    def test_wrong_shape_file_is_ignored(self, ledger_in_tmp):
        ledger_in_tmp["ledger"].mkdir(parents=True, exist_ok=True)
        (ledger_in_tmp["ledger"] / "pr-901-x.json").write_text(
            '["ax"]', encoding="utf-8")
        assert cs._read_review_done_ledger() == {}

    def test_forget_drops_only_that_pr(self, ledger_in_tmp):
        cs.record_review_done_across_worktrees("ax", "796")
        cs.record_review_done_across_worktrees("ax", "797")
        cs.forget_review_done_across_worktrees("796")
        assert set(cs._read_review_done_ledger()) == {(cs.REF_KIND_PR, "797")}

    def test_forget_is_safe_when_absent(self, ledger_in_tmp):
        cs.forget_review_done_across_worktrees("999")
        assert cs._read_review_done_ledger() == {}


class TestParentSeesTheForksReview:
    def test_parent_blocks_before_the_fork_records_it(self, ledger_in_tmp):
        _fire_due(ledger_in_tmp["triggers"], "ax", "787")
        _fire_due(ledger_in_tmp["triggers"], "maintainability", "787")
        assert sorted(cs._pr_open_review_nudge_pending_types("787")) == [
            "ax", "maintainability"]

    def test_parent_passes_after_the_fork_records_it(self, ledger_in_tmp):
        _fire_due(ledger_in_tmp["triggers"], "ax", "787")
        _fire_due(ledger_in_tmp["triggers"], "maintainability", "787")
        cs.record_review_done_across_worktrees("ax", "787")
        cs.record_review_done_across_worktrees("maintainability", "787")
        assert (ledger_in_tmp["triggers"]
                / cs.review_due_filename("ax", "787")).exists()
        assert cs._pr_open_review_nudge_pending_types("787") == []

    def test_partial_fork_review_still_blocks_on_the_rest(self, ledger_in_tmp):
        _fire_due(ledger_in_tmp["triggers"], "ax", "787")
        _fire_due(ledger_in_tmp["triggers"], "maintainability", "787")
        cs.record_review_done_across_worktrees("ax", "787")
        assert cs._pr_open_review_nudge_pending_types("787") == ["maintainability"]

    def test_ledger_for_another_pr_does_not_unblock_this_one(self, ledger_in_tmp):
        _fire_due(ledger_in_tmp["triggers"], "ax", "787")
        cs.record_review_done_across_worktrees("ax", "796")
        assert cs._pr_open_review_nudge_pending_types("787") == ["ax"]

    def test_no_triggers_means_nothing_pending(self, ledger_in_tmp):
        assert cs._pr_open_review_nudge_pending_types("787") == []


class TestNoNeedForTheSkipEscapeHatch:
    def test_override_is_not_needed_once_the_fork_recorded_it(self, ledger_in_tmp,
                                                              monkeypatch):
        monkeypatch.delenv("BEACON_PR_REVIEW_OVERRIDE", raising=False)
        _fire_due(ledger_in_tmp["triggers"], "ax", "787")
        cs.record_review_done_across_worktrees("ax", "787")
        assert cs._pr_open_review_nudge_pending_types("787") == []
        assert os.environ.get("BEACON_PR_REVIEW_OVERRIDE") is None


class TestSharedDirResolution:
    def test_resolves_inside_this_repository(self):
        shared = cs._worktree_shared_dir()
        assert shared, "git repo の中なのに共有ディレクトリが取れない"
        assert os.path.isabs(shared)

    def test_falls_back_to_cwd_triggers_when_unavailable(self, tmp_path,
                                                         monkeypatch):
        triggers = tmp_path / "triggers"
        triggers.mkdir()
        monkeypatch.setattr(cs, "_worktree_shared_dir", lambda: None)
        monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(triggers))
        directory, shared = cs._review_done_dir()
        assert directory == str(triggers / cs._REVIEW_DONE_DIR)
        assert shared is False

    def test_fallback_is_announced_not_silent(self, monkeypatch, capsys):
        def _boom(*_a, **_kw):
            raise OSError("git not found")
        monkeypatch.setattr(cs.subprocess, "run", _boom)
        assert cs._worktree_shared_dir() is None
        assert "fork で実施したレビューは親に伝わりません" in capsys.readouterr().err

    def test_outside_a_git_repo_is_quiet(self, monkeypatch):
        class _R:
            returncode = 128
            stdout = ""
        monkeypatch.setattr(cs.subprocess, "run", lambda *a, **k: _R())
        assert cs._worktree_shared_dir() is None


class TestProbeIsRegistered:
    def test_the_new_git_probe_is_in_the_census(self):
        import importlib.util
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        path = os.path.join(root, "scripts", "check-worktree-probe-census.py")
        spec = importlib.util.spec_from_file_location("_wpc", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert ("lib/commands_shared.py", "_worktree_shared_dir") in mod.CENSUS


class TestConcurrentWritesDoNotLoseRecords:
    def test_two_records_for_different_prs_both_survive(self, ledger_in_tmp):
        cs.record_review_done_across_worktrees("ax", "787")
        cs.record_review_done_across_worktrees("maintainability", "500")
        ledger = cs._read_review_done_ledger()
        assert ledger.get((cs.REF_KIND_PR, "787")) == ["ax"], "先に書いた記録が消えた"
        assert ledger.get((cs.REF_KIND_PR, "500")) == ["maintainability"]

    def test_many_concurrent_writers_all_survive(self, ledger_in_tmp):
        import threading
        pairs = [("ax", str(900 + i)) for i in range(12)]
        pairs += [("maintainability", str(900 + i)) for i in range(12)]
        threads = [threading.Thread(
            target=cs.record_review_done_across_worktrees, args=(t, pr))
            for t, pr in pairs]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        ledger = cs._read_review_done_ledger()
        for rtype, pr in pairs:
            assert rtype in (ledger.get((cs.REF_KIND_PR, pr)) or []), (
                f"{pr}/{rtype} が落ちた")

    def test_one_fact_one_file(self, ledger_in_tmp):
        cs.record_review_done_across_worktrees("ax", "787")
        cs.record_review_done_across_worktrees("maintainability", "787")
        files = sorted(p.name for p in ledger_in_tmp["ledger"].iterdir())
        assert files == ["pr-787-ax.json", "pr-787-maintainability.json"]

    def test_no_tmp_file_is_left_behind(self, ledger_in_tmp):
        cs.record_review_done_across_worktrees("ax", "787")
        assert not [p for p in ledger_in_tmp["ledger"].iterdir()
                    if p.name.endswith(".tmp")]


class TestTheClaimMatchesReality:
    def test_shared_is_reported_when_shared(self, ledger_in_tmp):
        assert cs.record_review_done_across_worktrees("ax", "787") == \
            cs.RECORDED_SHARED

    def test_cwd_only_is_reported_when_not_shared(self, tmp_path, monkeypatch):
        triggers = tmp_path / "triggers"
        triggers.mkdir()
        monkeypatch.setattr(cs, "_worktree_shared_dir", lambda: None)
        monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(triggers))
        assert cs.record_review_done_across_worktrees("ax", "787") == \
            cs.RECORDED_CWD_ONLY

    def test_the_three_states_are_distinct(self):
        assert len({cs.RECORDED_SHARED, cs.RECORDED_CWD_ONLY,
                    cs.RECORDED_FAILED}) == 3

    def test_failure_is_reported_when_the_write_fails(self, ledger_in_tmp,
                                                      monkeypatch):
        def _boom(*_a, **_kw):
            raise OSError("disk full")
        monkeypatch.setattr(cs.os, "makedirs", _boom)
        assert cs.record_review_done_across_worktrees("ax", "787") == \
            cs.RECORDED_FAILED


class TestSubtractionIsDisclosedWithProvenance:
    def test_record_carries_provenance(self, ledger_in_tmp):
        cs.record_review_done_across_worktrees("ax", "787")
        prov = cs.review_done_provenance("787")
        assert len(prov) == 1
        rec = prov[0]
        assert rec["pr"] == "787" and rec["review_type"] == "ax"
        assert rec["recorded_at"] and rec["recorded_in_cwd"]
        assert rec["shared"] is True

    def test_subtraction_is_announced(self, ledger_in_tmp, capsys):
        _fire_due(ledger_in_tmp["triggers"], "ax", "787")
        cs.record_review_done_across_worktrees("ax", "787")
        capsys.readouterr()
        assert cs._pr_open_review_nudge_pending_types("787") == []
        err = capsys.readouterr().err
        assert "関門から差し引きました" in err
        assert "ax:" in err

    def test_nothing_is_announced_when_nothing_is_subtracted(self, ledger_in_tmp,
                                                             capsys):
        _fire_due(ledger_in_tmp["triggers"], "ax", "787")
        capsys.readouterr()
        cs._pr_open_review_nudge_pending_types("787")
        assert "差し引きました" not in capsys.readouterr().err

    def test_a_hand_written_record_is_flagged_as_provenance_less(
            self, ledger_in_tmp, capsys):
        ledger_in_tmp["ledger"].mkdir(parents=True, exist_ok=True)
        (ledger_in_tmp["ledger"] / "pr-787-ax.json").write_text(
            json.dumps({"pr": "787", "review_type": "ax"}), encoding="utf-8")
        _fire_due(ledger_in_tmp["triggers"], "ax", "787")
        capsys.readouterr()
        assert cs._pr_open_review_nudge_pending_types("787") == []
        err = capsys.readouterr().err
        assert "出自不明" in err or "出自がありません" in err, (
            "出自の無い記録で関門が外れたのに、そのことが開示されていない\n" + err)
