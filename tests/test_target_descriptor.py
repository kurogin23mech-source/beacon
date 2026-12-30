import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import target_descriptor as td


CONTRACT = {
    "kind": "contract",
    "label": "契約",
    "profession": "backoffice",
    "type": "single-shot",
    "id_prefix": "ctr-",
    "collection": "contracts",
    "decomposition": {"id_field": "id", "arms": []},
    "fields": [
        {"key": "counterparty", "label": "相手方", "type": "string",
         "required": True},
    ],
    "phases": [
        {"key": "drafting", "label": "起草"},
        {"key": "legal_review", "label": "弁護士レビュー",
         "fields": [
             {"key": "reviewer", "label": "レビュー依頼先", "type": "string"},
             {"key": "risk", "label": "想定リスク", "type": "text"},
         ]},
        {"key": "signed", "label": "締結", "terminal": True},
    ],
}


def _project(descriptors):
    return {"name": "T", "target_classes": descriptors}


def test_load_absent_key_reads_empty():
    assert td.load_descriptors({"name": "legacy"}) == []
    assert td.descriptor_kinds({"name": "legacy"}) == []


def test_load_non_list_reads_empty():
    assert td.load_descriptors({"target_classes": "oops"}) == []
    assert td.load_descriptors({"target_classes": None}) == []


def test_load_and_get_descriptor():
    data = _project([CONTRACT])
    assert td.descriptor_kinds(data) == ["contract"]
    assert td.get_descriptor(data, "contract")["label"] == "契約"
    assert td.get_descriptor(data, "nonexistent") is None
    assert td.get_descriptor(data, "") is None


def test_descriptor_kinds_skips_malformed():
    data = _project([CONTRACT, {"label": "no kind"}, "not a dict", {"kind": ""}])
    assert td.descriptor_kinds(data) == ["contract"]


def test_phase_keys_in_order():
    assert td.phase_keys(CONTRACT) == ["drafting", "legal_review", "signed"]


def test_phase_keys_empty_when_no_phases():
    assert td.phase_keys({"kind": "x"}) == []


def test_terminal_phase_keys():
    assert td.terminal_phase_keys(CONTRACT) == ["signed"]


def test_base_fields():
    keys = [f["key"] for f in td.base_fields(CONTRACT)]
    assert keys == ["counterparty"]


def test_fields_at_phase_adds_per_phase_extension():
    keys = [f["key"] for f in td.fields_at_phase(CONTRACT, "legal_review")]
    assert keys == ["counterparty", "reviewer", "risk"]


def test_fields_at_phase_without_extension_is_base_only():
    keys = [f["key"] for f in td.fields_at_phase(CONTRACT, "drafting")]
    assert keys == ["counterparty"]


def test_fields_at_unknown_phase_is_base_only():
    keys = [f["key"] for f in td.fields_at_phase(CONTRACT, "ghost")]
    assert keys == ["counterparty"]


def test_valid_descriptor_has_no_problems():
    assert td.validate_descriptor(CONTRACT) == []
    assert td.validate_target_classes(_project([CONTRACT])) == {}


def test_missing_required_fields_flagged():
    problems = td.validate_descriptor({"kind": "x"})
    joined = " ".join(problems)
    assert "'label'" in joined
    assert "'id_prefix'" in joined
    assert "'collection'" in joined


def test_profession_is_optional_provenance_not_required():
    problems = td.validate_descriptor({
        "kind": "x", "label": "X", "id_prefix": "x-", "collection": "xs",
        "type": "single-shot", "phases": [{"key": "a"}]})
    joined = " ".join(problems)
    assert "'profession'" not in joined, "profession must not be required"
    assert problems == [], problems


def test_invalid_type_flagged():
    desc = dict(CONTRACT, type="recurring")
    problems = td.validate_descriptor(desc)
    assert any("type" in p for p in problems)


def test_id_prefix_must_end_with_dash():
    desc = dict(CONTRACT, id_prefix="ctr")
    problems = td.validate_descriptor(desc)
    assert any("id_prefix" in p for p in problems)


def test_duplicate_phase_key_flagged():
    desc = dict(CONTRACT, phases=[
        {"key": "a", "label": "A"},
        {"key": "a", "label": "A dup"},
    ])
    problems = td.validate_descriptor(desc)
    assert any("重複" in p for p in problems)


def test_duplicate_field_key_flagged():
    desc = dict(CONTRACT, fields=[
        {"key": "dup", "label": "1"},
        {"key": "dup", "label": "2"},
    ])
    problems = td.validate_descriptor(desc)
    assert any("dup" in p and "重複" in p for p in problems)


def test_unknown_field_type_flagged():
    desc = dict(CONTRACT, fields=[{"key": "k", "type": "blob"}])
    problems = td.validate_descriptor(desc)
    assert any("blob" in p for p in problems)


def test_cross_descriptor_duplicate_kind_flagged():
    result = td.validate_target_classes(_project([CONTRACT, dict(CONTRACT)]))
    assert "(重複)" in result
    assert any("contract" in p for p in result["(重複)"])


