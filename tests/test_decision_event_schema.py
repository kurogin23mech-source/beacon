from __future__ import annotations

import importlib
import inspect
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import decision_event as de


def test_known_kinds_documented_but_vocabulary_open():
    assert de.KNOWN_DECISION_KINDS >= frozenset({"dm-send", "scope-approval"})
    assert not ({"trek-review", "halt", "resume"} & de.KNOWN_DECISION_KINDS)
    assert {"task-done", "completion-verdict", "review-adjudication",
            "log-backstop"} <= de.KNOWN_DECISION_KINDS
    assert de.DECISION_KINDS is de.KNOWN_DECISION_KINDS


def test_decided_by_vocabulary():
    assert de.DECIDED_BY == frozenset(
        {"autonomous-AI", "AI-proposed-human-chose",
         "human-delegated", "programmatic"}
    )


def test_build_produces_full_shape_without_outcome():
    e = de.build_decision_event(
        kind="dm-send",
        decision="sent",
        context="問題に直面した",
        who={"session_id": "sv-1", "user_id": "u1", "agent": "claude"},
        rationale="相談した方が速いと判断",
        related={"event_id": "evt-1", "in_reply_to": "evt-0"},
    )
    assert set(e) == {
        "decision_id", "kind", "decision", "context", "rationale",
        "decided_by", "evidence", "options",
        "who", "related", "created_at",
    }
    assert "outcome" not in e
    assert e["decision_id"].startswith("dec-")
    assert e["who"] == {"session_id": "sv-1", "user_id": "u1", "agent": "claude"}
    assert e["related"] == {
        "event_id": "evt-1", "trek_id": None,
        "task_id": None, "target_id": None, "in_reply_to": "evt-0",
    }
    assert e["created_at"].endswith("Z")
    assert e["decided_by"] is None
    assert e["evidence"] == []
    assert e["options"] == []


def test_unknown_kind_accepted_but_empty_rejected():
    e = de.build_decision_event(kind="deploy", decision="shipped")
    assert e["kind"] == "deploy"
    with pytest.raises(ValueError):
        de.build_decision_event(kind="", decision="x")
    with pytest.raises(ValueError):
        de.build_decision_event(kind="   ", decision="x")


def test_decided_by_allows_honest_empty_evidence():
    e0 = de.build_decision_event(
        kind="task-done", decision="e-5591 done",
        decided_by="autonomous-AI",
    )
    assert e0["decided_by"] == "autonomous-AI"
    assert e0["evidence"] == []
    e = de.build_decision_event(
        kind="task-done", decision="e-5591 done",
        decided_by="autonomous-AI",
        rationale="AC1/AC6 を満たすと判断",
        evidence=["server/decision_event.py:75", "commit:abc1234"],
        options=["schema 新設", "既存 field 再利用"],
    )
    assert e["decided_by"] == "autonomous-AI"
    assert e["evidence"] == ["server/decision_event.py:75", "commit:abc1234"]
    assert e["options"] == ["schema 新設", "既存 field 再利用"]


def test_unknown_decided_by_rejected():
    with pytest.raises(ValueError):
        de.build_decision_event(
            kind="task-done", decision="x",
            decided_by="the-vibes", evidence=["ref"],
        )


def test_evidence_normalizes_single_string_and_drops_blanks():
    e = de.build_decision_event(
        kind="task-done", decision="x",
        decided_by="programmatic", evidence="commit:deadbeef",
    )
    assert e["evidence"] == ["commit:deadbeef"]
    e2 = de.build_decision_event(
        kind="review-adjudication", decision="approve",
        decided_by="human-delegated",
        evidence=["", "  ", "file:1"],
    )
    assert e2["evidence"] == ["file:1"]


def test_decision_required():
    with pytest.raises(ValueError):
        de.build_decision_event(kind="halt", decision="")
    with pytest.raises(ValueError):
        de.build_decision_event(kind="halt", decision="   ")


def test_context_may_be_empty_but_rationale_optional():
    e = de.build_decision_event(kind="halt", decision="halt")
    assert e["context"] == ""
    assert e["rationale"] is None


def test_who_and_related_normalized_from_partial():
    e = de.build_decision_event(
        kind="trek-review", decision="approve",
        who={"session_id": "sv-9"},
        related={"trek_id": "tk-1", "task_id": "T-5"},
    )
    assert e["who"] == {"session_id": "sv-9", "user_id": "", "agent": None}
    assert e["related"]["trek_id"] == "tk-1"
    assert e["related"]["task_id"] == "T-5"
    assert e["related"]["event_id"] is None


