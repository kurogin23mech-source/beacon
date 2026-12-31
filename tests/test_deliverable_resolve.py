from __future__ import annotations

import sys
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import deliverable_resolve as dr
import target_descriptor as td


def _doc_spec():
    return {"target_class": "milestone", "kind": "feature-map", "label": "機能",
            "projector": td.PROJECTOR_DOC, "ref": "application-map"}


def test_doc_resolves_ref_to_document_body():
    fake_doc = {"title": "アプリケーション全貌マップ",
                "content": "# map\n- feature A\n- feature B",
                "updated_at": "2026-08-26T00:00:00"}
    store = mock.Mock()
    store.get_document.return_value = fake_doc
    with mock.patch.object(dr, "get_store", return_value=store):
        out = dr.resolve_deliverable_content({}, _doc_spec())
    store.get_document.assert_called_once_with("application-map")
    r = out["resolved"]
    assert r["found"] is True
    assert r["strategy"] == td.PROJECTOR_DOC
    assert r["title"] == "アプリケーション全貌マップ"
    assert "feature A" in r["content"]
    assert out["projector"] == td.PROJECTOR_DOC and out["ref"] == "application-map"


def test_doc_missing_ref_target_surfaces_loudly():
    store = mock.Mock()
    store.get_document.return_value = {}
    with mock.patch.object(dr, "get_store", return_value=store):
        out = dr.resolve_deliverable_content({}, _doc_spec())
    r = out["resolved"]
    assert r["found"] is False
    assert "not found" in r["error"]


def test_doc_empty_ref_does_not_hit_store():
    spec = _doc_spec()
    spec["ref"] = ""
    store = mock.Mock()
    with mock.patch.object(dr, "get_store", return_value=store):
        out = dr.resolve_deliverable_content({}, spec)
    store.get_document.assert_not_called()
    assert out["resolved"]["found"] is False
    assert "empty ref" in out["resolved"]["error"]


def _rollup_spec():
    return {"target_class": "opportunity", "kind": "pipeline", "label": "成約",
            "projector": td.PROJECTOR_ROLLUP, "ref": ""}


def test_rollup_counts_only_delivered_targets():
    rows = [
        {"kind": "opportunity", "label": "A社", "status": "won"},
        {"kind": "opportunity", "label": "B社", "status": "in_progress"},
        {"kind": "opportunity", "label": "C社", "status": "成約"},
        {"kind": "milestone", "label": "別クラス", "status": "done"},
    ]
    with mock.patch.object(dr._occ, "project_targets", return_value=rows):
        out = dr.resolve_deliverable_content({}, _rollup_spec())
    r = out["resolved"]
    assert r["found"] is True
    assert r["strategy"] == td.PROJECTOR_ROLLUP
    assert r["count_total"] == 3
    assert r["count_delivered"] == 2
    assert r["labels"] == ["A社", "C社"]


def test_rollup_label_cap_truncates_but_count_is_exact():
    rows = [{"kind": "opportunity", "label": f"deal{i}", "status": "won"}
            for i in range(dr._ROLLUP_LABEL_CAP + 5)]
    with mock.patch.object(dr._occ, "project_targets", return_value=rows):
        out = dr.resolve_deliverable_content({}, _rollup_spec())
    r = out["resolved"]
    assert r["count_delivered"] == dr._ROLLUP_LABEL_CAP + 5
    assert len(r["labels"]) == dr._ROLLUP_LABEL_CAP
    assert r["labels_truncated"] is True


def _changelog_spec():
    return {"target_class": "milestone", "kind": "feature-map", "label": "機能",
            "projector": td.PROJECTOR_CHANGELOG, "ref": ""}


def test_changelog_resolves_to_derived_map():
    import deliverable_changelog as dc
    data = {"name": "P", "profession": "dev"}
    dc.append_deliverable(data, {
        "source": {"target_id": "ms-1", "kind": "milestone"},
        "category": "feature-map", "title": "claim", "summary": "二重取り防止"})
    out = dr.resolve_deliverable_content(data, _changelog_spec())
    r = out["resolved"]
    assert r["found"] is True
    assert r["strategy"] == td.PROJECTOR_CHANGELOG
    assert r["count_active"] == 1
    assert r["categories"] == [{"category": "feature-map", "count": 1}]
    assert "アプリケーション全貌マップ" in r["rendered"]
    assert "二重取り防止" in r["rendered"]


