import json
import os
import sys

import pytest

HERE = os.path.dirname(__file__)
SKILL = os.path.join(HERE, "..", "skills", "philosophy-review", "SKILL.md")

sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import commands
import cmd_milestone


def _skill_text():
    with open(SKILL, "r", encoding="utf-8") as f:
        return f.read()


def test_skill_exists_with_frontmatter():
    t = _skill_text()
    assert "name: philosophy-review" in t


def test_skill_declares_spec_as_origin_not_implementation():
    t = _skill_text()
    assert "原典" in t and "SPEC" in t
    assert "自己弁護" in t or "意図説明" in t


def test_skill_declares_drift_findings_schema():
    t = _skill_text()
    for key in ("spec_ref", "promised", "implemented", "drift", "severity",
                "skill_gaps"):
        assert key in t, f"missing schema key: {key}"


def test_skill_is_advisory_not_verdict():
    t = _skill_text()
    assert "非 blocking" in t or "助言" in t


@pytest.fixture
def proj(tmp_path, monkeypatch):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps({
        "name": "t",
        "milestones": [{"id": "ms-5", "title": "T", "status": "in_progress",
                        "entries": []}],
        "operations": [],
    }, ensure_ascii=False))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(commands, "_actor_str", lambda: "m/a")
    monkeypatch.setattr(commands, "_resolve_session_id", lambda: "sv-t")
    monkeypatch.setattr(cmd_milestone, "_actor_str", lambda: "m/a")
    monkeypatch.setattr(cmd_milestone, "_resolve_session_id", lambda: "sv-t")
    monkeypatch.setattr(commands, "_spec_exists_for_ms", lambda _id: True)
    monkeypatch.setattr(cmd_milestone, "_spec_exists_for_ms", lambda _id: True)
    return tmp_path


def test_firing_spine_names_the_skill(proj, monkeypatch):
    for k in ("BEACON_MS_ID", "BEACON_REASON", "BEACON_REVIEW"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEACON_MS_ID", "ms-5")
    monkeypatch.setenv("BEACON_REASON", "完了主張")
    monkeypatch.setenv("BEACON_REVIEW", "1")
    commands.cmd_milestone_done()
    trig = json.loads(
        (proj / ".beacon" / "triggers" / "review-due-ms-5.json").read_text())
    assert "philosophy" in trig["bindings"]
    assert "/beacon-review-run --type philosophy" in trig["message"]
