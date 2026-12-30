from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

import target_descriptor as td
import target_engine as te


SEQUENTIAL = {
    "kind": "daily_pipeline",
    "label": "順次パイプライン",
    "type": "persistent",
    "id_prefix": "seq-",
    "collection": "pipelines",
    "phases": [
        {"key": "idle", "label": "待機", "next": ["task1"]},
        {"key": "task1", "label": "ステップ1", "next": ["task2"]},
        {"key": "task2", "label": "ステップ2", "next": ["task3"]},
        {"key": "task3", "label": "ステップ3", "next": ["idle"]},
    ],
}


def test_sequential_cycle_is_declarable_and_valid():
    assert td.has_explicit_adjacency(SEQUENTIAL)
    assert td.validate_descriptor(SEQUENTIAL) == []
    assert td.phase_graph_has_cycle(SEQUENTIAL) is True


def test_sequential_cycle_adjacency_reads_the_pipeline():
    assert td.phase_adjacency(SEQUENTIAL) == {
        "idle": ["task1"],
        "task1": ["task2"],
        "task2": ["task3"],
        "task3": ["idle"],
    }


def test_sequential_cycle_transitions_end_to_end():
    data = {"name": "t"}
    rec = te.create_target(data, SEQUENTIAL, label="日次ETL")
    assert te.current_phase(rec) == "idle"
    order = []
    for _ in range(4):
        _, _, new = te.advance_target(data, SEQUENTIAL, rec["id"])
        order.append(new)
    assert order == ["task1", "task2", "task3", "idle"]
    _, _, new = te.advance_target(data, SEQUENTIAL, rec["id"])
    assert new == "task1"


def test_sequential_cycle_rejects_skipping_a_step():
    data = {"name": "t"}
    rec = te.create_target(data, SEQUENTIAL, label="x")
    te.advance_target(data, SEQUENTIAL, rec["id"])
    with pytest.raises(te.TargetEngineError) as ei:
        te.advance_target(data, SEQUENTIAL, rec["id"], to_phase="task3")
    assert "遷移できません" in str(ei.value)


def test_sequential_cycle_uses_the_same_legality_predicate():
    assert td.is_legal_phase_transition(SEQUENTIAL, "task3", "idle") is True
    assert td.is_legal_phase_transition(SEQUENTIAL, "idle", "task1") is True
    assert td.is_legal_phase_transition(SEQUENTIAL, "task1", "task3") is False
