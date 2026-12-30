from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import bus_liveness
import session_state_hook

HOOK = os.path.join(os.path.dirname(__file__), "..", "bin", "beacon-state-hook.py")


class TestEventToState:
    @pytest.mark.parametrize("event,expected", [
        ("UserPromptSubmit", bus_liveness.STATE_RUNNING),
        ("PreToolUse", bus_liveness.STATE_RUNNING),
        ("PostToolUse", bus_liveness.STATE_RUNNING),
        ("Notification", bus_liveness.STATE_AWAITING_HUMAN),
        ("Stop", bus_liveness.STATE_IDLE),
        ("SessionEnd", bus_liveness.STATE_TERMINATED),
    ])
    def test_mapped_events(self, event, expected):
        assert session_state_hook.event_to_declared_state(event) == expected

    @pytest.mark.parametrize("event", [None, "", "SomethingElse", "PostToolUseX"])
    def test_unrecognized_event_declares_nothing(self, event):
        assert session_state_hook.event_to_declared_state(event) is None

    def test_declared_states_are_all_declarable(self):
        for event in ("UserPromptSubmit", "PreToolUse", "PostToolUse",
                      "Notification", "Stop", "SessionEnd"):
            state = session_state_hook.event_to_declared_state(event)
            assert state in bus_liveness.DECLARABLE_STATES
            assert state != bus_liveness.STATE_UNKNOWN

    def test_build_marker_shape(self):
        m = session_state_hook.build_state_marker("Notification", "2026-09-07T00:00:00.000Z")
        assert m == {
            "declared_state": bus_liveness.STATE_AWAITING_HUMAN,
            "declared_at": "2026-09-07T00:00:00.000Z",
            "state_since": "2026-09-07T00:00:00.000Z",
            "source_event": "Notification",
        }

    def test_build_marker_none_for_unrecognized(self):
        assert session_state_hook.build_state_marker("nope", "2026-09-07T00:00:00.000Z") is None

    def test_state_since_preserved_on_same_state_redeclaration(self):
        prev = {"declared_state": bus_liveness.STATE_RUNNING,
                "declared_at": "2026-09-07T00:00:00.000Z",
                "state_since": "2026-09-07T00:00:00.000Z"}
        m = session_state_hook.build_state_marker("PostToolUse", "2026-09-07T00:05:00.000Z", prev_marker=prev)
        assert m["declared_state"] == bus_liveness.STATE_RUNNING
        assert m["declared_at"] == "2026-09-07T00:05:00.000Z"
        assert m["state_since"] == "2026-09-07T00:00:00.000Z"

    def test_state_since_resets_on_transition(self):
        prev = {"declared_state": bus_liveness.STATE_RUNNING,
                "declared_at": "2026-09-07T00:00:00.000Z",
                "state_since": "2026-09-07T00:00:00.000Z"}
        m = session_state_hook.build_state_marker("Notification", "2026-09-07T00:05:00.000Z", prev_marker=prev)
        assert m["declared_state"] == bus_liveness.STATE_AWAITING_HUMAN
        assert m["state_since"] == "2026-09-07T00:05:00.000Z"

    def test_state_since_from_e6244_marker_without_field(self):
        prev = {"declared_state": bus_liveness.STATE_IDLE,
                "declared_at": "2026-09-07T00:00:00.000Z"}
        m = session_state_hook.build_state_marker("Stop", "2026-09-07T00:05:00.000Z", prev_marker=prev)
        assert m["state_since"] == "2026-09-07T00:05:00.000Z"


def _run_hook(payload: dict):
    return subprocess.run(
        [sys.executable, HOOK],
        input=json.dumps(payload),
        capture_output=True, text=True, timeout=15,
    )


def _marker_path(root):
    return os.path.join(str(root), ".beacon", "session-state.json")


