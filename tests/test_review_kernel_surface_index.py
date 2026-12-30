import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import review_spine


def test_build_surface_index_reference_shape():
    ref = review_spine.build_surface_index_reference(
        "# map\n- beacon milestone ...", updated_at="2026-07-21T00:00:00")
    assert ref["id"] == "application-map"
    assert ref["kind"] == "surface-index"
    assert "map" in ref["content"]
    assert ref["stale"] is False


def test_build_surface_index_reference_none_when_empty():
    assert review_spine.build_surface_index_reference("") is None
    assert review_spine.build_surface_index_reference("   ") is None


def test_stale_flag_carried():
    ref = review_spine.build_surface_index_reference("x", stale=True)
    assert ref["stale"] is True


def test_assemble_review_context_accepts_surface_reference():
    ref = review_spine.build_surface_index_reference("# surface map")
    bundle = review_spine.assemble_review_context(
        review_spine.REVIEW_AX,
        origin_id="skills/ax-review/principles.md",
        origin_content="principles...",
        diff_text="@@ -1 +1 @@",
        mode="diff",
        target_ref="PR #1",
        known_judge_types={review_spine.REVIEW_AX},
        external_references=[ref],
    )
    ids = [r["id"] for r in bundle["external_references"]]
    assert "application-map" in ids
    assert bundle["independence_contract"]
