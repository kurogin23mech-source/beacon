from __future__ import annotations

import ast
import inspect

import pytest

import commands
import review_spine


def test_single_type_path_takes_the_triple_from_one_call():
    tree = ast.parse(inspect.getsource(commands.cmd_review_context))
    names = {"origin_id", "origin_content", "origin_provenance"}
    triple_calls = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        for tgt in node.targets:
            if isinstance(tgt, ast.Tuple):
                bound = {e.id for e in tgt.elts if isinstance(e, ast.Name)}
                if bound == names:
                    assert isinstance(node.value, ast.Call), (
                        "原典 3 値は関数呼び出しの戻り値で受け取る")
                    triple_calls += 1
            elif isinstance(tgt, ast.Name) and tgt.id in names:
                pytest.fail(
                    f"{tgt.id} を枝の中で個別に代入している。原典の解決は 3 つ組を "
                    f"return する 1 関数に寄せる (= 枝が 1 つ忘れても気づけないため)")
    assert triple_calls == 1, "原典 3 値を受け取る箇所は 1 つ"


def test_resolver_returns_three_values_on_every_path():
    tree = ast.parse(inspect.getsource(commands._origin_for_review_type))
    returns = [n for n in ast.walk(tree) if isinstance(n, ast.Return)]
    assert returns, "原典の解決は値を return する"
    for r in returns:
        assert isinstance(r.value, ast.Tuple) and len(r.value.elts) == 3, (
            "return は (origin_id, origin_content, provenance) の 3 つ組")


class _FakeStore:
    def __init__(self, doc):
        self._doc = doc

    def get_document(self, doc_id):
        return self._doc


def test_doc_origin_resolves_with_no_provenance(monkeypatch):
    monkeypatch.setattr(commands, "get_store",
                        lambda: _FakeStore({"content": "# SPEC\n方針1 ..."}))
    gaps = []
    origin_id, content, provenance = commands._origin_for_review_type(
        "philosophy", {"id": "philosophy", "origin": {"kind": "doc"}},
        "wbx8BegbDZgJ1NfaLcOA", gaps)
    assert origin_id == "wbx8BegbDZgJ1NfaLcOA"
    assert "方針1" in content
    assert provenance is None
    assert gaps == []


def test_doc_origin_empty_body_is_a_gap_not_a_crash(monkeypatch):
    monkeypatch.setattr(commands, "get_store",
                        lambda: _FakeStore({"content": "   "}))
    gaps = []
    _, content, provenance = commands._origin_for_review_type(
        "philosophy", {"origin": {"kind": "doc"}}, "d-1", gaps)
    assert content.strip() == ""
    assert provenance is None
    assert len(gaps) == 1 and "原典" in gaps[0]


def test_doc_origin_missing_doc_exits(monkeypatch):
    monkeypatch.setattr(commands, "get_store", lambda: _FakeStore(None))
    with pytest.raises(SystemExit):
        commands._origin_for_review_type(
            "philosophy", {"origin": {"kind": "doc"}}, "nope", [])


def test_doc_origin_without_origin_doc_exits():
    with pytest.raises(SystemExit):
        commands._origin_for_review_type(
            "philosophy", {"origin": {"kind": "doc"}}, "", [])


def test_unknown_origin_kind_exits():
    with pytest.raises(SystemExit):
        commands._origin_for_review_type("weird", {"origin": {"kind": "???"}}, "", [])


def test_doc_origin_triple_assembles(monkeypatch):
    monkeypatch.setattr(commands, "get_store",
                        lambda: _FakeStore({"content": "# ms-10 SPEC"}))
    gaps = []
    origin_id, content, provenance = commands._origin_for_review_type(
        "philosophy", {"origin": {"kind": "doc"}}, "d-spec", gaps)
    bundle = review_spine.assemble_review_context(
        "philosophy",
        origin_id=origin_id,
        origin_content=content,
        diff_text="@@ -1 +1 @@\n-a\n+b",
        mode="diff",
        target_ref="PR #6",
        gaps=gaps,
        origin_provenance=provenance,
    )
    assert bundle["review_type"] == "philosophy"
    assert bundle["origin"]["id"] == "d-spec"
    assert set(bundle["origin"].keys()) == {"id", "content"}
