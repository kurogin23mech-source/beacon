import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import routers_projects as rp


def _session_payload(model):
    return {k: v for k, v in model.model_dump().items() if v is not None}


def test_session_log_upsert_carries_worked_target_attribution():
    m = rp.SessionLogUpsert(
        summary="s", target_ids=["ms-1", "opp-2"], target_id="ms-1",
        target_source="fork")
    payload = _session_payload(m)
    assert payload["target_ids"] == ["ms-1", "opp-2"]
    assert payload["target_id"] == "ms-1"
    assert payload["target_source"] == "fork"


def test_session_log_upsert_omits_attribution_when_absent():
    m = rp.SessionLogUpsert(summary="s")
    payload = _session_payload(m)
    assert "target_ids" not in payload
    assert "target_id" not in payload
    assert "target_source" not in payload


def test_note_create_declares_worked_target_fields():
    m = rp.NoteCreate(text="hi", target_ids=["ms-1"], target_id="ms-1")
    dumped = m.model_dump()
    assert dumped["target_ids"] == ["ms-1"]
    assert dumped["target_id"] == "ms-1"


def test_note_create_defaults_have_no_attribution():
    m = rp.NoteCreate(text="hi")
    assert m.target_ids is None
    assert m.target_id is None