class TestHookWritesMarker:
    def test_stop_writes_idle_marker(self, tmp_path):
        (tmp_path / ".beacon").mkdir()
        proc = _run_hook({"hook_event_name": "Stop", "cwd": str(tmp_path)})
        assert proc.returncode == 0, proc.stderr
        with open(_marker_path(tmp_path), encoding="utf-8") as f:
            marker = json.load(f)
        assert marker["declared_state"] == bus_liveness.STATE_IDLE
        assert marker["source_event"] == "Stop"
        assert marker["declared_at"]

    def test_notification_writes_awaiting_human(self, tmp_path):
        (tmp_path / ".beacon").mkdir()
        proc = _run_hook({"hook_event_name": "Notification", "cwd": str(tmp_path)})
        assert proc.returncode == 0, proc.stderr
        with open(_marker_path(tmp_path), encoding="utf-8") as f:
            marker = json.load(f)
        assert marker["declared_state"] == bus_liveness.STATE_AWAITING_HUMAN

    def test_marker_written_to_beacon_dir_found_by_walking_up(self, tmp_path):
        (tmp_path / ".beacon").mkdir()
        nested = tmp_path / "a" / "b"
        nested.mkdir(parents=True)
        proc = _run_hook({"hook_event_name": "PreToolUse", "cwd": str(nested)})
        assert proc.returncode == 0, proc.stderr
        with open(_marker_path(tmp_path), encoding="utf-8") as f:
            marker = json.load(f)
        assert marker["declared_state"] == bus_liveness.STATE_RUNNING

    def test_unrecognized_event_writes_nothing(self, tmp_path):
        (tmp_path / ".beacon").mkdir()
        proc = _run_hook({"hook_event_name": "SubagentStop", "cwd": str(tmp_path)})
        assert proc.returncode == 0, proc.stderr
        assert not os.path.exists(_marker_path(tmp_path))

    def test_unrecognized_event_does_not_clobber_existing_marker(self, tmp_path):
        (tmp_path / ".beacon").mkdir()
        _run_hook({"hook_event_name": "Notification", "cwd": str(tmp_path)})
        _run_hook({"hook_event_name": "PreCompact", "cwd": str(tmp_path)})
        with open(_marker_path(tmp_path), encoding="utf-8") as f:
            marker = json.load(f)
        assert marker["declared_state"] == bus_liveness.STATE_AWAITING_HUMAN

    def test_state_since_preserved_across_two_same_state_fires(self, tmp_path):
        (tmp_path / ".beacon").mkdir()
        _run_hook({"hook_event_name": "PreToolUse", "cwd": str(tmp_path)})
        with open(_marker_path(tmp_path), encoding="utf-8") as f:
            first = json.load(f)
        _run_hook({"hook_event_name": "PostToolUse", "cwd": str(tmp_path)})
        with open(_marker_path(tmp_path), encoding="utf-8") as f:
            second = json.load(f)
        assert second["declared_state"] == bus_liveness.STATE_RUNNING
        assert second["state_since"] == first["state_since"]
        assert second["declared_at"] >= first["declared_at"]

    def test_state_since_resets_across_transition_fires(self, tmp_path):
        (tmp_path / ".beacon").mkdir()
        _run_hook({"hook_event_name": "PreToolUse", "cwd": str(tmp_path)})
        with open(_marker_path(tmp_path), encoding="utf-8") as f:
            running = json.load(f)
        _run_hook({"hook_event_name": "Notification", "cwd": str(tmp_path)})
        with open(_marker_path(tmp_path), encoding="utf-8") as f:
            waiting = json.load(f)
        assert waiting["declared_state"] == bus_liveness.STATE_AWAITING_HUMAN
        assert waiting["state_since"] != running["state_since"]

    def test_no_beacon_dir_is_noop_not_crash(self, tmp_path):
        proc = _run_hook({"hook_event_name": "Stop", "cwd": str(tmp_path)})
        assert proc.returncode == 0, proc.stderr

    def test_garbage_stdin_is_noop_not_crash(self):
        proc = subprocess.run(
            [sys.executable, HOOK], input="not json at all",
            capture_output=True, text=True, timeout=15,
        )
        assert proc.returncode == 0, proc.stderr


