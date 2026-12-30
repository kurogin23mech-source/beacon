from __future__ import annotations

import json
import os
import sys
from pathlib import Path

LIB = Path(__file__).parent.parent / "lib"
sys.path.insert(0, str(LIB))
sys.path.insert(0, str(Path(__file__).parent))

import occupation as occ
import target_descriptor as td
import commands
from synth_profession import (
    build_synthetic_project, SYNTHETIC_DESCRIPTOR, SYNTHETIC_PROFESSION)


def _obligation_class(manifest):
    for tc in manifest["target_classes"]:
        if tc["collection"] == "obligations":
            return tc
    raise AssertionError("obligations class missing from manifest")


def test_descriptor_arm_roles_read_explicit_declaration():
    roles = td.arm_roles(SYNTHETIC_DESCRIPTOR)
    assert roles["work_item_arm"] == {"arm": "duties", "item_type": None,
                                      "kind": "duty"}
    assert roles["evidence_arms"] == [{"arm": "attestations", "item_type": None}]


def test_descriptor_arm_roles_convention_fallback():
    legacy = {"kind": "matter", "collection": "matters",
              "decomposition": {"id_field": "id",
                                "arms": ["work_items", "evidence"]}}
    roles = td.arm_roles(legacy)
    assert roles["work_item_arm"] == {"arm": "work_items", "item_type": None,
                                      "kind": "work_item"}
    assert roles["evidence_arms"] == [{"arm": "evidence", "item_type": None}]


def test_manifest_lights_up_synthetic_profession():
    m = occ.profession_manifest(build_synthetic_project())
    assert m["profession"] == SYNTHETIC_PROFESSION
    obl = _obligation_class(m)
    assert obl["kind"] == "obligation"
    assert obl["id_prefix"] == "obl-"
    assert obl["work_item_arm"] == {"arm": "duties", "item_type": None,
                                    "kind": "duty"}
    assert obl["evidence_arms"] == [{"arm": "attestations", "item_type": None}]
    assert obl["changelog"] is None
    assert set(obl) == {"kind", "collection", "id_field", "id_prefix",
                        "narrowing", "arms", "work_item_arm", "evidence_arms",
                        "changelog", "phase_ball", "state_model"}


def _synthetic_project_with_changelog():
    project = build_synthetic_project()
    project["target_classes"][0] = dict(project["target_classes"][0])
    project["target_classes"][0]["changelog"] = {"arm": "audit_log",
                                                  "recorder": "plain"}
    return project


def test_descriptor_lights_up_changelog_when_declared():
    data = _synthetic_project_with_changelog()
    obl = _obligation_class(occ.profession_manifest(data))
    assert obl["changelog"] == {"arm": "audit_log", "recorder": "plain"}
    assert occ.changelog_recorder_for(data, "obligation") == {
        "arm": "audit_log", "recorder": "plain", "collection": "obligations"}
    rec = occ.record_target_entry(data, "obl-1", description="doc add: x",
                                  source="auto", date="2026-08-14", revision_id="d1")
    assert rec["recorded"] is True and rec["target"] == "obl-1"
    log = data["obligations"][0]["audit_log"]
    assert len(log) == 1
    assert log[0]["type"] == "save" and log[0]["description"] == "doc add: x"
    assert log[0]["meta"] == {"source": "auto", "revision_id": "d1"}


def test_descriptor_without_changelog_declaration_still_noops():
    data = build_synthetic_project()
    rec = occ.record_target_entry(data, "obl-1", description="x", source="auto",
                                  date="2026-08-14")
    assert rec["recorded"] is False
    assert rec["reason"] == "obligation-no-changelog"


def test_descriptor_cannot_route_to_the_milestone_recorder():
    data = build_synthetic_project()
    data["target_classes"][0] = dict(data["target_classes"][0])
    data["target_classes"][0]["changelog"] = {"arm": "audit_log",
                                               "recorder": "milestone"}
    assert _obligation_class(occ.profession_manifest(data))["changelog"] is None
    assert occ.changelog_recorder_for(data, "obligation") is None
    rec = occ.record_target_entry(data, "obl-1", description="x", source="auto",
                                  date="2026-08-14")
    assert rec["recorded"] is False and rec["reason"] == "obligation-no-changelog"


def test_validate_descriptor_flags_unsafe_or_malformed_changelog():
    ok = dict(SYNTHETIC_DESCRIPTOR,
              changelog={"arm": "audit_log", "recorder": "plain"})
    assert td.validate_descriptor(ok) == []
    for bad_recorder in ("milestone", "Plain", "append"):
        bad = dict(SYNTHETIC_DESCRIPTOR,
                   changelog={"arm": "audit_log", "recorder": bad_recorder})
        probs = td.validate_descriptor(bad)
        assert any("changelog.recorder" in p for p in probs), (bad_recorder, probs)
    malformed = dict(SYNTHETIC_DESCRIPTOR, changelog="entries")
    assert any("changelog" in p for p in td.validate_descriptor(malformed))
    no_arm = dict(SYNTHETIC_DESCRIPTOR, changelog={"recorder": "plain"})
    assert any("changelog.arm" in p for p in td.validate_descriptor(no_arm))


def test_iter_work_items_yields_duty_only():
    items = list(occ.iter_work_items(build_synthetic_project()))
    assert [(wi["id"], arm) for wi, _t, arm in items] == [("duty-1", "duties")]
    _wi, target, _arm = items[0]
    assert target["id"] == "obl-1"


def test_deadline_candidates_include_synthetic_duty():
    cands = list(occ.iter_deadline_candidates(build_synthetic_project()))
    duty = [c for c in cands if c["kind"] == "duty"]
    assert len(duty) == 1
    assert duty[0]["label"] == "点検レポート提出"
    assert duty[0]["recipient"] == "sv-comp"
    assert duty[0]["target_status"] == "raised"


def test_deadline_due_verb_surfaces_synthetic_duty(tmp_path, monkeypatch, capsys):
    project = build_synthetic_project()
    cwd = tmp_path / "proj"
    (cwd / ".beacon").mkdir(parents=True)
    (cwd / ".beacon" / "project.json").write_text(
        json.dumps(project, ensure_ascii=False), encoding="utf-8")
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(cwd / ".beacon" / "project.json"))
    monkeypatch.setenv("BEACON_JSON", "1")
    monkeypatch.setattr(commands, "_today_iso", lambda: "2026-08-09")
    commands.cmd_deadline_due()
    items = json.loads(capsys.readouterr().out)["items"]
    labels = {i["label"] for i in items}
    assert "点検レポート提出" in labels
