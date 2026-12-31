import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import deliverable_changelog as dc
import deliverable_map as dm


def _seed(profession="dev"):
    data = {"name": "P", "profession": profession, "milestones": []}
    dc.append_deliverable(data, {
        "source": {"target_id": "ms-1", "kind": "milestone"},
        "category": "feature-map", "title": "DM idle-wake",
        "summary": "他セッションの DM で起きる", "ref": "application-map"})
    dc.append_deliverable(data, {
        "source": {"target_id": "ms-2", "kind": "milestone"},
        "category": "feature-map", "title": "claim",
        "summary": "作業の二重取りを防ぐ"})
    return data


def test_summarize_groups_active_by_category():
    s = dm.summarize_map(_seed())
    assert s["profession"] == "dev"
    assert s["total"] == 2
    assert len(s["categories"]) == 1
    cat = s["categories"][0]
    assert cat["category"] == "feature-map"
    assert cat["count"] == 2
    assert [e["title"] for e in cat["entries"]] == ["DM idle-wake", "claim"]


def test_summarize_excludes_retired_and_superseded():
    data = _seed()
    first_id = data[dc.CHANGELOG_KEY][0]["id"]
    dc.retire_deliverable(data, first_id)
    s = dm.summarize_map(data)
    assert s["total"] == 1
    assert [e["title"] for e in s["categories"][0]["entries"]] == ["claim"]


def test_summarize_preserves_category_first_seen_order():
    data = {"name": "P", "profession": "dev"}
    dc.append_deliverable(data, {"source": {"target_id": "ms-1", "kind": "milestone"},
                                 "category": "beta", "title": "b", "summary": "b"})
    dc.append_deliverable(data, {"source": {"target_id": "ms-2", "kind": "milestone"},
                                 "category": "alpha", "title": "a", "summary": "a"})
    dc.append_deliverable(data, {"source": {"target_id": "ms-3", "kind": "milestone"},
                                 "category": "beta", "title": "b2", "summary": "b2"})
    cats = [c["category"] for c in dm.summarize_map(data)["categories"]]
    assert cats == ["beta", "alpha"]


def test_dev_render_is_application_map_flavoured():
    out = dm.render_map(_seed())
    assert "アプリケーション全貌マップ" in out
    assert "機能" in out
    assert "- 他セッションの DM で起きる `→ application-map`" in out
    assert "- 作業の二重取りを防ぐ" in out


def test_dev_render_empty_log_is_clean():
    out = dm.render_map({"name": "P", "profession": "dev"})
    assert "まだ記録された成果がありません" in out


def test_render_defaults_to_project_profession():
    data = _seed(profession="sales")
    out = dm.render_map(data)
    assert "汎用 render" in out
    assert "sales" in out


def test_render_profession_override_previews_other():
    data = _seed(profession="dev")
    out = dm.render_map(data, profession="backoffice")
    assert "backoffice" in out
    assert "汎用 render" in out


def _seed_surface():
    data = {"name": "P", "profession": "dev"}
    dc.append_deliverable(data, {
        "source": {"target_id": "root", "kind": "root"},
        "category": "状態を一望する", "title": "status",
        "summary": "いま何が進行中かを1画面で把握できる",
        "tags": ["area:見失わない — 現在地と進捗の可視化",
                 "cli:beacon status", "api:GET /api/projects"]})
    dc.append_deliverable(data, {
        "source": {"target_id": "root", "kind": "root"},
        "category": "マイルストーンを管理する", "title": "milestone",
        "summary": "目的地を立て状態を回せる",
        "tags": ["area:見失わない — 現在地と進捗の可視化",
                 "cli:beacon milestone *"]})
    return data


def test_dev_render_emits_wedges_from_tags():
    out = dm.render_map(_seed_surface())
    assert "`cli:beacon status`" in out
    assert "`api:GET /api/projects`" in out
    assert "`cli:beacon milestone *`" in out
    assert "- いま何が進行中かを1画面で把握できる  `cli:beacon status`" in out


def test_dev_render_reconciles_via_check_map_drift():
    import importlib
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
    drift = importlib.import_module("check-map-drift")
    out = dm.render_map(_seed_surface())
    parsed = drift.parse_wedges(out)
    assert ("cli", "beacon status") in parsed
    assert ("api", "GET /api/projects") in parsed
    assert ("cli", "beacon milestone *") in parsed


def test_dev_render_emits_area_and_category_headers():
    out = dm.render_map(_seed_surface())
    assert "## 見失わない — 現在地と進捗の可視化" in out
    assert "### 状態を一望する" in out
    assert "### マイルストーンを管理する" in out
    assert out.count("## 見失わない — 現在地と進捗の可視化") == 1


def test_dev_render_backward_compatible_without_wedges():
    out = dm.render_map(_seed())
    assert "## 機能 — 何ができるか" in out
    assert "- 他セッションの DM で起きる `→ application-map`" in out


def test_auto_completion_entries_excluded_from_surface_index():
    data = _seed_surface()
    dc.append_deliverable(data, {
        "source": {"target_id": "ms-42", "kind": "milestone"},
        "category": "feature-map", "title": "ms-42 done",
        "summary": "ms-42 の完了理由テキスト",
        "tags": [dc.AUTO_COMPLETION_TAG]})
    out = dm.render_map(data)
    assert "### 状態を一望する" in out
    assert "`cli:beacon status`" in out
    assert "未 index 化の完遂" in out
    assert "ms-42 の完了理由テキスト (ms-42)" in out
    idx = out.index("未 index 化の完遂")
    assert out.index("ms-42 の完了理由テキスト") > idx


def test_area_resets_when_later_category_has_no_area():
    data = {"name": "P", "profession": "dev"}
    dc.append_deliverable(data, {"source": {"target_id": "root", "kind": "root"},
                                 "category": "小節X", "title": "x", "summary": "sx",
                                 "tags": ["area:大節A"]})
    dc.append_deliverable(data, {"source": {"target_id": "root", "kind": "root"},
                                 "category": "無所属", "title": "y", "summary": "sy"})
    out = dm.render_map(data)
    lines = out.splitlines()
    assert "## 無所属" in lines
    assert "### 無所属" not in lines
    assert "## 大節A" in lines
    assert "### 小節X" in lines


def test_completion_only_log_renders_just_the_trailing_section():
    data = {"name": "P", "profession": "dev"}
    dc.append_deliverable(data, {
        "source": {"target_id": "ms-1", "kind": "milestone"},
        "category": "feature-map", "title": "t", "summary": "ms-1 完遂",
        "tags": [dc.AUTO_COMPLETION_TAG]})
    out = dm.render_map(data)
    assert "未 index 化の完遂" in out
    assert "ms-1 完遂" in out
    assert "### " not in out
