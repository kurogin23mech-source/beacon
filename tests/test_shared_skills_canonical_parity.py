from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))
import skill_converter as sc

SHARED = REPO / "shared" / "skills"
LEGACY = REPO / "skills"


def _migrated_names() -> list[str]:
    if not SHARED.is_dir():
        return []
    return sorted(
        p.name
        for p in SHARED.iterdir()
        if p.is_dir() and (p / "SKILL.md").is_file()
    )


def _legacy_body(text: str) -> str:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return text
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return "".join(lines[i + 1:])
    return text


MIGRATED = _migrated_names()


def _distributable_legacy_names() -> list[str]:
    if not LEGACY.is_dir():
        return []
    return sorted(
        p.stem for p in LEGACY.glob("*.md") if not p.stem.startswith("_")
    )


def test_no_distributable_skill_is_legacy_only():
    legacy_only = [n for n in _distributable_legacy_names() if n not in set(MIGRATED)]
    assert not legacy_only, (
        "these Skills exist only as legacy skills/<name>.md and are NOT in "
        "shared/skills/<name>/, so the Codex plugin build (canonical-only) drops "
        f"them: {legacy_only}. Migrate them to shared/skills/ (SKILL.md + "
        "clients/claude.yaml) and run scripts/build-codex-plugin-skills.py."
    )


def test_at_least_the_pathfinder_is_migrated():
    assert "beacon-session-start" in MIGRATED, (
        "shared/skills/beacon-session-start/ is the e-3145 pathfinder and must "
        "exist; an empty MIGRATED list means the discovery path is broken."
    )


@pytest.mark.parametrize("name", MIGRATED)
def test_canonical_skill_is_valid(name):
    skill = sc.read_canonical_skill(SHARED / name)
    assert skill.name == name


@pytest.mark.parametrize("name", MIGRATED)
def test_canonical_matches_legacy_body_and_description(name):
    skill = sc.read_canonical_skill(SHARED / name)
    legacy = LEGACY / f"{name}.md"
    assert legacy.is_file(), (
        f"legacy skills/{name}.md is missing while shared/skills/{name}/ exists. "
        "During migration both copies must exist and agree; remove this parity "
        "test's coverage for a skill only when its legacy file is retired "
        "(source-of-truth consolidation)."
    )
    legacy_txt = legacy.read_text(encoding="utf-8")
    assert skill.body.strip() == _legacy_body(legacy_txt).strip(), (
        f"shared/skills/{name}/SKILL.md and skills/{name}.md bodies have drifted. "
        "Edit BOTH copies (or retire the legacy file). ms-93 cohort migration."
    )
    assert skill.description and skill.description in legacy_txt, (
        f"description drift between shared/skills/{name}/ and skills/{name}.md."
    )


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