def test_changelog_empty_log_resolves_found_not_a_miss():
    out = dr.resolve_deliverable_content({"profession": "dev"}, _changelog_spec())
    r = out["resolved"]
    assert r["found"] is True
    assert r["count_active"] == 0
    assert r["entries"] == []


def test_changelog_entries_carry_producing_target_attribution():
    import deliverable_changelog as dc
    data = {"name": "P", "profession": "dev"}
    dc.append_deliverable(data, {
        "source": {"target_id": "ms-1", "kind": "milestone"},
        "category": "feature-map", "title": "A", "summary": "aaa"})
    dc.append_deliverable(data, {
        "source": {"target_id": "ms-2", "kind": "milestone"},
        "category": "feature-map", "title": "B", "summary": "bbb", "ref": "e-9"})
    r = dr.resolve_deliverable_content(data, _changelog_spec())["resolved"]
    entries = r["entries"]
    assert len(entries) == 2
    by_target = {e["source_target"]: e for e in entries}
    assert set(by_target) == {"ms-1", "ms-2"}
    a = by_target["ms-1"]
    assert a["source_kind"] == "milestone"
    assert a["category"] == "feature-map"
    assert a["title"] == "A" and a["summary"] == "aaa"
    assert a["status"] == "active"
    assert by_target["ms-2"]["ref"] == "e-9"
    ms1_only = [e for e in entries if e["source_target"] == "ms-1"]
    assert len(ms1_only) == 1 and ms1_only[0]["title"] == "A"


def test_changelog_entries_are_additive_root_aggregate_byte_unchanged():
    import deliverable_changelog as dc
    import deliverable_map as dmap
    data = {"name": "P", "profession": "dev"}
    dc.append_deliverable(data, {
        "source": {"target_id": "ms-1", "kind": "milestone"},
        "category": "feature-map", "title": "A", "summary": "aaa"})
    dc.append_deliverable(data, {
        "source": {"target_id": "ms-2", "kind": "milestone"},
        "category": "flow", "title": "B", "summary": "bbb"})
    r = dr.resolve_deliverable_content(data, _changelog_spec())["resolved"]
    summary = dmap.summarize_map(data)
    expected_aggregate = {
        "strategy": td.PROJECTOR_CHANGELOG,
        "found": True,
        "count_active": summary["total"],
        "categories": [{"category": g["category"], "count": g["count"]}
                       for g in summary["categories"]],
        "rendered": dmap.render_map(data),
    }
    aggregate_only = {k: v for k, v in r.items() if k != "entries"}
    assert aggregate_only == expected_aggregate


def test_unknown_projector_is_defensive_not_a_crash():
    spec = {"target_class": "x", "kind": "y", "projector": "bogus", "ref": ""}
    out = dr.resolve_deliverable_content({}, spec)
    assert out["resolved"]["found"] is False
    assert "bogus" in out["resolved"]["error"]


def test_every_allowlisted_projector_has_a_resolver():
    import store as _store
    for projector in td.DELIVERABLE_PROJECTORS:
        spec = {"target_class": "milestone", "kind": "feature-map",
                "projector": projector, "ref": "application-map"}
        fake_store = mock.Mock()
        fake_store.get_document.return_value = {"title": "m", "content": "", "updated_at": ""}
        with mock.patch.object(dr, "get_store", return_value=fake_store):
            out = dr.resolve_deliverable_content({"profession": "dev"}, spec)
        err = out["resolved"].get("error", "") or ""
        assert "no resolver" not in err, \
            f"projector {projector!r} is allowlisted but has no resolver branch"


def test_resolve_project_deliverables_is_io_counterpart_of_pure_union():
    pure = [_doc_spec()]
    fake_doc = {"title": "map", "content": "body", "updated_at": ""}
    store = mock.Mock()
    store.get_document.return_value = fake_doc
    with mock.patch.object(dr._occ, "project_deliverables", return_value=pure), \
         mock.patch.object(dr, "get_store", return_value=store):
        out = dr.resolve_project_deliverables({"any": "data"})
    assert len(out) == 1
    assert out[0]["resolved"]["found"] is True
    assert out[0]["resolved"]["content"] == "body"


def test_resolve_project_deliverables_none_tolerant():
    assert dr.resolve_project_deliverables(None) == []
