from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

SALES = sorted(p.stem.replace(".md", "")
               for p in (ROOT / "skills").glob("beacon-sales-*.md"))


def test_there_are_sales_skills_to_check():
    assert len(SALES) >= 14


@pytest.mark.parametrize("name", SALES)
def test_sales_skill_is_canonical_and_parses(name):
    import skill_converter as sc
    d = ROOT / "shared" / "skills" / name
    assert (d / "SKILL.md").is_file(), f"{name} not migrated to shared/skills/"
    assert (d / "clients" / "claude.yaml").is_file(), f"{name} missing claude.yaml"
    skill = sc.read_canonical_skill(d)
    assert skill.name == name


@pytest.mark.parametrize("name", SALES)
def test_sales_skill_shipped_in_codex_plugin(name):
    plugin_skill = ROOT / "plugins" / "beacon" / "skills" / name / "SKILL.md"
    assert plugin_skill.is_file(), (
        f"{name} not materialized into the Codex plugin — run "
        "python3 scripts/build-codex-plugin-skills.py"
    )


@pytest.mark.parametrize("name", SALES)
def test_canonical_skill_md_has_no_profession_field(name):
    skill_md = (ROOT / "shared" / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
    fm = skill_md.split("---", 2)[1]
    assert "profession:" not in fm
