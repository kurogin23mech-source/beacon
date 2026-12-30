from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILLS = REPO / "skills"
TREK_EXECUTE = SKILLS / "beacon-trek-execute.md"
BUS_ARMED = SKILLS / "beacon-bus-armed.md"
LEGACY_BEACON_TREK = SKILLS / "beacon-trek.md"


def test_legacy_beacon_trek_skill_removed_from_canonical_path():
    assert not LEGACY_BEACON_TREK.exists(), (
        f"{LEGACY_BEACON_TREK} should be archived under .trash/ — "
        "the OLD generic beacon-trek Skill is retired in ms-97 Phase 5 "
        "(G8). If you need it back, restore from .trash/skills-archive-*"
    )


