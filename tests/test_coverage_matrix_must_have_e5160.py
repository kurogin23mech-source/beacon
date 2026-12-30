from __future__ import annotations

import pytest

import occupation
from capability_profession_matrix import (
    MUST_HAVE_CAPABILITIES,
    TARGET_CLASSES,
    _manifest_tc,
)


def _cells():
    for kind, row in TARGET_CLASSES.items():
        for cap, spec in MUST_HAVE_CAPABILITIES.items():
            yield kind, row, cap, spec


@pytest.mark.parametrize(
    "kind,row,cap,spec",
    [pytest.param(k, r, c, s, id=f"{c}:{k}") for k, r, c, s in _cells()],
)
def test_matrix_cell_is_green_or_declared_absent(kind, row, cap, spec):
    project = row["project"]()
    tc = _manifest_tc(project, kind)
    assert tc is not None, (
        f"{kind!r} is a matrix row but not a profession_manifest Target-class — "
        f"add it to the manifest or drop the row.")

    is_na = spec["na"](tc)
    lit = spec["probe"](row["project"](), kind, row["target_id"],
                        row["work_item_id"])

    if is_na:
        assert not lit, (
            f"cell [{cap} × {kind}] is DECLARED N/A (the manifest arm this "
            f"capability rides — work_item_arm for deadline / evidence_arms for "
            f"evidence — is empty on {kind!r}) but the capability lit up anyway. "
            f"The manifest declaration is stale: give {kind!r} the arm, or drop "
            f"the N/A predicate.")
    else:
        assert lit, (
            f"cell [{cap} × {kind}] is EMPTY — the Target-class silently lacks the "
            f"'{cap}' capability. Either wire it to the occupation abstraction so "
            f"it lights up, or declare the absence in the manifest (an empty arm) "
            f"if the class genuinely has no such grain.")


def test_columns_are_exactly_the_five_must_have_capabilities():
    assert set(MUST_HAVE_CAPABILITIES) == {
        "phase_advance", "deadline", "evidence", "completion_gate", "claim",
    }


def test_rows_cover_every_manifest_target_class():
    seen_kinds = set()
    for row in TARGET_CLASSES.values():
        for tc in occupation.profession_manifest(row["project"]())["target_classes"]:
            seen_kinds.add(tc["kind"])
    for tc in occupation.profession_manifest({})["target_classes"]:
        seen_kinds.add(tc["kind"])
    missing = seen_kinds - set(TARGET_CLASSES)
    assert not missing, (
        f"manifest Target-class(es) {sorted(missing)} have no coverage-matrix "
        f"row — add them to TARGET_CLASSES so every must-have capability is "
        f"checked against them.")


def test_operation_is_a_row_with_declared_absences():
    assert "operation" in TARGET_CLASSES
    project = TARGET_CLASSES["operation"]["project"]()
    tc = _manifest_tc(project, "operation")
    assert tc is not None
    assert MUST_HAVE_CAPABILITIES["deadline"]["na"](tc) is True
    assert MUST_HAVE_CAPABILITIES["evidence"]["na"](tc) is True
    assert MUST_HAVE_CAPABILITIES["completion_gate"]["na"](tc) is False


def test_release_is_a_row_with_declared_absences():
    assert "release" in TARGET_CLASSES
    project = TARGET_CLASSES["release"]["project"]()
    tc = _manifest_tc(project, "release")
    assert tc is not None, "release is not in the profession_manifest — the " \
        "effective_descriptors injection regressed."
    assert tc["collection"] == "release_targets"
    assert MUST_HAVE_CAPABILITIES["deadline"]["na"](tc) is True
    assert MUST_HAVE_CAPABILITIES["evidence"]["na"](tc) is True
    assert MUST_HAVE_CAPABILITIES["completion_gate"]["na"](tc) is False


def test_release_surfaces_in_the_bare_dev_manifest_floor():
    import occupation
    kinds = {tc["kind"]
             for tc in occupation.profession_manifest({})["target_classes"]}
    assert "release" in kinds


def test_account_is_a_row_with_a_declared_completion_gate_absence():
    assert "account" in TARGET_CLASSES
    row = TARGET_CLASSES["account"]
    project = row["project"]()
    tc = _manifest_tc(project, "account")
    assert tc is not None, "account is not in the profession_manifest — the " \
        "TARGET_COLLECTIONS / _COLLECTION_KIND registration regressed."
    assert tc["collection"] == "accounts"
    assert MUST_HAVE_CAPABILITIES["completion_gate"]["na"](tc) is True
    for cap in ("phase_advance", "deadline", "evidence", "claim"):
        assert MUST_HAVE_CAPABILITIES[cap]["na"](tc) is False, cap
    for cap in ("phase_advance", "deadline", "evidence", "claim"):
        lit = MUST_HAVE_CAPABILITIES[cap]["probe"](
            row["project"](), "account", row["target_id"], row["work_item_id"])
        assert lit, f"account {cap} cell did not light up"


def test_completion_gate_cell_is_behavioural_not_label_only(monkeypatch):
    import target_state as ts
    row = TARGET_CLASSES["milestone"]
    probe = MUST_HAVE_CAPABILITIES["completion_gate"]["probe"]
    assert probe(row["project"](), "milestone",
                 row["target_id"], row["work_item_id"]) is True
    broken = dict(ts.BUILTIN_STATE_MODELS["milestone"], routed_states={},
                  advanceable_states=("todo", "in_progress", "done"))
    monkeypatch.setitem(ts.BUILTIN_STATE_MODELS, "milestone", broken)
    assert ts.completion_gate_for(ts.state_model_for(None, "milestone")) is not None
    assert probe(row["project"](), "milestone",
                 row["target_id"], row["work_item_id"]) is False


def test_account_completion_gate_na_is_driven_by_never_terminal_declaration():
    project = TARGET_CLASSES["account"]["project"]()
    tc = _manifest_tc(project, "account")
    assert MUST_HAVE_CAPABILITIES["completion_gate"]["na"](tc) is True
    forced = dict(tc)
    forced["state_model"] = dict(tc["state_model"], never_terminal=False)
    assert MUST_HAVE_CAPABILITIES["completion_gate"]["na"](forced) is False, (
        "forcing account to never_terminal=False must drop its completion-gate N/A "
        "(the cell would then be a silent gap) — the N/A is declaration-driven.")
    op_tc = _manifest_tc(TARGET_CLASSES["operation"]["project"](), "operation")
    assert MUST_HAVE_CAPABILITIES["completion_gate"]["na"](op_tc) is False