class TestSessionUpsertDeclaredState:
    def test_model_accepts_declared_fields(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
        os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")
        import routers_projects
        body = routers_projects.SessionUpsert(
            last_active="2026-09-07T00:00:00Z",
            declared_state="awaiting_human",
            declared_at="2026-09-07T00:00:01Z",
        )
        payload = {k: v for k, v in body.model_dump().items() if v is not None}
        assert payload["declared_state"] == "awaiting_human"
        assert payload["declared_at"] == "2026-09-07T00:00:01Z"

    def test_heartbeat_without_declaration_omits_fields(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
        import routers_projects
        body = routers_projects.SessionUpsert(last_active="2026-09-07T00:00:00Z")
        payload = {k: v for k, v in body.model_dump().items() if v is not None}
        assert "declared_state" not in payload
        assert "declared_at" not in payload

    def test_all_declarable_states_accepted(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
        import routers_projects
        for state in sorted(bus_liveness.DECLARABLE_STATES):
            body = routers_projects.SessionUpsert(
                last_active="2026-09-07T00:00:00Z", declared_state=state,
                declared_at="2026-09-07T00:00:01Z")
            assert body.declared_state == state

    def test_invalid_declared_state_rejected(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
        import pydantic
        import routers_projects
        for bad in ("paused", "done", "unknown", "RUNNING", ""):
            with pytest.raises(pydantic.ValidationError):
                routers_projects.SessionUpsert(
                    last_active="2026-09-07T00:00:00Z", declared_state=bad,
                    declared_at="2026-09-07T00:00:01Z")

    def test_literal_matches_declarable_states_both_ways(self):
        import typing
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
        import routers_projects
        ann = routers_projects.SessionUpsert.model_fields["declared_state"].annotation
        literal_members = set()
        for arg in typing.get_args(ann):
            literal_members.update(typing.get_args(arg))
        assert literal_members == set(bus_liveness.DECLARABLE_STATES), (
            "SessionUpsert.declared_state Literal has drifted from "
            "bus_liveness.DECLARABLE_STATES — keep the two in sync "
            f"(Literal={sorted(literal_members)}, "
            f"canonical={sorted(bus_liveness.DECLARABLE_STATES)})"
        )


class TestWaitDetail:
    def test_awaiting_human_with_detail_attaches_state_detail(self):
        m = session_state_hook.build_state_marker(
            "Notification", "2026-09-15T00:00:00.000Z",
            detail="Claude needs your permission to use Bash")
        assert m["declared_state"] == bus_liveness.STATE_AWAITING_HUMAN
        assert m["state_detail"] == "Claude needs your permission to use Bash"

    def test_awaiting_human_without_detail_omits_state_detail(self):
        m = session_state_hook.build_state_marker(
            "Notification", "2026-09-15T00:00:00.000Z")
        assert "state_detail" not in m

    def test_awaiting_human_blank_detail_omitted(self):
        m = session_state_hook.build_state_marker(
            "Notification", "2026-09-15T00:00:00.000Z", detail="   ")
        assert "state_detail" not in m

    def test_detail_dropped_for_non_awaiting_states(self):
        for event in ("PreToolUse", "Stop", "SessionEnd"):
            m = session_state_hook.build_state_marker(
                event, "2026-09-15T00:00:00.000Z", detail="stray message")
            assert "state_detail" not in m, event

    def test_hook_writes_state_detail_from_message(self, tmp_path):
        (tmp_path / ".beacon").mkdir()
        proc = _run_hook({
            "hook_event_name": "Notification", "cwd": str(tmp_path),
            "message": "Claude needs your permission to use Edit"})
        assert proc.returncode == 0, proc.stderr
        with open(_marker_path(tmp_path), encoding="utf-8") as f:
            marker = json.load(f)
        assert marker["declared_state"] == bus_liveness.STATE_AWAITING_HUMAN
        assert marker["state_detail"] == "Claude needs your permission to use Edit"

    def test_hook_notification_without_message_omits_detail(self, tmp_path):
        (tmp_path / ".beacon").mkdir()
        proc = _run_hook({"hook_event_name": "Notification", "cwd": str(tmp_path)})
        assert proc.returncode == 0, proc.stderr
        with open(_marker_path(tmp_path), encoding="utf-8") as f:
            marker = json.load(f)
        assert "state_detail" not in marker

    def test_model_accepts_state_detail(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
        import routers_projects
        body = routers_projects.SessionUpsert(
            last_active="2026-09-15T00:00:00Z",
            declared_state="awaiting_human", declared_at="2026-09-15T00:00:01Z",
            state_detail="Claude needs your permission to use Bash")
        payload = {k: v for k, v in body.model_dump().items() if v is not None}
        assert payload["state_detail"] == "Claude needs your permission to use Bash"

    def test_model_omits_state_detail_when_absent(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
        import routers_projects
        body = routers_projects.SessionUpsert(last_active="2026-09-15T00:00:00Z")
        payload = {k: v for k, v in body.model_dump().items() if v is not None}
        assert "state_detail" not in payload


import shutil
import textwrap
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
_STATE_MARKER_MJS = _REPO / "channel" / "bus-state-marker.mjs"
_HEARTBEAT_MJS = _REPO / "channel" / "bus-heartbeat.mjs"
_jsmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not available")


def _node_json(script: str):
    proc = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


_DETAIL = "Claude needs your permission to use Bash"


class TestStateDetailParity:
    def test_layer1_hook_marker_attaches_detail(self):
        m = session_state_hook.build_state_marker(
            "Notification", "2026-09-15T00:00:00.000Z", detail=_DETAIL)
        assert m["state_detail"] == _DETAIL

    @_jsmark
    def test_layer2_js_reader_reads_detail(self, tmp_path):
        marker = tmp_path / "session-state.json"
        marker.write_text(json.dumps({
            "declared_state": "awaiting_human",
            "declared_at": "2026-09-15T00:00:00.000Z",
            "state_detail": _DETAIL}))
        out = _node_json(textwrap.dedent(f"""
            import {{ readStateMarker }} from '{_STATE_MARKER_MJS.as_posix()}'
            process.stdout.write(JSON.stringify(readStateMarker({json.dumps(str(marker))})))
        """))
        assert out["stateDetail"] == _DETAIL

    @_jsmark
    def test_layer3_js_body_emits_detail_with_declaration(self):
        out = _node_json(textwrap.dedent(f"""
            import {{ buildHeartbeatBody }} from '{_HEARTBEAT_MJS.as_posix()}'
            process.stdout.write(JSON.stringify(buildHeartbeatBody({{
              nowIso: '2026-09-15T00:00:00.000Z', pollIntervalMs: 2000,
              declaredState: 'awaiting_human', declaredAt: '2026-09-15T00:00:00.000Z',
              stateDetail: {json.dumps(_DETAIL)} }})))
        """))
        assert out["state_detail"] == _DETAIL

    def test_layer4_server_model_round_trips_detail(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
        os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")
        import routers_projects
        body = routers_projects.SessionUpsert(
            last_active="x", declared_state="awaiting_human",
            declared_at="2026-09-15T00:00:00Z", state_detail=_DETAIL)
        payload = {k: v for k, v in body.model_dump().items() if v is not None}
        assert payload["state_detail"] == _DETAIL

    def test_layer5_consumer_shows_detail_as_activity(self):
        sys.path.insert(0, str(_REPO / "lib"))
        import working_target as wt
        row = {"state": "awaiting_human", "state_detail": _DETAIL,
               "git": {"head_subject": "Merge pull request #999"}}
        assert wt.activity_for_row(row) == _DETAIL


class TestEmptyHandlingSymmetry:
    def test_state_detail_blank_is_dropped(self):
        for blank in ("", "   "):
            m = session_state_hook.build_state_marker(
                "Notification", "2026-09-15T00:00:00.000Z", detail=blank)
            assert "state_detail" not in m, blank

    @_jsmark
    def test_context_pct_zero_kept_state_detail_blank_dropped_in_js_body(self):
        out = _node_json(textwrap.dedent(f"""
            import {{ buildHeartbeatBody }} from '{_HEARTBEAT_MJS.as_posix()}'
            process.stdout.write(JSON.stringify(buildHeartbeatBody({{
              nowIso: '2026-09-15T00:00:00.000Z', pollIntervalMs: 2000,
              declaredState: 'awaiting_human', declaredAt: '2026-09-15T00:00:00.000Z',
              stateDetail: '', contextPct: 0 }})))
        """))
        assert out["context_pct"] == 0
        assert "state_detail" not in out


class TestNotificationTwoKinds:
    def test_permission_notification_still_awaiting_human(self):
        m = session_state_hook.build_state_marker(
            "Notification", "2026-09-18T00:00:00.000Z",
            detail="Claude needs your permission to use Bash")
        assert m["declared_state"] == bus_liveness.STATE_AWAITING_HUMAN
        assert m["state_detail"] == "Claude needs your permission to use Bash"

    def test_idle_notification_becomes_idle_not_awaiting(self):
        m = session_state_hook.build_state_marker(
            "Notification", "2026-09-18T00:00:00.000Z",
            detail="Claude is waiting for your input")
        assert m["declared_state"] == bus_liveness.STATE_IDLE
        assert "state_detail" not in m

    def test_idle_notification_preserves_prior_awaiting_human(self):
        prev = session_state_hook.build_state_marker(
            "Notification", "2026-09-18T00:00:00.000Z",
            detail="Claude needs your permission to use Bash")
        m = session_state_hook.build_state_marker(
            "Notification", "2026-09-18T00:01:00.000Z", prev_marker=prev,
            detail="Claude is waiting for your input")
        assert m is None

    def test_idle_marker_matching_is_case_insensitive(self):
        assert session_state_hook.is_idle_notification("Claude Is WAITING for your INPUT")
        assert not session_state_hook.is_idle_notification("")
        assert not session_state_hook.is_idle_notification(None)
        assert not session_state_hook.is_idle_notification("Claude needs your permission")

    def test_empty_message_notification_stays_awaiting_human(self):
        m = session_state_hook.build_state_marker("Notification", "2026-09-18T00:00:00.000Z")
        assert m["declared_state"] == bus_liveness.STATE_AWAITING_HUMAN


class TestAskUserQuestionDeclares:
    def test_pretooluse_ask_declares_awaiting_human_with_question(self):
        m = session_state_hook.build_state_marker(
            "PreToolUse", "2026-09-18T00:00:00.000Z",
            detail=session_state_hook.ask_question_detail(
                {"questions": [{"question": "どの案で進めますか？"}]}),
            tool_name=session_state_hook.ASK_TOOL_NAME)
        assert m["declared_state"] == bus_liveness.STATE_AWAITING_HUMAN
        assert m["state_detail"] == "どの案で進めますか？"

    def test_pretooluse_other_tools_stay_running(self):
        m = session_state_hook.build_state_marker(
            "PreToolUse", "2026-09-18T00:00:00.000Z", tool_name="Bash")
        assert m["declared_state"] == bus_liveness.STATE_RUNNING

    def test_ask_question_detail_is_best_effort(self):
        assert session_state_hook.ask_question_detail(None) == ""
        assert session_state_hook.ask_question_detail({}) == ""
        assert session_state_hook.ask_question_detail({"questions": []}) == ""
        assert session_state_hook.ask_question_detail({"questions": [{}]}) == ""
        long = "q" * 500
        assert session_state_hook.ask_question_detail(
            {"questions": [{"question": long}]}) == "q" * 200


class TestHookCarriesAskSignals:
    def test_hook_passes_tool_name_and_question(self, tmp_path):
        (tmp_path / ".beacon").mkdir()
        proc = _run_hook({
            "hook_event_name": "PreToolUse", "cwd": str(tmp_path),
            "tool_name": "AskUserQuestion",
            "tool_input": {"questions": [{"question": "版握手を飛ばしますか？"}]},
        })
        assert proc.returncode == 0, proc.stderr
        with open(_marker_path(tmp_path), encoding="utf-8") as f:
            marker = json.load(f)
        assert marker["declared_state"] == bus_liveness.STATE_AWAITING_HUMAN
        assert marker["state_detail"] == "版握手を飛ばしますか？"

    def test_hook_idle_notification_keeps_prior_ask_marker(self, tmp_path):
        (tmp_path / ".beacon").mkdir()
        _run_hook({
            "hook_event_name": "PreToolUse", "cwd": str(tmp_path),
            "tool_name": "AskUserQuestion",
            "tool_input": {"questions": [{"question": "続けますか？"}]},
        })
        proc = _run_hook({
            "hook_event_name": "Notification", "cwd": str(tmp_path),
            "message": "Claude is waiting for your input",
        })
        assert proc.returncode == 0, proc.stderr
        with open(_marker_path(tmp_path), encoding="utf-8") as f:
            marker = json.load(f)
        assert marker["declared_state"] == bus_liveness.STATE_AWAITING_HUMAN
        assert marker["state_detail"] == "続けますか？"


_IDLE_MSG = "Claude is waiting for your input"
_PERM_MSG = "Claude needs your permission to use Bash"


def _contaminated_marker(detail=_IDLE_MSG):
    return {
        "declared_state": bus_liveness.STATE_AWAITING_HUMAN,
        "declared_at": "2026-09-18T00:00:00.000Z",
        "state_since": "2026-09-18T00:00:00.000Z",
        "source_event": "Notification",
        "state_detail": detail,
    }


class TestIsGenuineAwaitingHuman:
    def test_genuine_permission_wait(self):
        assert session_state_hook.is_genuine_awaiting_human(
            _contaminated_marker(detail=_PERM_MSG))

    def test_contaminated_idle_detail_is_not_genuine(self):
        assert not session_state_hook.is_genuine_awaiting_human(
            _contaminated_marker())

    def test_idle_detail_match_is_case_insensitive(self):
        assert not session_state_hook.is_genuine_awaiting_human(
            _contaminated_marker(detail="Claude Is WAITING For Your INPUT"))

    def test_awaiting_human_without_detail_is_protected(self):
        m = _contaminated_marker()
        del m["state_detail"]
        assert session_state_hook.is_genuine_awaiting_human(m)

    def test_other_states_are_not_awaiting_human(self):
        for state in (bus_liveness.STATE_RUNNING, bus_liveness.STATE_IDLE,
                      bus_liveness.STATE_BLOCKED, bus_liveness.STATE_TERMINATED):
            m = _contaminated_marker(detail=_PERM_MSG)
            m["declared_state"] = state
            assert not session_state_hook.is_genuine_awaiting_human(m)

    def test_non_dict_is_not_genuine(self):
        for junk in (None, "", 0, [], "awaiting_human"):
            assert not session_state_hook.is_genuine_awaiting_human(junk)


class TestContaminatedAwaitingHumanSelfHeals:
    def test_idle_notification_demotes_contaminated_marker(self):
        m = session_state_hook.build_state_marker(
            "Notification", "2026-09-19T00:00:00.000Z",
            prev_marker=_contaminated_marker(), detail=_IDLE_MSG)
        assert m is not None, "汚染マーカーを保護し続けている (永久橙の再発)"
        assert m["declared_state"] == bus_liveness.STATE_IDLE
        assert "state_detail" not in m

    def test_demotion_resets_state_since(self):
        m = session_state_hook.build_state_marker(
            "Notification", "2026-09-19T00:00:00.000Z",
            prev_marker=_contaminated_marker(), detail=_IDLE_MSG)
        assert m["state_since"] == "2026-09-19T00:00:00.000Z"

    def test_genuine_wait_is_still_protected(self):
        m = session_state_hook.build_state_marker(
            "Notification", "2026-09-19T00:00:00.000Z",
            prev_marker=_contaminated_marker(detail=_PERM_MSG), detail=_IDLE_MSG)
        assert m is None

    def test_detail_less_wait_is_still_protected(self):
        prev = _contaminated_marker()
        del prev["state_detail"]
        m = session_state_hook.build_state_marker(
            "Notification", "2026-09-19T00:00:00.000Z",
            prev_marker=prev, detail=_IDLE_MSG)
        assert m is None

    def test_healing_is_idempotent(self):
        first = session_state_hook.build_state_marker(
            "Notification", "2026-09-19T00:00:00.000Z",
            prev_marker=_contaminated_marker(), detail=_IDLE_MSG)
        second = session_state_hook.build_state_marker(
            "Notification", "2026-09-19T00:05:00.000Z",
            prev_marker=first, detail=_IDLE_MSG)
        assert second["declared_state"] == bus_liveness.STATE_IDLE
        assert second["state_since"] == first["state_since"]

    def test_genuine_wait_after_healing_still_declares(self):
        healed = session_state_hook.build_state_marker(
            "Notification", "2026-09-19T00:00:00.000Z",
            prev_marker=_contaminated_marker(), detail=_IDLE_MSG)
        m = session_state_hook.build_state_marker(
            "Notification", "2026-09-19T00:01:00.000Z",
            prev_marker=healed, detail=_PERM_MSG)
        assert m["declared_state"] == bus_liveness.STATE_AWAITING_HUMAN
        assert m["state_detail"] == _PERM_MSG


class TestContaminatedMarkerHealsEndToEnd:
    def test_hook_heals_contaminated_marker_on_disk(self, tmp_path):
        (tmp_path / ".beacon").mkdir()
        with open(_marker_path(tmp_path), "w", encoding="utf-8") as f:
            json.dump(_contaminated_marker(), f)
        proc = _run_hook({
            "hook_event_name": "Notification", "cwd": str(tmp_path),
            "message": _IDLE_MSG,
        })
        assert proc.returncode == 0, proc.stderr
        with open(_marker_path(tmp_path), encoding="utf-8") as f:
            marker = json.load(f)
        assert marker["declared_state"] == bus_liveness.STATE_IDLE
        assert "state_detail" not in marker
