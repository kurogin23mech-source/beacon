import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import session_log


def _commit(eid, sid, msg=""):
    return {"id": eid, "type": "commit",
            "meta": {"session_id": sid, "message": msg}}


def test_collect_surfaces_target_ids():
    data = {"milestones": [
        {"id": "ms-1", "entries": [_commit("e-1", "S1"), _commit("e-2", "S1")]},
        {"id": "ms-2", "entries": [_commit("e-3", "S1")]},
        {"id": "ms-3", "entries": [_commit("e-9", "OTHER")]},
    ]}
    out = session_log.collect_project_entries(data, "S1")
    assert out["commit_ids"] == ["e-1", "e-2", "e-3"]
    assert out["target_ids"] == ["ms-1", "ms-2"]


def test_read_fork_target_id():
    with tempfile.TemporaryDirectory() as tmp:
        bd = Path(tmp)
        (bd / "fork.json").write_text(
            json.dumps({"target_ms_id": "ms-153", "child_branch": "x"}),
            encoding="utf-8")
        assert session_log._read_fork_target_id(bd) == "ms-153"


def test_read_fork_target_id_missing_or_malformed():
    with tempfile.TemporaryDirectory() as tmp:
        bd = Path(tmp)
        assert session_log._read_fork_target_id(bd) == ""
        (bd / "fork.json").write_text("{ not json", encoding="utf-8")
        assert session_log._read_fork_target_id(bd) == ""
        (bd / "fork.json").write_text(json.dumps({"child_branch": "x"}),
                                      encoding="utf-8")
        assert session_log._read_fork_target_id(bd) == ""


def test_aggregate_attributes_to_fork_target():
    with tempfile.TemporaryDirectory() as tmp:
        bd = Path(tmp)
        (bd / "fork.json").write_text(
            json.dumps({"target_ms_id": "ms-153"}), encoding="utf-8")
        data = {"milestones": [
            {"id": "ms-153", "entries": [_commit("e-1", "S1", "work")]}]}
        payload = session_log.aggregate_session(
            project_data=data, beacon_dir=bd, session_id="S1")
        assert payload["target_ids"] == ["ms-153"]
        assert payload["target_id"] == "ms-153"
        assert payload["target_source"] == "fork"


def test_aggregate_fork_unions_other_touched_targets():
    with tempfile.TemporaryDirectory() as tmp:
        bd = Path(tmp)
        (bd / "fork.json").write_text(
            json.dumps({"target_ms_id": "ms-153"}), encoding="utf-8")
        data = {"milestones": [
            {"id": "ms-153", "entries": [_commit("e-1", "S1", "work")]},
            {"id": "ms-99", "entries": [_commit("e-2", "S1", "side")]}]}
        payload = session_log.aggregate_session(
            project_data=data, beacon_dir=bd, session_id="S1")
        assert payload["target_ids"] == ["ms-153", "ms-99"]
        assert payload["target_source"] == "fork"


def test_aggregate_infers_target_without_fork():
    with tempfile.TemporaryDirectory() as tmp:
        bd = Path(tmp)
        data = {"milestones": [
            {"id": "ms-42", "entries": [_commit("e-1", "S1", "work")]}]}
        payload = session_log.aggregate_session(
            project_data=data, beacon_dir=bd, session_id="S1")
        assert payload["target_ids"] == ["ms-42"]
        assert payload["target_id"] == "ms-42"
        assert payload["target_source"] == "inferred"


def test_aggregate_multi_inferred_keeps_all_targets():
    with tempfile.TemporaryDirectory() as tmp:
        bd = Path(tmp)
        data = {"milestones": [
            {"id": "ms-1", "entries": [_commit("e-1", "S1", "a")]},
            {"id": "ms-2", "entries": [_commit("e-2", "S1", "b")]}]}
        payload = session_log.aggregate_session(
            project_data=data, beacon_dir=bd, session_id="S1")
        assert payload["target_ids"] == ["ms-1", "ms-2"]
        assert payload["target_source"] == "inferred"


def test_aggregate_project_wide_when_no_work():
    with tempfile.TemporaryDirectory() as tmp:
        bd = Path(tmp)
        data = {"milestones": []}
        payload = session_log.aggregate_session(
            project_data=data, beacon_dir=bd, session_id="S1")
        assert payload["target_ids"] == []
        assert payload["target_id"] == ""
        assert payload["target_source"] == "none"
