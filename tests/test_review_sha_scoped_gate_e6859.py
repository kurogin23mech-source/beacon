import json

import pytest

import commands
import commands_shared as cs
import review_spine as rs

HEAD = "1111111111111111111111111111111111111111"
NEXT = "2222222222222222222222222222222222222222"


def _derive(performed=(), skipped=(), head=HEAD, required=("ax", "maintainability")):
    return rs.derive_pr_review_obligations(
        required=list(required), performed=list(performed),
        skipped=list(skipped), head_sha=head)


def test_a_review_pinned_to_this_head_is_credited():
    ob = _derive([{"review_type": "ax", "reviewed_sha": HEAD, "sha_pinned": True}])
    assert ob["satisfied"] == ["ax"]
    assert ob["owed"] == ["maintainability"]


def test_a_review_pinned_to_another_sha_is_owed_again():
    ob = _derive([{"review_type": "ax", "reviewed_sha": HEAD, "sha_pinned": True}],
                 head=NEXT)
    assert ob["satisfied"] == []
    assert ob["owed"] == ["ax", "maintainability"]
    assert ob["stale"] == [{"review": "ax", "reviewed_sha": HEAD}]


def test_a_legacy_record_without_the_field_is_still_credited_but_disclosed():
    ob = _derive([{"review_type": "ax"}], head=NEXT)
    assert ob["owed"] == ["maintainability"]
    assert ob["legacy_no_sha"] == ["ax"]
    assert ob["satisfied"] == [], "旧記録を『この head に対して実施』と偽っている"


def test_a_new_record_that_failed_to_pin_is_NOT_credited():
    ob = _derive([{"review_type": "ax", "reviewed_sha": "", "sha_pinned": False}],
                 head=HEAD)
    assert ob["owed"] == ["ax", "maintainability"]
    assert [u["review"] for u in ob["unpinned"]] == ["ax"]


def test_an_unpinned_record_is_not_credited_EVEN_IF_its_sha_matches_head():
    ob = _derive([{"review_type": "ax", "reviewed_sha": HEAD, "sha_pinned": False}],
                 head=HEAD)
    assert ob["satisfied"] == [], "pin していないと名乗る記録を差し引いた"
    assert "ax" in ob["owed"]
    assert [u["review"] for u in ob["unpinned"]] == ["ax"]


def test_a_record_claiming_to_be_pinned_with_an_empty_sha_is_not_trusted():
    ob = _derive([{"review_type": "ax", "reviewed_sha": "", "sha_pinned": True}])
    assert "ax" in ob["owed"]
    assert [u["review"] for u in ob["unpinned"]] == ["ax"]


def test_an_unknown_head_credits_nothing_pinned():
    ob = _derive([{"review_type": "ax", "reviewed_sha": HEAD, "sha_pinned": True}],
                 head="")
    assert ob["head_known"] is False
    assert ob["satisfied"] == []
    assert ob["owed"] == ["ax", "maintainability"]


def test_a_reason_bearing_skip_is_credited_only_for_the_head_it_was_made_on():
    same = _derive(skipped=[{"review_type": "ax", "skipped_at_sha": HEAD,
                             "signal": "human-session"}], head=HEAD)
    assert same["owed"] == ["maintainability"]
    assert same["skipped"] == [{"review": "ax", "skipped_at_sha": HEAD,
                                "signal": "human-session"}]
    assert same["stale_skipped"] == []

    moved = _derive(skipped=[{"review_type": "ax", "skipped_at_sha": HEAD}], head=NEXT)
    assert moved["owed"] == ["ax", "maintainability"]
    assert moved["skipped"] == []
    assert moved["stale_skipped"] == [{"review": "ax", "skipped_at_sha": HEAD}]


def test_a_skip_without_a_sha_is_not_credited():
    no_sha = _derive(skipped=[{"review_type": "ax", "skipped_at_sha": ""}], head=HEAD)
    assert "ax" in no_sha["owed"] and no_sha["skipped"] == []
    assert no_sha["stale_skipped"] == [{"review": "ax", "skipped_at_sha": ""}]
    bare = _derive(skipped=["ax"], head=HEAD)
    assert "ax" in bare["owed"]
    unknown = _derive(skipped=[{"review_type": "ax", "skipped_at_sha": HEAD}], head="")
    assert "ax" in unknown["owed"]


