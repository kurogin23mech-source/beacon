import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
JUDGED = ("ax", "maintainability", "philosophy")
RETIRED = re.compile(r"record_only|note-only|記録のみ|why_no_|why_promise_kept|why_criterion_still_met")


def _texts(name):
    return {p: p.read_text(encoding="utf-8")
            for p in sorted((REPO / "skills" / f"{name}-review").glob("*.md"))}


@pytest.mark.parametrize("name", JUDGED)
def test_instrument_offers_no_column_for_harmless_notes(name):
    for path, text in _texts(name).items():
        assert not RETIRED.search(text), path


@pytest.mark.parametrize("name", JUDGED)
def test_example_output_has_findings_as_the_only_defect_list(name):
    skill = (REPO / "skills" / f"{name}-review" / "SKILL.md").read_text(encoding="utf-8")
    example = json.loads(skill.split("```json")[1].split("```")[0])
    object_lists = [k for k, v in example.items() if isinstance(v, list) and v and isinstance(v[0], dict)]
    assert object_lists == ["findings"]


@pytest.mark.parametrize("name", JUDGED)
def test_instrument_puts_comments_out_of_scope(name):
    joined = "".join(_texts(name).values())
    assert re.search(r"コメントと docstring[^\n]*見ない", joined)
    assert "エラー文" in joined and "食い違" in joined


@pytest.mark.parametrize("copy", [
    "skills/beacon-review-run.md",
    "shared/skills/beacon-review-run/SKILL.md",
    "plugins/beacon/skills/beacon-review-run/SKILL.md",
])
def test_orchestrator_has_no_path_for_harmless_notes(copy):
    assert not RETIRED.search((REPO / copy).read_text(encoding="utf-8"))
