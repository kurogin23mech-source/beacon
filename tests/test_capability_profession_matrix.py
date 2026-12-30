from __future__ import annotations

import pytest
from capability_profession_matrix import PROFESSIONS, GREEN_PROBES


def _cases():
    for prof, spec in PROFESSIONS.items():
        for cap, probe in GREEN_PROBES.items():
            yield prof, cap, probe, spec


@pytest.mark.parametrize(
    "prof,cap,probe,spec",
    [pytest.param(p, c, pr, s, id=f"{c}:{p}") for p, c, pr, s in _cases()],
)
def test_green_cell_lights_up(prof, cap, probe, spec):
    project = spec["project"]()
    ok = probe(project, spec["target_id"], spec["work_item_id"])
    assert ok, (
        f"GREEN cell [{cap} × {prof}] did not light up: the capability failed to "
        f"surface target={spec['target_id']} / work_item={spec['work_item_id']}. "
        f"Either the capability reaches a concrete collection / hardcodes an arm "
        f"name (make it consume the occupation abstraction), or it belongs in a "
        f"ledger ratchet with an owning MS.")


def test_matrix_covers_the_synthetic_profession():
    assert "compliance" in PROFESSIONS
    assert GREEN_PROBES, "the matrix must probe at least one shared capability"
