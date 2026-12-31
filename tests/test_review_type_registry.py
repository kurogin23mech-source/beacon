import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import review_spine


def test_builtin_types_discovered_from_disk_descriptors():
    reg = review_spine.load_review_types()
    assert "ax" in reg
    assert "philosophy" in reg
    assert reg["ax"]["origin"]["kind"] == "repo-file"
    assert reg["ax"]["origin"]["ref"] == "skills/ax-review/principles.md"
    assert reg["philosophy"]["origin"]["kind"] == "doc"


def test_ax_and_philosophy_descriptor_files_exist():
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for d in ("ax-review", "philosophy-review"):
        p = os.path.join(repo, "skills", d, "review-type.json")
        assert os.path.isfile(p), f"{p} must exist (types are data, not code)"
        desc = json.load(open(p, encoding="utf-8"))
        assert desc["judge_run"] is True


def test_judge_run_filter_excludes_human_gated():
    jr = review_spine.judge_run_review_types()
    assert set(jr) >= {"ax", "philosophy"}
    assert review_spine.REVIEW_ATTAINMENT not in jr


def test_new_type_registers_from_descriptor_no_code_edit(tmp_path):
    skills = tmp_path / "skills"
    (skills / "security-review").mkdir(parents=True)
    (skills / "security-review" / "review-type.json").write_text(json.dumps({
        "id": "security",
        "judge_run": True,
        "label": "Security drift",
        "origin": {"kind": "repo-file", "ref": "skills/security-review/principles.md"},
    }), encoding="utf-8")
    reg = review_spine.load_review_types(skills_dir=str(skills))
    assert "security" in reg
    assert reg["security"]["origin"]["kind"] == "repo-file"
    assert "security" in review_spine.judge_run_review_types(skills_dir=str(skills))


def test_malformed_descriptor_is_skipped_not_crashing(tmp_path):
    skills = tmp_path / "skills"
    (skills / "broken").mkdir(parents=True)
    (skills / "broken" / "review-type.json").write_text("{not json", encoding="utf-8")
    (skills / "noid").mkdir(parents=True)
    (skills / "noid" / "review-type.json").write_text("{}", encoding="utf-8")
    reg = review_spine.load_review_types(skills_dir=str(skills))
    assert "ax" in reg and "philosophy" in reg
    assert "broken" not in reg and "" not in reg


def test_assemble_accepts_any_registered_judge_type():
    b = review_spine.assemble_review_context(
        "security",
        origin_id="skills/security-review/principles.md",
        origin_content="rule 1 ...",
        diff_text="+x",
        mode="diff",
        target_ref="PR #1",
        known_judge_types={"security", "ax", "philosophy"},
    )
    assert b["review_type"] == "security"


def test_assemble_rejects_type_absent_from_known_set():
    with pytest.raises(ValueError) as e:
        review_spine.assemble_review_context(
            "security",
            origin_id="x", origin_content="y", diff_text="z",
            mode="diff", target_ref="ms-1",
            known_judge_types={"ax", "philosophy"},
        )
    assert "review-type.json" in str(e.value)