def test_unknown_related_key_raises_not_silently_dropped():
    with pytest.raises(ValueError) as ei:
        de.build_decision_event(
            kind="review-adjudication", decision="approve",
            related={"task_id": "e-1", "pr_number": "710"},
        )
    assert "pr_number" in str(ei.value)

    e = de.build_decision_event(
        kind="review-adjudication", decision="approve",
        related={"task_id": "e-1"},
    )
    assert e["related"]["task_id"] == "e-1"
    assert e["related"]["event_id"] is None


def test_created_at_and_decision_id_preserved_when_given():
    e = de.build_decision_event(
        kind="resume", decision="resume",
        created_at="2026-01-01T00:00:00.000000Z", decision_id="dec-fixed",
    )
    assert e["created_at"] == "2026-01-01T00:00:00.000000Z"
    assert e["decision_id"] == "dec-fixed"


def test_assert_no_outcome_guard():
    de.assert_no_outcome({"kind": "dm-send"})
    with pytest.raises(ValueError):
        de.assert_no_outcome({"kind": "dm-send", "outcome": "worked"})


@pytest.mark.parametrize("mod_name", ["dynamodb_client", "firestore_client",
                                      "mysql_client"])
def test_backend_exposes_decision_event_functions(mod_name):
    try:
        mod = importlib.import_module(mod_name)
    except Exception as exc:
        pytest.skip(f"{mod_name} import unavailable: {exc}")
    assert hasattr(mod, "append_decision_event")
    assert hasattr(mod, "list_decision_events")
    sig = inspect.signature(mod.list_decision_events)
    params = sig.parameters
    assert "kind" in params and params["kind"].default == ""
    assert "limit" in params and params["limit"].default == 100
    assert "since" in params and params["since"].default == ""
    assert "exclude_kinds" in params and params["exclude_kinds"].default is None


def _fresh_dynamo():
    import dynamodb_client as dyn
    dyn._DECISION_EVENTS_FALLBACK.clear()
    return dyn


def test_dynamo_roundtrip_order_since_limit_isolation():
    dyn = _fresh_dynamo()
    pid = "proj-A"
    for i, (k, d, c) in enumerate([
        ("dm-send", "sent", "A"),
        ("trek-review", "approve", "B"),
        ("halt", "halt", "C"),
    ]):
        rec = de.build_decision_event(
            kind=k, decision=d, context=c,
            who={"session_id": f"sv{i}", "user_id": "u"},
            created_at=f"2026-07-11T0{i}:00:00.000000Z",
        )
        dyn.append_decision_event(pid, rec)

    rows = dyn.list_decision_events(pid)
    assert [r["kind"] for r in rows] == ["dm-send", "trek-review", "halt"]

    since = dyn.list_decision_events(pid, since="2026-07-11T00:30:00.000000Z")
    assert [r["kind"] for r in since] == ["trek-review", "halt"]

    assert len(dyn.list_decision_events(pid, limit=1)) == 1
    assert dyn.list_decision_events("proj-B") == []


def test_dynamo_mints_id_and_created_at_when_absent():
    dyn = _fresh_dynamo()
    did = dyn.append_decision_event("proj-C", {"kind": "dm-send",
                                               "decision": "sent"})
    assert did.startswith("dec-")
    row = dyn.list_decision_events("proj-C")[0]
    assert row["created_at"]


def test_dynamo_persistence_rejects_outcome():
    dyn = _fresh_dynamo()
    with pytest.raises(ValueError):
        dyn.append_decision_event("proj-D", {"kind": "dm-send",
                                             "decision": "x",
                                             "outcome": "sneaky"})


def test_dm_send_record_shape():
    e = de.decision_event_from_dm_send(
        sender_session_id="sv-1", sender_user_id="u1",
        context="listener が 60s で死ぬ問題", rationale="相談が速い",
        event_id="evt-9", in_reply_to="evt-0", agent="claude",
    )
    assert e["kind"] == "dm-send"
    assert e["decision"] == "sent"
    assert e["context"] == "listener が 60s で死ぬ問題"
    assert e["rationale"] == "相談が速い"
    assert e["who"] == {"session_id": "sv-1", "user_id": "u1",
                        "agent": "claude"}
    assert e["related"]["event_id"] == "evt-9"
    assert e["related"]["in_reply_to"] == "evt-0"
    assert "outcome" not in e


def test_dm_send_record_context_optional():
    e = de.decision_event_from_dm_send(sender_session_id="sv-2", event_id="e1")
    assert e["context"] == ""
    assert e["rationale"] is None


def test_maybe_dm_send_record_only_for_dm_channel():
    assert de.maybe_dm_send_record(channel="trek-trigger", payload={},
                                   event_id="e1") is None
    assert de.maybe_dm_send_record(channel="operation-trigger", payload={},
                                   event_id="e1") is None
    rec = de.maybe_dm_send_record(channel="dm", payload={}, event_id="e1")
    assert rec is not None and rec["kind"] == "dm-send"