def test_cross_descriptor_duplicate_prefix_flagged():
    other = dict(CONTRACT, kind="eval", collection="evals")
    result = td.validate_target_classes(_project([CONTRACT, other]))
    assert any("id_prefix" in p for p in result.get("(重複)", []))


def test_phase_field_required_is_now_accepted():
    desc = dict(CONTRACT, phases=[
        {"key": "p1", "label": "P1",
         "fields": [{"key": "x", "label": "X", "required": True}]},
    ])
    problems = td.validate_descriptor(desc)
    assert problems == []


def test_base_field_required_still_allowed():
    assert td.validate_descriptor(CONTRACT) == []


def test_validation_never_raises_on_garbage():
    assert td.validate_descriptor("not a dict")
    assert td.validate_descriptor(123)
    td.validate_target_classes({"target_classes": ["x", 1, None, {}]})


def test_build_descriptor_shape_and_default_arms():
    desc = td.build_descriptor(
        kind="ringi", label="稟議", profession="legal", dtype="single-shot",
        id_prefix="rg-", collection="ringis",
        fields=[{"key": "amount", "label": "金額", "type": "money"}],
        phases=[{"key": "draft", "label": "起案"},
                {"key": "approved", "label": "決裁", "terminal": True}])
    assert desc["kind"] == "ringi"
    assert desc["type"] == "single-shot"
    assert desc["decomposition"]["arms"] == ["work_items", "evidence"]
    assert td.validate_descriptor(desc) == []


def test_append_descriptor_writes_and_is_readable():
    data = {"name": "t", "profession": "legal"}
    desc = td.build_descriptor(
        kind="ringi", label="稟議", profession="legal", dtype="single-shot",
        id_prefix="rg-", collection="ringis")
    problems = td.append_descriptor(data, desc)
    assert problems == []
    assert td.descriptor_kinds(data) == ["ringi"]
    assert td.get_descriptor(data, "ringi")["label"] == "稟議"


def test_append_descriptor_rejects_invalid_without_writing():
    data = {"name": "t"}
    bad = td.build_descriptor(kind="", label="x", profession="legal",
                              dtype="bogus", id_prefix="rg", collection="")
    problems = td.append_descriptor(data, bad)
    assert problems
    assert td.load_descriptors(data) == []


def test_append_descriptor_rejects_duplicate_kind_and_prefix():
    data = {"name": "t"}
    first = td.build_descriptor(kind="ringi", label="稟議", profession="legal",
                                dtype="single-shot", id_prefix="rg-",
                                collection="ringis")
    assert td.append_descriptor(data, first) == []
    dup_kind = td.build_descriptor(kind="ringi", label="別", profession="legal",
                                   dtype="single-shot", id_prefix="rg2-",
                                   collection="ringis2")
    assert any("kind" in p for p in td.append_descriptor(data, dup_kind))
    dup_prefix = td.build_descriptor(kind="other", label="別", profession="legal",
                                     dtype="single-shot", id_prefix="rg-",
                                     collection="others")
    assert any("id_prefix" in p for p in td.append_descriptor(data, dup_prefix))
    assert td.descriptor_kinds(data) == ["ringi"]


MONITOR = {
    "kind": "monitor",
    "label": "監視",
    "type": "persistent",
    "id_prefix": "mon-",
    "collection": "monitors",
    "phases": [
        {"key": "idle", "next": ["due"]},
        {"key": "due", "next": ["running"]},
        {"key": "running", "next": ["idle"]},
    ],
}


def test_implicit_linear_adjacency_is_the_default():
    assert not td.has_explicit_adjacency(CONTRACT)
    assert td.phase_successors(CONTRACT, "drafting") == ["legal_review"]
    assert td.phase_successors(CONTRACT, "legal_review") == ["signed"]
    assert td.phase_successors(CONTRACT, "signed") == []
    assert td.phase_adjacency(CONTRACT) == {
        "drafting": ["legal_review"],
        "legal_review": ["signed"],
        "signed": [],
    }


def test_implicit_graph_is_acyclic():
    assert td.phase_graph_has_cycle(CONTRACT) is False


def test_unknown_phase_has_no_successors():
    assert td.phase_successors(CONTRACT, "ghost") == []
    assert td.phase_successors({"kind": "x"}, "anything") == []


def test_explicit_cyclic_adjacency_declared_and_read():
    assert td.has_explicit_adjacency(MONITOR)
    assert td.phase_successors(MONITOR, "running") == ["idle"]
    assert td.phase_adjacency(MONITOR) == {
        "idle": ["due"], "due": ["running"], "running": ["idle"]}
    assert td.phase_graph_has_cycle(MONITOR) is True


def test_explicit_dead_end_phase_has_no_successors():
    desc = dict(MONITOR, phases=[
        {"key": "idle", "next": ["running"]},
        {"key": "running"},
    ])
    assert td.phase_successors(desc, "running") == []


def test_persistent_cycle_is_valid():
    assert td.validate_descriptor(MONITOR) == []
    assert td.validate_target_classes(_project([MONITOR])) == {}


def test_finite_cycle_is_rejected():
    desc = dict(MONITOR, type="single-shot")
    problems = td.validate_descriptor(desc)
    assert any("循環" in p for p in problems)


