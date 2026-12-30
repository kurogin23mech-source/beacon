from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILL_PATH = REPO / "skills" / "beacon-review-apply.md"


def test_skill_file_exists():
    assert SKILL_PATH.exists(), (
        "skills/beacon-review-apply.md must exist — the Skill is invoked "
        "via the markdown filename, not via a Python entry-point."
    )


def test_skill_frontmatter_well_formed():
    body = SKILL_PATH.read_text(encoding="utf-8")
    assert body.startswith("---\n"), "frontmatter must start at line 1"
    end = body.find("\n---\n", 4)
    assert end > 0, "frontmatter must close with --- on its own line"
    fm = body[4:end]
    assert "name: beacon-review-apply" in fm
    assert "description:" in fm
    assert "/beacon-review-apply" in fm


def test_skill_has_step_4_5_activation_section():
    body = SKILL_PATH.read_text(encoding="utf-8")
    assert "## Step 4.5:" in body, (
        "Step 4.5 (= 新規 MS の active 化確認) must be its own H2 step — "
        "embedding the prompt inside Step 4 or Step 5 hides it from "
        "future Skill readers"
    )
    assert "e-1892" in body, (
        "Step 4.5 must reference e-1892 — the task that introduced the "
        "forcing function. Drop the reference and the next refactorer "
        "won't know why this step exists."
    )


def test_skill_prompts_to_activate_parent_ms():
    body = SKILL_PATH.read_text(encoding="utf-8")
    assert "active 化しますか" in body or "active にしますか" in body, (
        "Step 4.5 must explicitly ask the user whether to activate an MS "
        "right after spawning new MSes — silent auto-start is too "
        "destructive (worktree + assignee + occupation claim)."
    )


def test_skill_invokes_beacon_milestone_start():
    body = SKILL_PATH.read_text(encoding="utf-8")
    assert "beacon milestone start" in body, (
        "Step 4.5 must call `beacon milestone start <ms-id>` — that is "
        "the ms-81 canonical activation path. Status-only flips skip "
        "the workspace/assignee/occupation work and reintroduce the "
        "ms-65 silent branch-share pathology."
    )


def test_skill_documents_user_decline_path():
    body = SKILL_PATH.read_text(encoding="utf-8")
    assert "default y" in body, (
        "Step 4.5 must document the default answer so the user knows "
        "Enter activates the recommended MS"
    )
    assert "todo のまま" in body, (
        "Step 4.5 decline branch must explicitly warn that all new MSes "
        "stay in todo status — the original ms-71 incident was caused "
        "by a silent todo-residue state"
    )


def test_skill_references_ms71_incident_context():
    body = SKILL_PATH.read_text(encoding="utf-8")
    assert "ms-71" in body or "2026-06-17" in body, (
        "Step 4.5 must reference the ms-71 / 2026-06-17 incident that "
        "drove this forcing function — without it the next reader can't "
        "tell why the prompt is necessary"
    )


def test_skill_mentions_supplementary_trigger_path():
    body = SKILL_PATH.read_text(encoding="utf-8")
    assert "meta-review-parent-stale" in body, (
        "Step 4.5 must name the complementary `meta-review-parent-stale` "
        "trigger so the AC #2 (= session-start side warn route) "
        "intent survives even if the trigger ships in a separate PR"
    )


def test_skill_preserves_existing_observe_step():
    body = SKILL_PATH.read_text(encoding="utf-8")
    assert "## Step 5: レビューMS を observe 化" in body, (
        "Step 5 (= レビューMS を observe 化) must remain unchanged — "
        "e-1892 inserts Step 4.5 BEFORE Step 5, not in place of it"
    )
    assert "beacon milestone observe" in body, (
        "Step 5 must still call `beacon milestone observe` to retire "
        "the meta-review MS as a methodology reference"
    )
