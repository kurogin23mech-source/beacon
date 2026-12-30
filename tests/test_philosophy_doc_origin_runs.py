import io
import json
from contextlib import redirect_stdout

import pytest

import commands
import review_spine as rs

SPEC_DOC = "test-philosophy-origin-doc"


@pytest.fixture
def doc_origin(monkeypatch, tmp_path):
    class _Store:
        def get_document(self, doc_id):
            if doc_id != SPEC_DOC:
                return None
            return {"content": "# テスト用 SPEC\n\n## 設計方針\n\n1. 構造で閉じる。\n"}

    monkeypatch.setattr(commands, "get_store", lambda: _Store())
    monkeypatch.setattr(commands, "_collect_change_diff",
                        lambda *a, **k: "diff --git a/x b/x\n+y\n")
    monkeypatch.setattr(
        commands, "_pr_diff_collection",
        lambda pr, pr_repo, gaps: (["git", "diff"], "o/r#1", "o/r", "f" * 40))
    monkeypatch.setenv("BEACON_REVIEW_TYPE", "philosophy")
    monkeypatch.setenv("BEACON_ORIGIN_DOC", SPEC_DOC)
    for k in ("BEACON_PR", "BEACON_PR_REPO", "BEACON_DIFF_REF",
              "BEACON_TARGET_ID", "BEACON_MODE"):
        monkeypatch.delenv(k, raising=False)
    return monkeypatch


def _run():
    buf = io.StringIO()
    with redirect_stdout(buf):
        commands.cmd_review_context()
    raw = buf.getvalue().strip()
    assert raw, "bundle が出ていない"
    return json.loads(raw.splitlines()[-1])


def test_philosophy_is_a_doc_origin_type():
    desc = rs.load_review_types().get("philosophy") or {}
    assert (desc.get("origin") or {}).get("kind") == "doc", desc.get("origin")


def test_doc_origin_bundle_builds_from_diff_ref(doc_origin):
    doc_origin.setenv("BEACON_DIFF_REF", "a...b")
    d = _run()
    assert (d.get("origin") or {}).get("id") == SPEC_DOC
    assert d.get("mode") == "diff"


def test_doc_origin_bundle_builds_from_pr(doc_origin):
    doc_origin.setenv("BEACON_PR", "1")
    doc_origin.setenv("BEACON_PR_REPO", "o/r")
    d = _run()
    assert (d.get("origin") or {}).get("id") == SPEC_DOC


def test_doc_origin_provenance_is_none_not_missing(doc_origin):
    doc_origin.setenv("BEACON_DIFF_REF", "a...b")
    d = _run()
    origin = d.get("origin") or {}
    assert origin.get("resolved_from") in (None, "", "doc"), origin
    assert "path" not in origin or not origin.get("path"), origin


def test_a_doc_origin_type_still_refuses_a_missing_origin_doc(doc_origin):
    doc_origin.delenv("BEACON_ORIGIN_DOC", raising=False)
    doc_origin.setenv("BEACON_DIFF_REF", "a...b")
    with pytest.raises(SystemExit) as ei:
        with redirect_stdout(io.StringIO()):
            commands.cmd_review_context()
    assert ei.value.code == 1


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