def test_a_stale_skip_and_a_stale_review_share_one_bucket():
    ob = _derive(performed=[{"review_type": "ax", "reviewed_sha": HEAD,
                             "sha_pinned": True}],
                 skipped=[{"review_type": "ax", "skipped_at_sha": HEAD}], head=NEXT)
    assert [x["review"] for x in ob["stale"]] == ["ax"]
    assert ob["stale_skipped"] == []


def _gate_ci_module():
    import importlib.util
    import os
    spec = importlib.util.spec_from_file_location(
        "_gate_ci", os.path.join(os.path.dirname(__file__), "..",
                                 "scripts", "review-gate-ci.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_required_set_comes_from_the_registry_not_a_literal(monkeypatch):
    assert rs.required_pr_open_review_types(), "必須種別が空"
    monkeypatch.setattr(
        rs, "batch_review_types_for_node",
        lambda node, registry=None: [{"review": "FROM-THE-REGISTRY",
                                      "judge_run": True}])
    assert rs.required_pr_open_review_types() == ["FROM-THE-REGISTRY"], (
        "registry から導出していない (リテラルを返している)")


def test_the_ci_required_check_delegates_instead_of_recomputing(monkeypatch):
    mod = _gate_ci_module()
    monkeypatch.setattr(rs, "required_pr_open_review_types",
                        lambda *a, **k: ["ONLY-FROM-THE-SINGLE-SOURCE"])
    assert mod.required_review_types() == ["ONLY-FROM-THE-SINGLE-SOURCE"], (
        "CI 側が独立に計算している — 片方を変えても追従しない")


def test_the_skip_reader_reads_what_the_skip_writer_writes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(
        json.dumps({"name": "t", "milestones": []}), encoding="utf-8")
    rec = rs.build_review_skip_record(
        review_type="ax", ref_kind="pr", ref="42", reason="docs のみ",
        actor="human", gate={"signal": "human-session"}, at="2026-11-05T00:00:00Z")
    rec["repo"] = "o/r"
    rec["skipped_at_sha"] = HEAD
    with open(tmp_path / ".beacon" / "review-skips.jsonl", "w",
              encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    got = cs.read_pr_review_skips("42", "o/r")
    assert [g["review_type"] for g in got] == ["ax"], got
    assert got[0]["skipped_at_sha"] == HEAD
    assert cs.read_pr_review_skips("42", "other/app") == []


def test_a_corrupt_skip_line_does_not_erase_the_rest(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(
        json.dumps({"name": "t", "milestones": []}), encoding="utf-8")
    with open(tmp_path / ".beacon" / "review-skips.jsonl", "w",
              encoding="utf-8") as f:
        f.write("{ not json\n")
        f.write(json.dumps({"review_type": "ax", "ref_kind": "pr", "ref": "42",
                            "repo": "o/r", "gate": {"signal": "human-session"}},
                           ensure_ascii=False) + "\n")
    assert [g["review_type"] for g in cs.read_pr_review_skips("42", "o/r")] == ["ax"]


def test_resolve_pr_head_does_not_touch_live_github_under_test(monkeypatch):
    monkeypatch.setenv("BEACON_TEST_MODE", "1")
    sha, _state, err = cs.resolve_pr_head("42", "o/r")
    assert sha == "" and "試験中" in err


def test_a_stubbed_adapter_is_not_blocked_by_that_guard(monkeypatch):
    import _gh_head_stub
    _gh_head_stub.install(monkeypatch, {"42": HEAD})
    sha, state, err = cs.resolve_pr_head("42", "o/r")
    assert (sha, state, err) == (HEAD, "OPEN", "")


def test_the_ledger_record_carries_the_reviewed_sha(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "_review_done_dir",
                        lambda: (str(tmp_path / "ledger"), True))
    state = cs.record_review_done_across_worktrees(
        "ax", "42", "o/r", reviewed_sha=HEAD)
    assert state == cs.RECORDED_SHARED
    rec = cs.review_done_provenance("42")[0]
    assert rec["reviewed_sha"] == HEAD
    assert rec["sha_pinned"] is True


def test_the_ledger_record_marks_an_unpinned_write_as_such(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "_review_done_dir",
                        lambda: (str(tmp_path / "ledger"), True))
    cs.record_review_done_across_worktrees("ax", "42", "o/r", reviewed_sha="")
    rec = cs.review_done_provenance("42")[0]
    assert rec["sha_pinned"] is False


@pytest.mark.parametrize("bucket,needle", [
    ("legacy_no_sha", "意味しません"),
    ("unpinned", "差し引きません"),
    ("skipped", "コミットを積むと免除は効かなくなります"),
    ("stale", "もう一度要ります"),
    ("stale_skipped", "免除は"),
])
def test_every_weakening_bucket_is_disclosed(bucket, needle):
    ob = {"head_sha": NEXT, "provenance": [], "satisfied": [],
          "legacy_no_sha": [], "unpinned": [], "stale": [], "skipped": [],
          "stale_skipped": []}
    if bucket == "legacy_no_sha":
        ob["legacy_no_sha"] = ["ax"]
    elif bucket == "unpinned":
        ob["unpinned"] = [{"review": "ax", "reason": "pin できていません"}]
    elif bucket == "skipped":
        ob["skipped"] = [{"review": "ax", "skipped_at_sha": HEAD}]
    elif bucket == "stale_skipped":
        ob["stale_skipped"] = [{"review": "ax", "skipped_at_sha": HEAD}]
    else:
        ob["stale"] = [{"review": "ax", "reviewed_sha": HEAD}]
    lines = "\n".join(cs.format_pr_review_obligation_disclosure(ob))
    assert needle in lines, f"{bucket} を開示していない:\n{lines}"


def test_a_satisfied_type_discloses_which_sha_and_whose_record():
    ob = {"head_sha": HEAD, "satisfied": ["ax"],
          "legacy_no_sha": [], "unpinned": [], "stale": [], "skipped": [],
          "provenance": [{"review_type": "ax", "reviewed_sha": HEAD,
                          "recorded_by": "someone", "recorded_at": "2026-11-05"}]}
    line = "\n".join(cs.format_pr_review_obligation_disclosure(ob))
    assert HEAD[:12] in line and "someone" in line, line


def _marker_env(tmp_path, monkeypatch):
    tdir = tmp_path / "triggers"
    tdir.mkdir(exist_ok=True)
    monkeypatch.setattr(cs, "_get_triggers_dir", lambda: str(tdir))
    return tdir


def test_the_nudge_marker_records_which_diff_was_reviewed(tmp_path, monkeypatch):
    _marker_env(tmp_path, monkeypatch)
    cs.write_reviewed_marker("838", "o/r", HEAD)
    assert cs.reviewed_marker_sha("838", "o/r") == HEAD


def test_the_nudge_refires_after_a_commit_is_pushed(tmp_path, monkeypatch):
    import cmd_trigger
    _marker_env(tmp_path, monkeypatch)
    cs.write_reviewed_marker("838", "o/r", HEAD)
    assert cmd_trigger._reviewed_marker_covers_head("838", "o/r", HEAD) is True, (
        "見た差分のままなら促しを抑止してよい")
    assert cmd_trigger._reviewed_marker_covers_head("838", "o/r", NEXT) is False, (
        "コミットを積んだのに促しを抑止している (= 促しが消えたままになる)")


@pytest.mark.parametrize("marker_sha,head,why", [
    (None, HEAD, "マーカーが無い (まだ一度も実施していない)"),
    (HEAD, "", "head が取れない (一致を確かめられない)"),
])
def test_the_nudge_errs_toward_firing(tmp_path, monkeypatch, marker_sha, head, why):
    import cmd_trigger
    _marker_env(tmp_path, monkeypatch)
    if marker_sha:
        cs.write_reviewed_marker("838", "o/r", marker_sha)
    assert cmd_trigger._reviewed_marker_covers_head("838", "o/r", head) is False, why


def test_a_legacy_marker_without_a_sha_does_not_suppress_the_nudge(
        tmp_path, monkeypatch):
    import cmd_trigger
    tdir = _marker_env(tmp_path, monkeypatch)
    with open(cs._pr_open_reviewed_marker_path("838", "o/r"), "w",
              encoding="utf-8") as f:
        f.write("ax")
    assert cs.reviewed_marker_sha("838", "o/r") == ""
    assert cmd_trigger._reviewed_marker_covers_head("838", "o/r", HEAD) is False


def test_the_anchor_asks_github_for_the_head(tmp_path, monkeypatch):
    import inspect
    import cmd_trigger
    src = inspect.getsource(
        cmd_trigger._auto_fire_pr_open_review_triggers_for_open_prs)
    assert "headRefOid" in src, "gh に head を聞いていない"
    assert "_reviewed_marker_covers_head" in src, "head を見た抑止判定を通っていない"


def test_the_reviewed_sha_survives_in_the_append_only_decision_arm(monkeypatch):
    captured = {}

    class _Client:
        def record_decision(self, project_id, payload):
            captured.update(payload)

    import contextlib
    monkeypatch.setattr(cs, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(cs, "_get_api_client",
                        lambda: (_Client(), {"project_id": "p"}))
    monkeypatch.setattr(cs, "best_effort_decision_write",
                        lambda *a, **k: contextlib.nullcontext())
    commands._record_review_adjudication_decision(
        "ax", "838", "採用 1 / 却下 0", [], "o/r", no_findings=False,
        reviewed_sha=HEAD)
    assert captured, "判断記録が書かれていない"
    assert f"sha:{HEAD}" in captured.get("evidence", []), (
        "どの差分に対する実施かが追記記録に残っていない: "
        + str(captured.get("evidence")))


@pytest.mark.parametrize("performed,skipped,winner", [
    ([{"review_type": "ax", "reviewed_sha": HEAD, "sha_pinned": True}],
     [{"review_type": "ax", "skipped_at_sha": HEAD}], "satisfied"),
    ([{"review_type": "ax"}],
     [{"review_type": "ax", "skipped_at_sha": HEAD}], "legacy_no_sha"),
    ([], [{"review_type": "ax", "skipped_at_sha": HEAD}], "skipped"),
])
def test_one_type_is_disclosed_in_exactly_one_bucket(performed, skipped, winner):
    ob = _derive(performed, skipped, head=HEAD)
    buckets = {
        "satisfied": list(ob["satisfied"]),
        "legacy_no_sha": list(ob["legacy_no_sha"]),
        "skipped": [s["review"] for s in ob["skipped"]],
    }
    hit = [name for name, types in buckets.items() if "ax" in types]
    assert hit == [winner], f"バケツが {hit} (期待: [{winner}]) — {buckets}"
    lines = cs.format_pr_review_obligation_disclosure(
        {**ob, "provenance": [{"review_type": "ax", "reviewed_sha": HEAD}]})
    ax_lines = [l for l in lines if " ax:" in l]
    assert len(ax_lines) == 1, "開示が 1 種別について 2 行以上出ている:\n" + "\n".join(ax_lines)


@pytest.mark.parametrize("value,ok", [
    ("1ccc819d12d06f043ed51483b30539ab9aef5177", True),
    ("1ccc819", True),
    ("a3f91", False),
    ("not-a-real-sha!!", False),
    ("ZZZZZZZ", False),
    ("", False),
])
def test_the_sha_shape_is_checked(value, ok):
    assert cs.is_commit_sha_shaped(value) is ok


def test_the_gate_messages_are_pure_builders():
    ob = _derive([], [], head="")
    ob["head_error"] = "gh が落ちている"
    msg = cs.format_review_head_unresolved_error(
        ob, action="merge", pr_number="838", pr_repo="o/r")
    assert "merge できません" in msg and "gh が落ちている" in msg
    assert "gh api repos/o/r/pulls/838" in msg, "復帰手順にリポジトリが入っていない"

    ob2 = _derive([{"review_type": "ax", "reviewed_sha": HEAD, "sha_pinned": True}],
                  [], head=NEXT)
    blocked = cs.format_review_gate_block_error(ob2, action="approve",
                                                pr_number="838")
    assert "積まれた" in blocked, "一度やったのに赤い理由を言っていない"
    assert "beacon review status" in blocked


def test_the_stale_fact_is_stated_in_exactly_one_place():
    ob = _derive([{"review_type": "ax", "reviewed_sha": HEAD, "sha_pinned": True}],
                 [], head=NEXT)
    ob["provenance"] = []
    blocked = cs.format_review_gate_block_error(ob, action="approve",
                                                pr_number="838")
    disclosure = "\n".join(cs.format_pr_review_obligation_disclosure(ob))

    assert HEAD[:12] in disclosure, "開示が実施した差分を言っていない"
    assert HEAD[:12] not in blocked, (
        "関門の文面が同じ事実を 2 回目として繰り返している:\n" + blocked)
    assert "省けません" in blocked
    assert "省けません" not in disclosure, (
        "開示が理由も繰り返している:\n" + disclosure)


def test_the_shared_obligations_fake_is_derived_from_the_real_function():
    import _pr_obligations_stub as stub

    fake = stub.obligations()
    assert fake["owed"] == []
    assert fake["satisfied"] == rs.required_pr_open_review_types()

    import review_spine
    _real = review_spine.derive_pr_review_obligations
    _seen = {}

    def _spy(**kwargs):
        _seen.update(kwargs)
        out = _real(**kwargs)
        out["_DERIVED_FROM_THE_REAL_FUNCTION"] = True
        return out

    review_spine.derive_pr_review_obligations = _spy
    try:
        spied = stub.obligations(head_sha=HEAD)
    finally:
        review_spine.derive_pr_review_obligations = _real

    assert spied.get("_DERIVED_FROM_THE_REAL_FUNCTION") is True, (
        "factory が本物の純粋関数を通っていない (形を手書きしている) — "
        "本物のキーが変わっても古い形を返し続け、fake 経由の試験群が偽の緑になる")
    assert _seen.get("head_sha") == HEAD, (
        "factory が head_sha を本物に渡していない: " + str(_seen))


def test_the_nudge_face_is_named_as_such():
    assert hasattr(cs, "_pr_open_review_nudge_pending_types")
    assert not hasattr(cs, "_pending_review_types_for_pr"), (
        "どちらの面か言わない旧名が残っている")
    import cmd_pr
    import inspect
    gate = inspect.getsource(cmd_pr._review_gate_check)
    assert "nudge" not in gate, "関門が促しの面を読んでいる (e-6859 の退行)"


def test_review_done_asks_the_real_head_not_the_recorded_sha(tmp_path, monkeypatch):
    import io
    from contextlib import redirect_stdout, redirect_stderr

    old_sha, cur_head = HEAD, NEXT
    tdir = _marker_env(tmp_path, monkeypatch)
    monkeypatch.setattr(commands, "_get_triggers_dir", lambda: str(tdir))
    monkeypatch.setattr(cs, "_review_done_dir",
                        lambda: (str(tmp_path / "ledger"), True))
    monkeypatch.setattr(commands, "_record_review_adjudication_decision",
                        lambda *a, **k: None)
    monkeypatch.setattr(commands, "_ci_flip_review_gate_success",
                        lambda *a, **k: None)
    monkeypatch.setattr(cs, "resolve_full_commit_sha",
                        lambda v: (v, ""))
    import _gh_head_stub
    _gh_head_stub.install(monkeypatch, {"838": cur_head})
    for t in rs.required_pr_open_review_types():
        (tdir / cs.review_due_filename(t, "838", "o/r")).write_text(
            json.dumps({"review": t, "pr_repo": "o/r"}), encoding="utf-8")

    out, err = io.StringIO(), io.StringIO()
    for t in rs.required_pr_open_review_types():
        monkeypatch.setenv("BEACON_REVIEW_TYPE", t)
        monkeypatch.setenv("BEACON_PR_NUMBER", "838")
        monkeypatch.setenv("BEACON_PR_REPO", "o/r")
        monkeypatch.setenv("BEACON_REVIEWED_SHA", old_sha)
        monkeypatch.setenv("BEACON_REVIEW_NO_FINDINGS", "1")
        try:
            with redirect_stdout(out), redirect_stderr(err):
                commands.cmd_review_done()
        except SystemExit:
            pass
    combined = out.getvalue() + err.getvalue()

    assert "gate を通過できます" not in combined, (
        "いまの head を見ていないのに通過を名乗った:\n" + combined)
    assert "関門はまだ開いていません" in combined, combined
    assert old_sha[:12] in combined and cur_head[:12] in combined, combined


def _ob(**kw):
    import _pr_obligations_stub
    return _pr_obligations_stub.obligations(**kw)


@pytest.mark.parametrize("state,resolved,owed,passed,why", [
    ("MERGED", True, ["ax"], True, "merge 済みに課す義務は無い"),
    ("CLOSED", True, ["ax"], True, "close 済みに課す義務は無い"),
    ("OPEN", False, [], False, "head 不明は止める側に倒す"),
    ("OPEN", True, ["ax"], False, "未実施が在れば止める"),
    ("OPEN", True, [], True, "全種別が今の head に対して実施済みなら通す"),
])
def test_the_pass_verdict_lives_in_one_place(state, resolved, owed, passed, why):
    ob = {"pr_state": state, "resolved": resolved, "owed": list(owed)}
    assert cs._review_gate_passed(ob) is passed, why


def test_review_status_exits_the_same_way_in_both_output_modes(monkeypatch, capsys):
    ob = _ob(owed=rs.required_pr_open_review_types(), satisfied=[])
    monkeypatch.setattr(commands, "pr_review_obligations",
                        lambda *a, **k: ob)
    monkeypatch.setattr(commands, "_resolve_review_pr_repo", lambda *a, **k: "o/r")
    monkeypatch.setenv("BEACON_PR_NUMBER", "838")
    monkeypatch.setenv("BEACON_PR_REPO", "o/r")

    codes = {}
    for mode in ("text", "json"):
        monkeypatch.setenv("BEACON_JSON", "1" if mode == "json" else "")
        try:
            commands.cmd_review_status()
            codes[mode] = 0
        except SystemExit as e:
            codes[mode] = e.code if isinstance(e.code, int) else 0
        capsys.readouterr()
    assert codes["text"] == codes["json"] == 2, (
        "出力形式だけで終了コードが違う: " + str(codes))


def test_review_status_and_the_gate_agree_about_a_merged_pr(monkeypatch, capsys):
    import cmd_pr
    ob = _ob(owed=rs.required_pr_open_review_types(), satisfied=[],
             pr_state="MERGED")
    monkeypatch.setattr(commands, "pr_review_obligations", lambda *a, **k: ob)
    monkeypatch.setattr(cmd_pr, "pr_review_obligations", lambda *a, **k: ob)
    monkeypatch.setattr(commands, "_resolve_review_pr_repo", lambda *a, **k: "o/r")
    monkeypatch.setenv("BEACON_PR_NUMBER", "2")
    monkeypatch.setenv("BEACON_PR_REPO", "o/r")
    monkeypatch.setenv("BEACON_JSON", "")

    cmd_pr._review_gate_check("2", action="merge", pr_repo="o/r")
    try:
        commands.cmd_review_status()
        code = 0
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 0
    out = capsys.readouterr().out
    assert code == 0, "関門は通すのに status は止めた"
    assert "MERGED" in out and "問いません" in out, out
    assert "/beacon-review-run" not in out, (
        "マージ済み PR にレビューの実行を促している:\n" + out)


def test_the_gate_reads_passed_instead_of_recomputing():
    import cmd_pr
    import inspect
    src = inspect.getsource(cmd_pr._review_gate_check)
    assert 'ob.get("passed")' in src, "passed を読んでいない"
    assert 'pr_state") in ("MERGED"' not in src, (
        "関門が MERGED/CLOSED の判定を自前で持っている (判定の所有が 2 箇所)")


def test_the_report_decision_is_a_pure_function():
    ob = _ob(owed=["ax"], satisfied=[])
    r = cs.decide_review_done_report(
        ob, remaining=[], owed_before=["ax"], reviewed_sha=HEAD,
        already_recorded=False, where="o/r#838")
    assert r["exit_code"] is None
    assert r["stamp_marker"] is True
    joined = "\n".join(t for _s, t in r["lines"])
    assert "関門はまだ開いていません" in joined, joined

    r2 = cs.decide_review_done_report(
        ob, remaining=[], owed_before=[], reviewed_sha=HEAD,
        already_recorded=False, where="o/r#838")
    assert r2["exit_code"] == 3
    r3 = cs.decide_review_done_report(
        ob, remaining=[], owed_before=[], reviewed_sha=HEAD,
        already_recorded=True, where="o/r#838")
    assert r3["exit_code"] is None


def test_the_test_helper_lives_in_one_place():
    import _pr_obligations_stub
    assert hasattr(_pr_obligations_stub, "install_satisfied_at")
    import inspect
    for mod_name in ("test_review_gate_ci", "test_review_gate_stamp_visibility_e6873"):
        mod = __import__(mod_name)
        src = inspect.getsource(mod._all_types_done_at)
        assert "install_satisfied_at" in src, (
            f"{mod_name} が分岐を手書きしている")
        assert "def fake(" not in src, (
            f"{mod_name} に fake の分岐が残っている")


def test_a_shortened_sha_is_expanded_at_the_entrance(monkeypatch):
    import subprocess as _sp
    full = "a" * 40

    class _R:
        returncode = 0
        stdout = full + "\n"
        stderr = ""

    monkeypatch.setattr(cs.subprocess, "run", lambda *a, **k: _R())
    got, err = cs.resolve_full_commit_sha("aaaaaaa")
    assert (got, err) == (full, ""), (got, err)


def test_an_unresolvable_sha_is_refused_not_recorded(monkeypatch):
    class _R:
        returncode = 128
        stdout = ""
        stderr = "fatal: Needed a single revision\n"

    monkeypatch.setattr(cs.subprocess, "run", lambda *a, **k: _R())
    got, err = cs.resolve_full_commit_sha("deadbee")
    assert got == "" and "解決できません" in err, (got, err)


def test_no_reader_can_say_blocked_while_passed_is_true():
    ob = {"pr_state": "MERGED", "passed": True, "owed": ["maintainability"],
          "resolved": True, "head_sha": "a" * 40, "stale": [], "skipped": [],
          "satisfied": [], "legacy_no_sha": [], "unpinned": [], "provenance": [],
          "required": ["ax", "maintainability"]}
    assert cs.review_blocking_types(ob) == [], "passed なのに止めている種別が在る"

    r = cs.decide_review_done_report(
        ob, remaining=[], owed_before=["maintainability"],
        reviewed_sha="a" * 40, already_recorded=False, where="o/r#838")
    joined = "\n".join(t for _s, t in r["lines"])
    assert "関門はまだ開いていません" not in joined, (
        "passed:True に対してブロックを名乗った:\n" + joined)
    assert "通過できます" in joined, joined

    blocked = cs.format_review_gate_block_error(ob, action="merge",
                                                pr_number="838")
    assert "maintainability" not in blocked.split("\n")[0], (
        "関門の文面が passed:True の辞書から未実施を列挙した:\n" + blocked)


def test_blocking_follows_the_value_the_gate_reads():
    base = {"pr_state": "OPEN", "resolved": True, "owed": ["ax"]}
    assert cs.review_blocking_types({**base, "passed": False}) == ["ax"]
    assert cs.review_blocking_types({**base, "passed": True}) == []
    assert cs.review_blocking_types(base) == ["ax"]


def test_the_json_payload_carries_the_blocking_set(monkeypatch, capsys):
    ob = _ob(owed=["ax"], satisfied=[], pr_state="MERGED")
    monkeypatch.setattr(commands, "pr_review_obligations", lambda *a, **k: ob)
    monkeypatch.setattr(commands, "_resolve_review_pr_repo", lambda *a, **k: "o/r")
    monkeypatch.setenv("BEACON_PR_NUMBER", "838")
    monkeypatch.setenv("BEACON_PR_REPO", "o/r")
    monkeypatch.setenv("BEACON_JSON", "1")
    try:
        commands.cmd_review_status()
    except SystemExit:
        pass
    payload = json.loads(capsys.readouterr().out)
    assert payload["passed"] is True
    assert payload["blocking"] == [], (
        "passed:true なのに blocking が非空: " + str(payload["blocking"]))


def test_the_bundle_names_which_diff_the_judge_saw():
    b = rs.assemble_review_context(
        "ax", origin_id="o", origin_content="c", diff_text="d", mode="diff",
        target_ref="o/r#838", head_sha=HEAD)
    assert b["head_sha"] == HEAD
    b2 = rs.assemble_review_context(
        "ax", origin_id="o", origin_content="c", diff_text="d", mode="diff",
        target_ref="o/r#838")
    assert b2["head_sha"] == ""


def test_the_head_is_resolved_where_the_diff_is_collected(monkeypatch):
    monkeypatch.setattr(commands, "_resolve_review_pr_repo", lambda *a, **k: "o/r")
    monkeypatch.setattr(commands, "resolve_pr_head",
                        lambda pr, repo="": (HEAD, "OPEN", ""))
    gaps = []
    argv, ref, repo, head = commands._pr_diff_collection("838", "o/r", gaps)
    assert head == HEAD and gaps == []

    monkeypatch.setattr(commands, "resolve_pr_head",
                        lambda pr, repo="": ("", "", "gh が落ちている"))
    gaps2 = []
    *_rest, head2 = commands._pr_diff_collection("838", "o/r", gaps2)
    assert head2 == ""
    assert gaps2 and "どの sha の差分か" in gaps2[0], gaps2


def test_reviewed_sha_is_refused_with_target_not_silently_dropped(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_REVIEW_TYPE", "philosophy")
    monkeypatch.setenv("BEACON_TARGET_ID", "ms-9")
    monkeypatch.setenv("BEACON_PR_NUMBER", "")
    monkeypatch.setenv("BEACON_PR_REPO", "")
    monkeypatch.setenv("BEACON_REVIEW_NO_FINDINGS", "1")
    monkeypatch.setenv("BEACON_REVIEWED_SHA", "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef")
    with pytest.raises(SystemExit) as e:
        commands.cmd_review_done()
    assert e.value.code == 1
    err = capsys.readouterr().err
    assert "--reviewed-sha は --pr と一緒に" in err, err


def test_the_reader_drops_skips_that_must_not_count_as_waivers(tmp_path, monkeypatch):
    log = tmp_path / "review-skips.jsonl"
    monkeypatch.setattr(cs, "_review_skips_log_path", lambda: str(log))
    base = {"kind": "review-skip", "ref_kind": "pr", "ref": "5", "repo": "o/r",
            "skipped_at_sha": HEAD, "reason": "r", "actor": "a", "at": "t"}
    rows = [
        dict(base, review_type="ax", waived_obligation=False,
             gate={"signal": "human-session"}),
        dict(base, review_type="maintainability", waived_obligation=True,
             gate={"signal": "ai-session-unguarded"}),
        dict(base, review_type="philosophy"),
        dict(base, review_type="attainment", waived_obligation=True,
             gate={"signal": "human-session"}),
    ]
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    got = sorted(x["review_type"] for x in cs.read_pr_review_skips("5", "o/r"))
    assert got == ["attainment"], got


def test_the_block_error_explains_why_a_waived_type_is_owed_again():
    ob = _derive(skipped=[{"review_type": "ax", "skipped_at_sha": HEAD}], head=NEXT)
    assert "免除" in cs.format_review_stale_reason(ob), ob