def test_dangling_next_edge_flagged():
    desc = dict(MONITOR, phases=[
        {"key": "idle", "next": ["ghost"]},
        {"key": "due", "next": ["idle"]},
    ])
    problems = td.validate_descriptor(desc)
    assert any("ghost" in p and "宣言されていない" in p for p in problems)


def test_duplicate_next_edge_flagged():
    desc = dict(MONITOR, phases=[
        {"key": "idle", "next": ["due", "due"]},
        {"key": "due", "next": ["idle"]},
    ])
    problems = td.validate_descriptor(desc)
    assert any("重複" in p for p in problems)


def test_malformed_next_not_a_list_flagged():
    desc = dict(MONITOR, phases=[
        {"key": "idle", "next": "due"},
        {"key": "due", "next": ["idle"]},
    ])
    problems = td.validate_descriptor(desc)
    assert any("リスト" in p for p in problems)
    assert td.phase_successors(desc, "idle") == []


def test_terminal_phase_cannot_declare_successors():
    desc = dict(CONTRACT, phases=[
        {"key": "drafting", "next": ["signed"]},
        {"key": "signed", "next": ["drafting"], "terminal": True},
    ])
    problems = td.validate_descriptor(desc)
    assert any("終端" in p for p in problems)


def test_release_default_descriptor_unaffected():
    assert td.validate_descriptor(td.RELEASE_DESCRIPTOR) == []
    assert td.phase_graph_has_cycle(td.RELEASE_DESCRIPTOR) is False
    assert td.phase_successors(td.RELEASE_DESCRIPTOR, "draft") == ["published"]


def test_is_legal_phase_transition_reads_the_graph():
    assert td.is_legal_phase_transition(MONITOR, "idle", "due") is True
    assert td.is_legal_phase_transition(MONITOR, "running", "idle") is True
    assert td.is_legal_phase_transition(MONITOR, "idle", "running") is False
    assert td.is_legal_phase_transition(MONITOR, "idle", "idle") is True
    assert td.is_legal_phase_transition(CONTRACT, "drafting", "legal_review") is True
    assert td.is_legal_phase_transition(CONTRACT, "signed", "drafting") is False


MAP_CLASS = dict(
    CONTRACT,
    kind="feature", label="機能単位", id_prefix="feat-", collection="features",
    deliverable={"kind": "feature-map", "label": "機能",
                 "projector": "doc", "ref": "application-map"},
)

DEAL_CLASS = dict(
    CONTRACT,
    kind="deal", label="商談", id_prefix="deal-", collection="deals",
    deliverable={"kind": "pipeline", "projector": "rollup"},
)


def test_deliverable_absent_reads_none():
    assert td.deliverable_projection(CONTRACT) is None
    assert td.deliverable_projection({"kind": "x"}) is None
    assert td.deliverable_projection("not a dict") is None


def test_deliverable_doc_projector_read():
    proj = td.deliverable_projection(MAP_CLASS)
    assert proj == {"kind": "feature-map", "label": "機能",
                    "projector": "doc", "ref": "application-map"}


def test_deliverable_rollup_defaults_label_and_ref_empty():
    proj = td.deliverable_projection(DEAL_CLASS)
    assert proj == {"kind": "pipeline", "label": "",
                    "projector": "rollup", "ref": ""}


def test_deliverable_unsafe_projector_reads_none_and_flags():
    bad = dict(CONTRACT, deliverable={"kind": "k", "projector": "bogus"})
    assert td.deliverable_projection(bad) is None
    problems = td.validate_descriptor(bad)
    assert any("projector" in p for p in problems)


def test_deliverable_missing_kind_flagged():
    bad = dict(CONTRACT, deliverable={"projector": "doc"})
    problems = td.validate_descriptor(bad)
    assert any("deliverable.kind" in p for p in problems)


def test_deliverable_missing_projector_flagged():
    bad = dict(CONTRACT, deliverable={"kind": "k"})
    problems = td.validate_descriptor(bad)
    assert any("deliverable.projector" in p for p in problems)


def test_deliverable_not_a_dict_flagged():
    bad = dict(CONTRACT, deliverable="oops")
    problems = td.validate_descriptor(bad)
    assert any("deliverable" in p for p in problems)


def test_valid_deliverable_classes_have_no_problems():
    assert td.validate_descriptor(MAP_CLASS) == []
    assert td.validate_descriptor(DEAL_CLASS) == []


def test_build_descriptor_emits_deliverable_only_when_given():
    without = td.build_descriptor(kind="a", label="A", dtype="single-shot",
                                  id_prefix="a-", collection="aa")
    assert td.DELIVERABLE_KEY not in without
    with_dl = td.build_descriptor(kind="b", label="B", dtype="single-shot",
                                  id_prefix="b-", collection="bb",
                                  deliverable={"kind": "pipeline",
                                               "projector": "rollup"})
    assert with_dl[td.DELIVERABLE_KEY] == {"kind": "pipeline",
                                           "projector": "rollup"}
    assert td.validate_descriptor(with_dl) == []
