from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

import note_reap

NOTES = [
    {"ts": "t1", "text": "live session's handoff", "session_id": "sv-LIVE"},
    {"ts": "t2", "text": "ended session", "session_id": "sv-DEAD1"},
    {"ts": "t3", "text": "ended session again", "session_id": "sv-DEAD1"},
    {"ts": "t4", "text": "another ended", "session_id": "sv-DEAD2"},
    {"ts": "t5", "text": "legacy untagged"},
]


def test_live_set_is_a_union_of_every_source():
    live, refusal = note_reap.resolve_live_ids(
        current_sid="sv-ME",
        session_json_sid="sv-FILE",
        bridge_sids=["sv-BRIDGE"],
        server_sids=["sv-SERVER"],
        cloud_mode=True,
    )
    assert refusal == ""
    assert live == {"sv-ME", "sv-FILE", "sv-BRIDGE", "sv-SERVER"}


def test_session_json_sid_is_kept_not_reaped():
    live, _ = note_reap.resolve_live_ids(
        current_sid="sv-ME", session_json_sid="sv-SOMEONE_ELSE", cloud_mode=False)
    assert "sv-SOMEONE_ELSE" in live


def test_cloud_mode_refuses_when_server_unreadable():
    live, refusal = note_reap.resolve_live_ids(
        current_sid="sv-ME", server_error="connection refused", cloud_mode=True)
    assert refusal == note_reap.REFUSE_SERVER_UNREADABLE
    assert live == set()


def test_cloud_mode_refuses_when_server_list_is_none():
    live, refusal = note_reap.resolve_live_ids(
        current_sid="sv-ME", server_sids=None, cloud_mode=True)
    assert refusal == note_reap.REFUSE_SERVER_UNREADABLE


def test_cloud_mode_accepts_a_genuinely_empty_server_list():
    live, refusal = note_reap.resolve_live_ids(
        current_sid="sv-ME", server_sids=[], cloud_mode=True)
    assert refusal == ""
    assert live == {"sv-ME"}


def test_local_mode_does_not_need_the_server():
    live, refusal = note_reap.resolve_live_ids(
        current_sid="sv-ME", bridge_sids=["sv-B"],
        server_sids=None, cloud_mode=False)
    assert refusal == ""
    assert live == {"sv-ME", "sv-B"}


def test_blank_ids_do_not_enter_the_live_set():
    live, _ = note_reap.resolve_live_ids(
        current_sid="", session_json_sid="   ", bridge_sids=["", None],
        cloud_mode=False)
    assert live == set()


def test_classify_splits_by_writer_liveness():
    v = note_reap.classify(NOTES, {"sv-LIVE"})
    assert [n["text"] for n in v["kept"]] == ["live session's handoff"]
    assert len(v["orphans"]) == 3
    assert len(v["untagged"]) == 1
    assert v["by_session"] == {"sv-DEAD1": 2, "sv-DEAD2": 1}


def test_untagged_is_kept_by_default():
    v = note_reap.classify(NOTES, {"sv-LIVE"})
    assert all("untagged" not in n["text"] for n in v["doomed"])

    v_opt_in = note_reap.classify(NOTES, {"sv-LIVE"}, include_untagged=True)
    assert any("untagged" in n["text"] for n in v_opt_in["doomed"])


def test_age_is_not_the_criterion():
    old_but_live = [{"ts": "2020-01-01T00:00:00+00:00", "text": "ancient",
                     "session_id": "sv-LIVE"}]
    v = note_reap.classify(old_but_live, {"sv-LIVE"})
    assert v["doomed"] == []
    assert len(v["kept"]) == 1


def test_predicate_agrees_with_classification():
    for include_untagged in (False, True):
        v = note_reap.classify(NOTES, {"sv-LIVE"},
                               include_untagged=include_untagged)
        doomed_keys = {(n.get("ts"), n.get("text")) for n in v["doomed"]}
        by_predicate = {
            (n.get("ts"), n.get("text")) for n in NOTES
            if note_reap.is_doomed(n, {"sv-LIVE"},
                                   include_untagged=include_untagged)
        }
        assert doomed_keys == by_predicate, include_untagged


def test_empty_live_set_still_keeps_untagged_by_default():
    v = note_reap.classify(NOTES, set())
    assert len(v["orphans"]) == 4
    assert len(v["doomed"]) == 4
    assert len(v["untagged"]) == 1