def test_maybe_dm_send_record_extracts_in_reply_to_from_payload():
    rec = de.maybe_dm_send_record(
        channel="dm",
        payload={"recipient_session_id": "sv-x", "in_reply_to": "evt-parent"},
        sender_session_id="sv-1", event_id="evt-child",
    )
    assert rec["related"]["in_reply_to"] == "evt-parent"
    assert rec["related"]["event_id"] == "evt-child"


def test_maybe_dm_send_record_handles_non_dict_payload():
    rec = de.maybe_dm_send_record(channel="dm", payload=None, event_id="e1")
    assert rec["related"]["in_reply_to"] is None


@pytest.mark.parametrize("decision", ["approve", "deny"])
def test_scope_approval_record(decision):
    e = de.decision_event_from_scope_approval(
        decision=decision, decider_user_id="u9", event_id="evt-7",
        context="権限外の action だった",
    )
    assert e["kind"] == "scope-approval"
    assert e["decision"] == decision
    assert e["who"]["user_id"] == "u9"
    assert e["related"]["event_id"] == "evt-7"
    assert e["decided_by"] == "human-delegated"
    assert "outcome" not in e


def test_rationale_flows_through_every_path_helper():
    dm = de.decision_event_from_dm_send(event_id="e", rationale="速い方が良い")
    sc = de.decision_event_from_scope_approval(decision="deny",
                                               rationale="権限外だから")
    assert dm["rationale"] == "速い方が良い"
    assert sc["rationale"] == "権限外だから"


def test_task_done_record_shape_and_defaults():
    e = de.decision_event_from_task_done(
        entry_id="e-5591",
        done_reason="AC 全達成、30 テスト green と判断",
        evidence=["commit:b2a3927"],
        decider_user_id="u1",
    )
    assert e["kind"] == "task-done"
    assert e["decision"] == "done"
    assert e["rationale"] == "AC 全達成、30 テスト green と判断"
    assert e["decided_by"] == "autonomous-AI"
    assert e["evidence"] == ["commit:b2a3927"]
    assert e["related"]["task_id"] == "e-5591"
    assert e["who"]["user_id"] == "u1"


def test_task_done_evidence_empty_when_no_commit():
    e = de.decision_event_from_task_done(entry_id="e-999", decided_by="autonomous-AI")
    assert e["evidence"] == []
    assert e["related"]["task_id"] == "e-999"
    assert e["rationale"] is None


def test_task_done_decided_by_overridable():
    e = de.decision_event_from_task_done(
        entry_id="e-1", decided_by="AI-proposed-human-chose",
        evidence=["commit:abc"],
    )
    assert e["decided_by"] == "AI-proposed-human-chose"


def test_completion_verdict_record_shape_and_defaults():
    e = de.decision_event_from_completion_verdict(
        target_id="ms-154",
        verdict="done",
        done_reason="全 6 タスク done、目的達成レビュー合格",
        evidence=["commit:deadbee"],
        decider_user_id="u9",
    )
    assert e["kind"] == "completion-verdict"
    assert e["decision"] == "done"
    assert e["rationale"] == "全 6 タスク done、目的達成レビュー合格"
    assert e["decided_by"] == "AI-proposed-human-chose"
    assert e["evidence"] == ["commit:deadbee"]
    assert e["related"]["target_id"] == "ms-154"
    assert e["related"]["task_id"] is None


def test_completion_verdict_evidence_empty_when_no_link():
    e = de.decision_event_from_completion_verdict(target_id="ms-7")
    assert e["decision"] == "done"
    assert e["evidence"] == []
    assert e["related"]["target_id"] == "ms-7"
    assert e["decided_by"] == "AI-proposed-human-chose"


def test_task_done_and_completion_verdict_persist_roundtrip():
    dyn = _fresh_dynamo()
    pid = "proj-arm"
    td = de.decision_event_from_task_done(entry_id="e-1", evidence=["commit:aaa"])
    td["created_at"] = "2026-08-25T01:00:00.000000Z"
    dyn.append_decision_event(pid, td)
    cv = de.decision_event_from_completion_verdict(
        target_id="ms-1", evidence=["commit:bbb"])
    cv["created_at"] = "2026-08-25T02:00:00.000000Z"
    dyn.append_decision_event(pid, cv)
    rows = dyn.list_decision_events(pid)
    assert [r["kind"] for r in rows] == ["task-done", "completion-verdict"]
    assert rows[0]["decided_by"] == "autonomous-AI"
    assert rows[1]["related"]["target_id"] == "ms-1"


def test_all_four_kinds_reachable_via_helpers():
    kinds = {
        de.decision_event_from_dm_send(event_id="e")["kind"],
        de.decision_event_from_scope_approval(decision="approve")["kind"],
    }
    assert kinds == {"dm-send", "scope-approval"}
    assert kinds <= de.DECISION_KINDS


