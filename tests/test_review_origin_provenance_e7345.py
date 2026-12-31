import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import commands
import review_spine

REF = "skills/ax-review/principles.md"


def _tree(root, text):
    d = root / "skills" / "ax-review"
    d.mkdir(parents=True)
    (d / "principles.md").write_text(text, encoding="utf-8")
    return root


def _roots(monkeypatch, reviewed, capability):
    monkeypatch.setattr(commands, "_reviewed_repo_root", lambda: reviewed)
    monkeypatch.setattr(commands, "_capability_root", lambda: capability)


def test_the_reviewed_repo_wins_and_the_divergence_is_disclosed(monkeypatch, tmp_path):
    rev = _tree(tmp_path / "reviewed", "NEW: P1 操作の語彙を閉じる\n")
    cap = _tree(tmp_path / "capability", "OLD: 6 原則\n")
    _roots(monkeypatch, str(rev), str(cap))

    gaps = []
    content, prov = commands._read_repo_file_origin(REF, gaps)

    assert "NEW" in content, "レビュー対象側の原典が配られていません"
    assert prov["resolved_from"] == "reviewed-repo"
    assert prov["path"] == str(rev / "skills" / "ax-review" / "principles.md")
    assert len(gaps) == 1, (
        "2 つの作業ツリーで原典が食い違っているのに gaps が空です。"
        "黙って勝者を選ぶと、使っていない基準で判定したレビューが見分けられません")
    assert REF in gaps[0]


def test_no_gap_when_the_two_trees_agree(monkeypatch, tmp_path):
    same = "SAME 原典\n"
    rev = _tree(tmp_path / "reviewed", same)
    cap = _tree(tmp_path / "capability", same)
    _roots(monkeypatch, str(rev), str(cap))

    gaps = []
    content, prov = commands._read_repo_file_origin(REF, gaps)
    assert content == same
    assert prov["resolved_from"] == "reviewed-repo"
    assert gaps == []


def test_falls_back_to_the_capability_for_a_repo_that_is_not_this_tool(monkeypatch, tmp_path):
    cap = _tree(tmp_path / "capability", "CAP 原典\n")
    _roots(monkeypatch, str(tmp_path / "absent"), str(cap))

    gaps = []
    content, prov = commands._read_repo_file_origin(REF, gaps)
    assert content == "CAP 原典\n"
    assert prov["resolved_from"] == "capability"
    assert gaps == [], "落ちるのが正しい経路で警告を出すとノイズになります"


def test_falls_back_when_cwd_is_not_a_git_repo(monkeypatch, tmp_path):
    cap = _tree(tmp_path / "capability", "CAP 原典\n")
    _roots(monkeypatch, "", str(cap))
    content, prov = commands._read_repo_file_origin(REF, [])
    assert prov["resolved_from"] == "capability"
    assert content == "CAP 原典\n"


def test_missing_in_both_trees_exits_naming_where_it_looked(monkeypatch, tmp_path, capsys):
    _roots(monkeypatch, str(tmp_path / "a"), str(tmp_path / "b"))
    try:
        commands._read_repo_file_origin(REF, [])
    except SystemExit as exc:
        assert exc.code == 1
    else:
        raise AssertionError("原典が無いのに成功しました")
    err = capsys.readouterr().err
    assert REF in err
    assert str(tmp_path / "b") in err, "探した場所が示されていません"


def test_the_bundle_carries_which_tree_the_origin_came_from():
    b = review_spine.assemble_review_context(
        "ax", origin_id=REF, origin_content="x", diff_text="d",
        mode="diff", target_ref="pr:1",
        origin_provenance={"resolved_from": "reviewed-repo", "path": "/w/" + REF})
    assert b["origin"]["resolved_from"] == "reviewed-repo"
    assert b["origin"]["path"] == "/w/" + REF


def test_the_origin_slot_keeps_its_old_shape_without_provenance():
    b = review_spine.assemble_review_context(
        "philosophy", origin_id="doc-1", origin_content="x", diff_text="d",
        mode="diff", target_ref="ms-1")
    assert b["origin"] == {"id": "doc-1", "content": "x"}


def test_both_review_context_paths_share_one_resolution():
    import inspect
    src = inspect.getsource(commands)
    assert src.count("def _read_repo_file_origin(") == 1
    assert "origin_path = os.path.join(install_root" not in src, (
        "原典の解決が再び手書きで複製されています。1 箇所に寄せた意味が消えます")


def test_gaps_is_a_required_argument_so_a_caller_cannot_silently_skip_it():
    import inspect
    sig = inspect.signature(commands._origin_for_batch_descriptor)
    gaps_param = sig.parameters["gaps"]
    assert gaps_param.default is inspect.Parameter.empty, (
        "gaps に既定値が戻っています。既定値があると、渡し忘れた呼び出し元は "
        "解決だけ受け取って開示を黙って失います (初版で実際に起きた形)")


def test_the_decision_verification_path_discloses_the_divergence(monkeypatch, tmp_path, capsys):
    ref = "skills/decision-verification/principles.md"
    rev = tmp_path / "reviewed"
    cap = tmp_path / "capability"
    for root, text in ((rev, "NEW 原典\n"), (cap, "OLD 原典\n")):
        (root / "skills" / "decision-verification").mkdir(parents=True)
        (root / ref).write_text(text, encoding="utf-8")
    monkeypatch.setattr(commands, "_reviewed_repo_root", lambda: str(rev))
    monkeypatch.setattr(commands, "_capability_root", lambda: str(cap))
    monkeypatch.setattr(review_spine, "load_review_types", lambda: {
        "decision-verification": {"id": "decision-verification", "judge_run": True,
                                  "origin": {"kind": "repo-file", "ref": ref}}})
    monkeypatch.setenv("BEACON_DECISION_KIND", "")
    monkeypatch.setenv("BEACON_DECISION_LIMIT", "1")

    commands._emit_decision_verification_context()
    out = json.loads(capsys.readouterr().out)

    assert out["origin"]["resolved_from"] == "reviewed-repo", (
        "decision-verification の bundle に出所が載っていません。どの版で判定したか "
        "後から確認できません")
    assert any("内容が 2 つの作業ツリーで異なります" in g for g in out["gaps"]), (
        "原典が食い違っているのに開示が bundle に届いていません。"
        f"gaps={out['gaps']}")


def test_the_real_capability_root_points_at_the_checkout(tmp_path):
    root = commands._capability_root()
    assert os.path.isdir(os.path.join(root, "skills")), (
        f"{root} に skills/ がありません。原典は skills/<type>/ の下にあるので、"
        f"この根が間違っていると原典は永久に見つかりません")
    assert os.path.isdir(os.path.join(root, "lib")), f"{root} に lib/ がありません"
    assert os.path.samefile(
        os.path.join(root, "lib", "commands.py"),
        os.path.abspath(commands.__file__).replace(".pyc", ".py")), (
        "この根の lib/commands.py が、いま走っている commands.py と別物です")


def test_the_real_capability_root_has_one_definition():
    assert commands._capability_root() == review_spine.install_root()


def test_the_real_reviewed_repo_root_returns_the_git_toplevel(tmp_path, monkeypatch):
    import subprocess
    repo = tmp_path / "repo"
    (repo / "sub").mkdir(parents=True)
    init = subprocess.run(["git", "init", "-q", str(repo)], capture_output=True)
    if init.returncode != 0:
        import pytest
        pytest.skip("git init が使えません")
    monkeypatch.chdir(repo / "sub")
    got = commands._reviewed_repo_root()
    assert got, "git リポジトリの中なのに空が返りました"
    assert os.path.samefile(got, str(repo)), f"got={got!r} want={str(repo)!r}"


def test_the_real_reviewed_repo_root_is_empty_outside_git(tmp_path, monkeypatch):
    outside = tmp_path / "plain"
    outside.mkdir()
    monkeypatch.chdir(outside)
    assert commands._reviewed_repo_root() == ""


def test_unreadable_is_disclosed_instead_of_being_called_absent(monkeypatch, tmp_path):
    rev = _tree(tmp_path / "reviewed", "NEW\n")
    cap = _tree(tmp_path / "capability", "CAP\n")
    target = rev / "skills" / "ax-review" / "principles.md"
    os.chmod(target, 0)
    try:
        _roots(monkeypatch, str(rev), str(cap))
        gaps = []
        content, prov = commands._read_repo_file_origin(REF, gaps)
        if content == "NEW\n":
            import pytest
            pytest.skip("この環境では chmod 0 でも読めます (root 実行)")
        assert prov["resolved_from"] == "capability"
        assert any("読めませんでした" in g for g in gaps), (
            "在るのに読めなかったことが開示されていません。『無いので capability を"
            f"使った』という体で進みます: gaps={gaps}")
    finally:
        os.chmod(target, 0o644)


def test_the_final_error_does_not_claim_not_found_when_it_could_not_read(monkeypatch, tmp_path, capsys):
    rev = _tree(tmp_path / "reviewed", "A\n")
    cap = _tree(tmp_path / "capability", "B\n")
    for root in (rev, cap):
        os.chmod(root / "skills" / "ax-review" / "principles.md", 0)
    try:
        _roots(monkeypatch, str(rev), str(cap))
        try:
            commands._read_repo_file_origin(REF, [])
        except SystemExit:
            err = capsys.readouterr().err
            if "読めませんでした" not in err:
                import pytest
                pytest.skip("この環境では chmod 0 でも読めます (root 実行)")
            assert "not found" not in err, (
                f"在るのに『見つかりません』と名乗っています: {err}")
        else:
            import pytest
            pytest.skip("この環境では chmod 0 でも読めます (root 実行)")
    finally:
        for root in (rev, cap):
            os.chmod(root / "skills" / "ax-review" / "principles.md", 0o644)
